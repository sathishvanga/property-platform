"""`python -m app.cli import-postcodes <onspd.csv> --names <names.csv> ...` (spec 5.3).

Loads live (not terminated) GB postcodes from the ONS Postcode Directory into `postcodes` and
computes `postcode_sectors` (centre = mean of its postcodes). Northern Ireland (BT) postcodes,
the Channel Islands, the Isle of Man and postcodes without a grid reference are skipped.

The file is read twice (sectors first, then postcodes) so memory stays small. Columns are found
by header name: `pcds`, `doterm`, `ctry`, `oslaua`, `lat`, `long`, and the built-up area column
(`bua` plus two digits, for example `bua24`) when present. Town names come from `--names`
files (the ONSPD "Documents" lookups for built-up areas and local authority districts): each a
CSV with a header row whose first two columns are a code and its name. A postcode's town is its
built-up area name, else its local authority district name; a sector's town is the most common
town of its postcodes (alphabetical on a tie).

Both tables are replaced in one transaction; then every `marketplace_listings` row is
recomputed (sector position and town) by the rebuild.
"""

import csv
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import delete, insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.marketplace.models import Postcode, PostcodeSector
from app.marketplace.rules import postcode_district, postcode_sector
from app.marketplace.sync import RebuildResult, rebuild_marketplace
from app.properties.schemas import normalise_postcode

GB_COUNTRIES = frozenset({"E92000001", "S92000003", "W92000004"})
NO_GRID_REFERENCE = 99.0  # ONSPD gives latitude 99.999999 when there is no grid reference
REQUIRED_COLUMNS = ("pcds", "doterm", "ctry", "oslaua", "lat", "long")
BUA_COLUMN = re.compile(r"bua\d{2}")
BATCH = 5000


class PostcodeFileError(Exception):
    """The file is not an ONSPD extract this command understands."""


@dataclass(frozen=True)
class LivePostcode:
    postcode: str
    lat: float
    lng: float
    town: str


@dataclass
class _SectorAccumulator:
    lat_sum: float = 0.0
    lng_sum: float = 0.0
    count: int = 0
    towns: Counter[str] = field(default_factory=Counter)


@dataclass(frozen=True)
class ImportResult:
    postcodes: int
    sectors: int
    skipped: int
    marketplace: RebuildResult

    def as_dict(self) -> dict[str, object]:
        return {
            "postcodes": self.postcodes,
            "sectors": self.sectors,
            "skipped": self.skipped,
            "marketplace": self.marketplace.as_dict(),
        }


def read_names(paths: list[Path]) -> dict[str, str]:
    names: dict[str, str] = {}
    for path in paths:
        with path.open(newline="", encoding="utf-8-sig") as f:
            rows = csv.reader(f)
            next(rows, None)  # header
            for row in rows:
                if len(row) >= 2 and row[0].strip() and row[1].strip():
                    names[row[0].strip()] = row[1].strip()
    return names


def live_postcodes(path: Path, names: dict[str, str], skipped: list[int]) -> Iterator[LivePostcode]:
    """Live GB postcodes with a position. Increments skipped[0] for every other row."""
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        missing = [c for c in REQUIRED_COLUMNS if c not in headers]
        if missing:
            raise PostcodeFileError(f"missing columns: {', '.join(missing)}")
        bua = next((h for h in headers if BUA_COLUMN.fullmatch(h)), None)
        for row in reader:
            if any(row[c] is None for c in REQUIRED_COLUMNS):  # a short row
                skipped[0] += 1
                continue
            try:
                lat, lng = float(row["lat"]), float(row["long"])
                postcode = normalise_postcode(row["pcds"])
            except ValueError:
                skipped[0] += 1
                continue
            if row["doterm"].strip() or row["ctry"] not in GB_COUNTRIES or lat >= NO_GRID_REFERENCE:
                skipped[0] += 1
                continue
            area = names.get((row[bua] or "").strip()) if bua else None
            town = area or names.get(row["oslaua"].strip())
            yield LivePostcode(postcode, lat, lng, town or postcode_district(postcode))


def _sectors(path: Path, names: dict[str, str]) -> dict[str, _SectorAccumulator]:
    sectors: dict[str, _SectorAccumulator] = {}
    for p in live_postcodes(path, names, [0]):
        acc = sectors.setdefault(postcode_sector(p.postcode), _SectorAccumulator())
        acc.lat_sum += p.lat
        acc.lng_sum += p.lng
        acc.count += 1
        acc.towns[p.town] += 1
    return sectors


def _sector_town(towns: Counter[str]) -> str:
    return sorted(towns.items(), key=lambda kv: (-kv[1], kv[0]))[0][0][:100]


async def import_postcodes(
    engine: AsyncEngine, path: Path, names_paths: list[Path]
) -> ImportResult:
    """Run with the owner role (the reference tables are read-only for the runtime role)."""
    names = read_names(names_paths)
    sectors = _sectors(path, names)
    skipped = [0]
    count = 0
    async with AsyncSession(engine) as db:
        async with db.begin():
            await db.execute(delete(Postcode))
            await db.execute(delete(PostcodeSector))
            rows = [
                {
                    "sector": code,
                    "district": code.split(" ", 1)[0],
                    "town": _sector_town(acc.towns),
                    "lat": round(acc.lat_sum / acc.count, 6),
                    "lng": round(acc.lng_sum / acc.count, 6),
                }
                for code, acc in sorted(sectors.items())
            ]
            for start in range(0, len(rows), BATCH):
                await db.execute(insert(PostcodeSector), rows[start : start + BATCH])
            batch: list[dict[str, object]] = []
            for p in live_postcodes(path, names, skipped):
                batch.append(
                    {
                        "postcode": p.postcode,
                        "sector": postcode_sector(p.postcode),
                        "lat": p.lat,
                        "lng": p.lng,
                    }
                )
                if len(batch) >= BATCH:
                    await db.execute(insert(Postcode), batch)
                    count += len(batch)
                    batch = []
            if batch:
                await db.execute(insert(Postcode), batch)
                count += len(batch)
    marketplace = await rebuild_marketplace(engine)
    return ImportResult(count, len(sectors), skipped[0], marketplace)
