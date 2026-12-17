from uuid import uuid4

import pytest

from app.evidence.files import FileRow, _record_column, _update_column


def test_an_unknown_record_type_raises_rather_than_falling_back_to_complaints() -> None:
    for column in (_record_column, _update_column):
        assert column("issue") is not column("complaint")
        with pytest.raises(ValueError, match="inspection"):
            column("inspection")
    row = FileRow(
        uuid4(), "inspection", uuid4(), None, None, None, None, uuid4(), "k", None, "n",
        "application/pdf", 1, None, None, "clean", None,
    )  # fmt: skip
    with pytest.raises(ValueError, match="inspection"):
        row.record_id  # noqa: B018
    with pytest.raises(ValueError, match="inspection"):
        row.update_id  # noqa: B018
