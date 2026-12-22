from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.evidence.files import FileRow, Limits, Subject, register_subject, subject
from app.evidence.models import EvidenceFile
from app.inspections.models import InspectionReport  # noqa: F401 - the subject's model


def _row(subject_type: str, **ids: object) -> FileRow:
    values: dict[str, object] = {
        "issue_id": None,
        "complaint_id": None,
        "issue_update_id": None,
        "complaint_update_id": None,
        "inspection_id": None,
        "deposit_id": None,
        **ids,
    }
    return FileRow(
        id=uuid4(), subject_type=subject_type, property_id=uuid4(), uploaded_by=uuid4(),
        object_key="k", thumb_key=None, display_filename="n", content_type="application/pdf",
        size_bytes=1, width=None, height=None, scan_status="clean", purged_at=None,
        captured_at=None, created_at=datetime.now(UTC), **values,  # type: ignore[arg-type]
    )  # fmt: skip


def test_each_record_type_dispatches_to_its_own_columns_and_limits() -> None:
    assert subject("issue").record_column is EvidenceFile.issue_id
    assert subject("issue").update_column is EvidenceFile.issue_update_id
    assert subject("complaint").record_column is EvidenceFile.complaint_id
    assert subject("complaint").update_column is EvidenceFile.complaint_update_id
    assert subject("inspection").record_column is EvidenceFile.inspection_id
    assert subject("inspection").update_column is None  # files join the inspection itself
    assert subject("issue").limits(None) == Limits(5, 50)
    assert subject("complaint").limits(None) == Limits(5, 50)
    assert subject("inspection").limits(None) == Limits(10, 200)
    assert subject("issue").view_permission == "issues.view"
    assert subject("inspection").view_permission == "inspections.view"
    assert [subject(k).keep_capture_time for k in ("issue", "complaint", "inspection")] == [
        False,
        False,
        True,
    ]
    # The 8a messages are unchanged for issues and complaints.
    assert subject("issue").too_many.format(limit=5) == "You can attach up to 5 files at a time"
    assert (
        subject("complaint").record_full.format(limit=50)
        == "This record already has the maximum of 50 files"
    )
    assert subject("inspection").too_many.format(limit=10) == "You can add up to 10 files at a time"
    assert (
        subject("inspection").record_full.format(limit=200)
        == "This inspection already has the maximum of 200 photos and files"
    )


def test_file_rows_read_the_record_of_their_own_type() -> None:
    issue, update, complaint, inspection = uuid4(), uuid4(), uuid4(), uuid4()
    row = _row("issue", issue_id=issue, issue_update_id=update, complaint_id=complaint)
    assert (row.record_id, row.update_id) == (issue, update)
    row = _row("complaint", complaint_id=complaint, issue_id=issue)
    assert (row.record_id, row.update_id) == (complaint, None)
    row = _row("inspection", inspection_id=inspection, issue_id=issue)
    assert (row.record_id, row.update_id) == (inspection, None)


def test_an_unknown_record_type_raises_rather_than_falling_back() -> None:
    with pytest.raises(ValueError, match="viewing"):
        subject("viewing")
    row = _row("viewing", issue_id=uuid4())
    with pytest.raises(ValueError, match="viewing"):
        row.record_id  # noqa: B018
    with pytest.raises(ValueError, match="viewing"):
        row.update_id  # noqa: B018


def test_a_type_cannot_be_registered_twice_with_different_rules() -> None:
    register_subject(subject("issue"))  # the same entry again is harmless
    changed = Subject(**{**subject("issue").__dict__, "view_permission": "complaints.view"})
    with pytest.raises(ValueError, match="already registered"):
        register_subject(changed)
