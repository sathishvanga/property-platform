from uuid import uuid4

import pytest
from fastapi.exceptions import RequestValidationError

from app.inspections.content import READING_MESSAGE, ContentIn, MeterIn, clean


def _meters(reading: str) -> ContentIn:
    return ContentIn(meters=[MeterIn(id=uuid4(), type="gas", reading=reading)])


@pytest.mark.parametrize("reading", ["012345.6", "7", " 42 ", ""])
def test_readings_of_ascii_digits_are_kept(reading: str) -> None:
    assert clean(_meters(reading))["meters"][0]["reading"] == reading.strip()


@pytest.mark.parametrize("reading", ["١٢٣", "１２３", "12.٣", "1.2.3", "12a", "-1"])
def test_readings_need_ascii_digits(reading: str) -> None:
    with pytest.raises(RequestValidationError) as raised:
        clean(_meters(reading))
    assert raised.value.errors()[0]["msg"] == READING_MESSAGE
