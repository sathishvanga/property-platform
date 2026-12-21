import argparse
import json
import logging
import sys
from typing import Any

import pytest

from app import cli
from app.core.config import Settings


def test_the_command_logs_json_to_stderr_and_keeps_its_summary_on_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], root_logging: None
) -> None:
    """The jobs log their warnings with their fields (ids and types only), and info lines are
    kept; the summary stays the only thing on stdout, so it still parses as JSON."""

    async def run(args: argparse.Namespace, settings: Settings, **_: Any) -> None:
        log = logging.getLogger("app.notifications.service")
        log.info("rent reminders run", extra={"fields": {"agency_id": "a-1"}})
        log.warning(
            "notification email failed",
            extra={"fields": {"type": "rent.unpaid", "error_type": "ClientError"}},
        )
        print(json.dumps({"rent_reminders_sent": 1}))

    monkeypatch.setattr(cli, "_run", run)
    monkeypatch.setattr(cli, "get_settings", lambda: Settings(env="local", log_level="INFO"))
    monkeypatch.setattr(sys, "argv", ["app.cli", "purge-applications"])
    cli.main()
    out, err = capsys.readouterr()
    assert json.loads(out) == {"rent_reminders_sent": 1}
    lines = [json.loads(line) for line in err.splitlines()]
    assert [(r["level"], r["msg"]) for r in lines] == [
        ("INFO", "rent reminders run"),
        ("WARNING", "notification email failed"),
    ]
    assert lines[0]["agency_id"] == "a-1"
    assert (lines[1]["type"], lines[1]["error_type"]) == ("rent.unpaid", "ClientError")
