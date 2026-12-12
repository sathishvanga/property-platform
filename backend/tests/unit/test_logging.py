import json
import logging

from app.core.logging import JsonFormatter, mask_email
from app.core.request_context import RequestInfo, reset_request_info, set_request_info


def test_mask_email() -> None:
    assert mask_email("jane.doe@example.com") == "j***@example.com"
    assert mask_email("not-an-email") == "***"


def test_json_formatter_includes_request_context_and_fields() -> None:
    token = set_request_info(RequestInfo(request_id="r1", user_id="u1", agency_id="a1"))
    try:
        record = logging.LogRecord("x", logging.INFO, __file__, 1, "hello", None, None)
        record.fields = {"status": 200}
        out = json.loads(JsonFormatter().format(record))
    finally:
        reset_request_info(token)
    assert out["msg"] == "hello"
    assert out["level"] == "INFO"
    assert out["request_id"] == "r1"
    assert out["user_id"] == "u1"
    assert out["agency_id"] == "a1"
    assert out["status"] == 200


def _format_exception(exc: BaseException) -> dict[str, object]:
    record = logging.LogRecord(
        "x", logging.ERROR, __file__, 1, "boom", None, (type(exc), exc, exc.__traceback__)
    )
    return json.loads(JsonFormatter().format(record))  # type: ignore[no-any-return]


def test_db_driver_errors_never_leak_parameters_or_key_detail() -> None:
    from sqlalchemy.exc import IntegrityError

    email = "jane.doe@example.com"
    cause = Exception(
        "duplicate key value violates unique constraint\n"
        f"DETAIL:  Key (email)=({email}) already exists."
    )
    try:
        raise IntegrityError(
            "INSERT INTO users (email, full_name) VALUES ($1, $2)",
            {"email": email, "name": "Jane Doe"},
            cause,
        )
    except IntegrityError as exc:
        out = _format_exception(exc)
    line = json.dumps(out)
    assert email not in line and "Jane Doe" not in line
    assert "IntegrityError" in line
    assert "test_db_driver_errors" in line  # traceback frames are kept


def test_scrubber_strips_parameter_blocks_detail_and_emails_from_any_exception() -> None:
    try:
        raise RuntimeError(
            "failed [parameters: ('a@b.com', 'Jane')] Key (email)=(a@b.com) x c@d.org"
        )
    except RuntimeError as exc:
        line = json.dumps(_format_exception(exc))
    for leaked in ("a@b.com", "c@d.org", "Jane", "parameters:"):
        assert leaked not in line
    assert "RuntimeError" in line


def test_error_fields_passed_via_fields_extra_are_emitted() -> None:
    import asyncio

    from botocore.exceptions import ClientError

    from app.access.service import _idp_errors

    records: list[logging.LogRecord] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    logger = logging.getLogger("app.access.service")
    handler = Capture()
    logger.addHandler(handler)

    async def go(code: str) -> None:
        try:
            async with _idp_errors():
                raise ClientError({"Error": {"Code": code, "Message": "m"}}, "AdminCreateUser")
        except Exception:  # noqa: S110 - only the emitted log record matters here
            pass

    try:
        asyncio.run(go("UserNotFoundException"))
        asyncio.run(go("Throttling"))
    finally:
        logger.removeHandler(handler)
    lines = [json.loads(JsonFormatter().format(r)) for r in records]
    assert lines[0]["error_code"] == "UserNotFoundException"
    assert lines[1]["error_type"] == "ClientError"


def test_scrubber_redacts_wrapped_blocks_and_parenthesised_values() -> None:
    try:
        raise RuntimeError(
            "insert failed\n[SQL: INSERT INTO users VALUES ($1)]\n"
            "[parameters: ('Jane (JD)\nDoe', 'x')]\nDETAIL:  Key (full_name)=(Jane (JD) Doe) exists"
        )
    except RuntimeError as exc:
        line = json.dumps(_format_exception(exc))
    for leaked in ("Jane", "Doe", "JD", "INSERT INTO"):
        assert leaked not in line
