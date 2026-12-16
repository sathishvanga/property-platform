import logging

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError

from app.agreements.uploads import _scan_result
from tests.fakes import FakeDocumentStore


class _Raises:
    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    async def result(self, store: object, key: str) -> str:
        raise self.exc


def _client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "secret text"}}, "GetObjectTagging")


@pytest.mark.parametrize("code", ["NoSuchKey", "404"])
async def test_a_missing_object_is_pending_without_an_error_log(
    code: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR):
        result = await _scan_result(_Raises(_client_error(code)), FakeDocumentStore(), "k")  # type: ignore[arg-type]
    assert result == "pending" and caplog.records == []


@pytest.mark.parametrize(
    "exc",
    [
        _client_error("InternalError"),
        _client_error("AccessDenied"),
        _client_error("403"),
        EndpointConnectionError(endpoint_url="http://x"),
    ],
)
async def test_other_storage_errors_are_pending_and_logged_without_their_text(
    exc: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR):
        result = await _scan_result(_Raises(exc), FakeDocumentStore(), "key-1")  # type: ignore[arg-type]
    assert result == "pending"
    assert len(caplog.records) == 1
    text = str(caplog.records[0].__dict__)
    assert "secret text" not in text and "key-1" not in text
    assert caplog.records[0].levelno == logging.ERROR
    if isinstance(exc, ClientError):
        assert exc.response["Error"]["Code"] in text
