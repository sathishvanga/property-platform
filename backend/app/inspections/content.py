"""Report content (spec 5.5): the shape, its limits, and the extra rules for publication. The
same checks run when a draft is saved and again, with the publication rules, when it is
published. Messages are the spec's (7.8)."""

import re
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.inspections.models import MAX_ATTENDEES, MAX_SUMMARY
from app.viewings.rules import invalid

MAX_ROOMS = 40
MAX_OBSERVATIONS = 30
MAX_METERS = 10
MAX_ROOM_PHOTOS = 30
MAX_OBSERVATION_PHOTOS = 10
MAX_ROOM_NAME = 80
MAX_TEXT = 2000
MAX_OBSERVATION = 1000
READING = re.compile(r"[0-9]+(\.[0-9]+)?")  # ASCII digits only (`\d` takes any script)
STARTER_ROOMS = (
    "Entrance and hallway",
    "Living room",
    "Kitchen",
    "Bathroom",
    "Bedroom 1",
    "Outside areas",
)
ROOM_NAME_MESSAGE = "Enter a room name of up to 80 characters"
OBSERVATION_MESSAGE = "Describe the observation in up to 1,000 characters"
READING_MESSAGE = "Enter the reading as digits, for example 012345.6"
NO_ROOMS = "Add at least one room before publishing"
NO_CONDITION = "Choose a condition for every room before publishing"
DATE_MESSAGE = "Enter the date the inspection was carried out (not in the future)"
DUPLICATE_ID = "Each room, observation and meter needs its own id"
TEXT_MESSAGE = "Enter up to 2,000 characters"


def _limit(limit: int, items: str) -> str:
    return f"This report has reached the limit of {limit} {items}"


class ObservationIn(BaseModel):
    id: UUID
    text: str = Field(max_length=20000)
    severity: Literal["info", "minor", "attention", "urgent"]
    follow_up: bool = False
    photo_ids: list[UUID] = Field(default_factory=list, max_length=1000)


class RoomIn(BaseModel):
    id: UUID
    name: str = Field(max_length=20000)
    condition: Literal["good", "fair", "poor", "not_inspected"] | None = None
    notes: str = Field(default="", max_length=20000)
    inventory_changes: str = Field(default="", max_length=20000)
    photo_ids: list[UUID] = Field(default_factory=list, max_length=1000)
    observations: list[ObservationIn] = Field(default_factory=list, max_length=1000)


class MeterIn(BaseModel):
    id: UUID
    type: Literal["electricity", "gas", "water", "heat", "other"]
    label: str = Field(default="", max_length=80)
    serial: str = Field(default="", max_length=40)
    reading: str = Field(default="", max_length=20)  # required to publish
    unit: str = Field(default="", max_length=10)
    photo_id: UUID | None = None


class ContentIn(BaseModel):
    rooms: list[RoomIn] = Field(default_factory=list, max_length=1000)
    meters: list[MeterIn] = Field(default_factory=list, max_length=1000)


