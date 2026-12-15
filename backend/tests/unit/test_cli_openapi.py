import json
from pathlib import Path

import pytest

from app.cli import export_openapi


def test_export_openapi_writes_paths(tmp_path: Path) -> None:
    out = tmp_path / "openapi.json"
    export_openapi(out)
    spec = json.loads(out.read_text())
    assert "/api/v1/auth/me" in spec["paths"]
    assert "/api/v1/members/invite" in spec["paths"]
    assert out.read_text().endswith("\n")


async def test_docs_routes_only_exist_in_local_env() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.core.config import Settings
    from app.main import create_app

    for env, expected in (("local", 200), ("dev", 404), ("prod", 404)):
        app = create_app(
            Settings(
                env=env,
                cognito_user_pool_id="p",
                cognito_client_id="c",
                cognito_domain="https://auth.test",
                report_ip_salt="r" * 32,
            )
        )
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            for path in ("/api/docs", "/api/redoc", "/api/openapi.json"):
                assert (await c.get(path)).status_code == expected, (env, path)


def test_export_openapi_still_works_when_docs_are_disabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PP_ENV", "dev")
    out = tmp_path / "openapi.json"
    export_openapi(out)
    assert "/api/v1/auth/me" in json.loads(out.read_text())["paths"]
