"""import-postcodes on a small ONSPD-shaped fixture, and rebuild-marketplace from the CLI."""

import argparse
import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import cli
from app.core.config import Settings
from app.marketplace.postcodes import PostcodeFileError, import_postcodes
from tests.factories import (
    create_agency,
    create_listing,
    create_listing_photo,
    create_property,
    marketplace_row,
    sync_listing,
)

pytestmark = pytest.mark.integration
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
SAMPLE = FIXTURES / "onspd_sample.csv"
NAMES = FIXTURES / "onspd_names.csv"


async def _rows(engine: AsyncEngine, sql: str) -> list[tuple[Any, ...]]:
    async with engine.connect() as conn:
        return [tuple(r) for r in await conn.execute(text(sql))]


async def test_import_loads_live_gb_postcodes_and_sector_centres(
    migrator_engine: AsyncEngine,
) -> None:
    result = await import_postcodes(migrator_engine, SAMPLE, [NAMES])
    assert (result.postcodes, result.sectors, result.skipped) == (7, 6, 4)
    postcodes = await _rows(migrator_engine, "SELECT postcode, sector FROM postcodes ORDER BY 1")
    assert postcodes == [
        ("CF10 1AA", "CF10 1"),
        ("E14 5AB", "E14 5"),
        ("EH1 1AA", "EH1 1"),
        ("LS1 4AP", "LS1 4"),
        ("LS6 2AB", "LS6 2"),
        ("LS6 2AD", "LS6 2"),
        ("LS6 3AA", "LS6 3"),
    ]
    sectors = await _rows(
        migrator_engine, "SELECT sector, district, town, lat, lng FROM postcode_sectors ORDER BY 1"
    )
    assert sectors == [
        ("CF10 1", "CF10", "Cardiff", 51.48, -3.18),  # no built-up area: the district's name
        ("E14 5", "E14", "London", 51.505, -0.02),
        ("EH1 1", "EH1", "City of Edinburgh", 55.95, -3.19),  # unknown area code: district
        ("LS1 4", "LS1", "Leeds", 53.796, -1.547),
        ("LS6 2", "LS6", "Leeds", 53.821, -1.581),  # mean of the two live postcodes
        ("LS6 3", "LS6", "Leeds", 53.83, -1.57),
    ]
    # Terminated, Northern Ireland, Channel Islands and no-grid-reference rows are skipped.
    assert not {"LS6 2ZZ", "BT1 1AA", "GY1 1AA", "AB1 0AA"} & {p for p, _ in postcodes}


async def test_import_replaces_the_tables_and_repositions_marketplace_rows(
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency, postcode="LS6 2XY", town="Headingley")
    listing = await create_listing(migrator_engine, agency, prop, status="published")
    await create_listing_photo(migrator_engine, agency, listing)
    async with migrator_engine.begin() as conn:
        await conn.execute(text("DELETE FROM postcodes"))
        await conn.execute(text("DELETE FROM postcode_sectors WHERE sector = 'LS6 2'"))
    await sync_listing(migrator_engine, agency, listing)
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and (row["town"], row["sector_lat"]) == ("Headingley", None)

    await import_postcodes(migrator_engine, SAMPLE, [NAMES])
    again = await import_postcodes(migrator_engine, SAMPLE, [NAMES])
    assert (again.postcodes, again.sectors) == (7, 6)  # replaced, not appended
    assert again.marketplace.as_dict() == {"added": 0, "updated": 0, "removed": 0}
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None
    assert (row["town"], row["sector_lat"], row["sector_lng"]) == ("Leeds", 53.821, -1.581)


async def test_a_file_without_the_onspd_columns_is_refused(
    migrator_engine: AsyncEngine, tmp_path: Path
) -> None:
    await import_postcodes(migrator_engine, SAMPLE, [NAMES])
    count_sql = "SELECT (SELECT count(*) FROM postcodes), (SELECT count(*) FROM postcode_sectors)"
    before = await _rows(migrator_engine, count_sql)
    assert before == [(7, 6)]
    bad = tmp_path / "bad.csv"
    bad.write_text("postcode,latitude\nLS6 2AB,53.8\n")
    with pytest.raises(PostcodeFileError, match="missing columns: pcds, doterm"):
        await import_postcodes(migrator_engine, bad, [NAMES])
    assert await _rows(migrator_engine, count_sql) == before


async def test_a_short_row_is_skipped_not_a_crash(
    migrator_engine: AsyncEngine, tmp_path: Path
) -> None:
    short = tmp_path / "short.csv"
    short.write_text(
        "pcds,doterm,ctry,oslaua,lat,long\n"
        "LS6 2AB,,E92000001,E08000035,53.82,-1.58\n"
        "LS6 2AD,,E92000001\n"
    )
    result = await import_postcodes(migrator_engine, short, [NAMES])
    assert (result.postcodes, result.sectors, result.skipped) == (1, 1, 1)


def test_cli_reports_a_missing_file_cleanly(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    import sys

    monkeypatch.setattr(
        sys,
        "argv",
        ["app.cli", "import-postcodes", str(tmp_path / "missing.csv"), "--names", str(NAMES)],
    )
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "missing.csv" in err and "Traceback" not in err


async def test_cli_commands_use_the_right_roles(
    settings: Settings,
    migrator_engine: AsyncEngine,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert "rebuild-marketplace" in cli.APP_USER_COMMANDS
    assert "import-postcodes" not in cli.APP_USER_COMMANDS  # writes reference data: the owner
    seen: list[str] = []
    real = cli.create_async_engine

    def spy(url: Any, **kw: Any) -> Any:
        seen.append(str(url))
        return real(url, **kw)

    monkeypatch.setattr(cli, "create_async_engine", spy)
    await cli._run(
        argparse.Namespace(command="import-postcodes", file=SAMPLE, names=[NAMES]), settings
    )
    out = json.loads(capsys.readouterr().out)
    assert (out["postcodes"], out["sectors"], out["skipped"]) == (7, 6, 4)
    await cli._run(argparse.Namespace(command="rebuild-marketplace"), settings)
    assert json.loads(capsys.readouterr().out) == {"added": 0, "updated": 0, "removed": 0}
    assert seen == [settings.migrator_database_url, settings.database_url]