def clean(content: ContentIn) -> dict[str, Any]:
    """Check the limits and lengths and return the stored JSON (trimmed text, string ids)."""
    if len(content.rooms) > MAX_ROOMS:
        raise invalid("content", _limit(MAX_ROOMS, "rooms"), None)
    if len(content.meters) > MAX_METERS:
        raise invalid("content", _limit(MAX_METERS, "meter readings"), None)
    seen: set[UUID] = set()

    def unique(item_id: UUID) -> str:
        if item_id in seen:
            raise invalid("content", DUPLICATE_ID, None)
        seen.add(item_id)
        return str(item_id)

    def text(value: str, limit: int, message: str) -> str:
        value = value.strip()
        if len(value) > limit:
            raise invalid("content", message, None)
        return value

    rooms = []
    for r in content.rooms:
        name = r.name.strip()
        if not 1 <= len(name) <= MAX_ROOM_NAME:
            raise invalid("content", ROOM_NAME_MESSAGE, None)
        if len(r.observations) > MAX_OBSERVATIONS:
            raise invalid("content", _limit(MAX_OBSERVATIONS, "observations in a room"), None)
        if len(r.photo_ids) > MAX_ROOM_PHOTOS:
            raise invalid("content", _limit(MAX_ROOM_PHOTOS, "photos in a room"), None)
        observations = []
        for o in r.observations:
            words = o.text.strip()
            if not 1 <= len(words) <= MAX_OBSERVATION:
                raise invalid("content", OBSERVATION_MESSAGE, None)
            if len(o.photo_ids) > MAX_OBSERVATION_PHOTOS:
                raise invalid(
                    "content", _limit(MAX_OBSERVATION_PHOTOS, "photos for an observation"), None
                )
            observations.append(
                {
                    "id": unique(o.id),
                    "text": words,
                    "severity": o.severity,
                    "follow_up": o.follow_up,
                    "photo_ids": [str(p) for p in dict.fromkeys(o.photo_ids)],
                }
            )
        rooms.append(
            {
                "id": unique(r.id),
                "name": name,
                "condition": r.condition,
                "notes": text(r.notes, MAX_TEXT, TEXT_MESSAGE),
                "inventory_changes": text(r.inventory_changes, MAX_TEXT, TEXT_MESSAGE),
                "photo_ids": [str(p) for p in dict.fromkeys(r.photo_ids)],
                "observations": observations,
            }
        )
    meters = []
    for m in content.meters:
        reading = m.reading.strip()
        if reading and not READING.fullmatch(reading):
            raise invalid("content", READING_MESSAGE, None)
        meters.append(
            {
                "id": unique(m.id),
                "type": m.type,
                "label": m.label.strip(),
                "serial": m.serial.strip(),
                "reading": reading,
                "unit": m.unit.strip(),
                "photo_id": str(m.photo_id) if m.photo_id else None,
            }
        )
    return {"rooms": rooms, "meters": meters}


def check_text(attendees: str, summary: str) -> tuple[str, str]:
    clean_attendees, clean_summary = attendees.strip(), summary.strip()
    if len(clean_attendees) > MAX_ATTENDEES:
        raise invalid("attendees", "Enter up to 500 characters", None)
    if len(clean_summary) > MAX_SUMMARY:
        raise invalid("summary", "Enter up to 5,000 characters", None)
    return clean_attendees, clean_summary


def file_ids(content: dict[str, Any]) -> list[UUID]:
    """Every file the content refers to, once, in order."""
    found: list[str] = []
    for r in content["rooms"]:
        found += r["photo_ids"]
        for o in r["observations"]:
            found += o["photo_ids"]
    found += [m["photo_id"] for m in content["meters"] if m["photo_id"]]
    return [UUID(f) for f in dict.fromkeys(found)]


def check_publishable(content: dict[str, Any]) -> None:
    if not content["rooms"]:
        raise invalid("content", NO_ROOMS, None)
    if any(r["condition"] is None for r in content["rooms"]):
        raise invalid("content", NO_CONDITION, None)
    if any(not m["reading"] for m in content["meters"]):
        raise invalid("content", READING_MESSAGE, None)


def observation_ids(content: dict[str, Any]) -> list[str]:
    return [o["id"] for r in content["rooms"] for o in r["observations"]]


def find_observation(
    content: dict[str, Any], observation_id: str
) -> tuple[str, dict[str, Any]] | None:
    """(room name, observation) for an observation id, or None."""
    for r in content["rooms"]:
        for o in r["observations"]:
            if o["id"] == observation_id:
                return r["name"], o
    return None


def starter_content() -> dict[str, Any]:
    return {
        "rooms": [
            {
                "id": str(uuid4()),
                "name": name,
                "condition": None,
                "notes": "",
                "inventory_changes": "",
                "photo_ids": [],
                "observations": [],
            }
            for name in STARTER_ROOMS
        ],
        "meters": [],
    }
