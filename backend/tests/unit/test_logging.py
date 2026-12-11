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
