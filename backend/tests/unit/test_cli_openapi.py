import json
from pathlib import Path

from app.cli import export_openapi


def test_export_openapi_writes_paths(tmp_path: Path) -> None:
    out = tmp_path / "openapi.json"
    export_openapi(out)
    spec = json.loads(out.read_text())
    assert "/api/v1/auth/me" in spec["paths"]
    assert "/api/v1/members/invite" in spec["paths"]
    assert out.read_text().endswith("\n")
