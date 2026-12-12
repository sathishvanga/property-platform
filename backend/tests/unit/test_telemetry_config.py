from app.core.config import Settings
from app.main import AUTH_PATH_PREFIX, TELEMETRY_CONFIG, create_app


def test_auth_routes_excluded_from_native_telemetry() -> None:
    exclude = TELEMETRY_CONFIG["exclude"]
    assert exclude is not None
    assert exclude({"path": f"{AUTH_PATH_PREFIX}/callback", "query_string": b"code=x&state=y"})
    assert exclude({"path": AUTH_PATH_PREFIX})
    assert not exclude({"path": "/api/v1/authors"})
    assert not exclude({"path": "/api/v1/health"})


def test_exception_recording_disabled_and_config_applied_to_app() -> None:
    assert TELEMETRY_CONFIG["logs"] is False
    app = create_app(Settings())
    assert app._telemetry["exclude"] is TELEMETRY_CONFIG["exclude"]  # noqa: SLF001
    assert app._telemetry["logs"] is False  # noqa: SLF001
