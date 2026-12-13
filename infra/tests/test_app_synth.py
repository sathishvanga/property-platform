import json
import os
import subprocess
import sys
from pathlib import Path

INFRA = Path(__file__).resolve().parent.parent
OPERATOR_ENV = {
    "PP_ENV": "dev",
    "PP_AWS_ACCOUNT": "123456789012",
    "PP_DOMAIN_NAME": "example.com",
    "PP_HOSTED_ZONE_ID": "Z0123456789ABC",
    "PP_ALARM_EMAIL": "ops@example.test",
    "PP_GITHUB_REPO": "owner/repo",
}


def test_whole_app_synthesises_without_credentials_or_cycles(tmp_path: Path) -> None:
    # The real app.py, with no AWS variables at all: a dependency cycle or a lookup fails here.
    env = {"HOME": os.environ.get("HOME", "/tmp"), "PATH": os.environ["PATH"], **OPERATOR_ENV}
    env["CDK_OUTDIR"] = str(tmp_path)
    result = subprocess.run(
        [sys.executable, "app.py"], cwd=INFRA, env=env, capture_output=True, text=True, timeout=300
    )
    assert result.returncode == 0, result.stderr
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    artifacts = manifest["artifacts"]
    data_deps = artifacts["PpData-dev"].get("dependencies", [])
    assert not any(d.startswith(("PpWeb", "PpApp", "PpMonitoring")) for d in data_deps)
    assert "PpData-dev" in artifacts["PpWeb-dev"]["dependencies"]
    warnings = [
        e["data"]
        for a in artifacts.values()
        for entries in a.get("metadata", {}).values()
        for e in entries
        if e["type"] in ("aws:cdk:warning", "aws:cdk:error")
    ]
    assert warnings == []


def test_no_separate_local_dev_auth_stack_and_dev_wires_laptop_access(tmp_path: Path) -> None:
    env = {
        "HOME": os.environ.get("HOME", "/tmp"),
        "PATH": os.environ["PATH"],
        **OPERATOR_ENV,
        "PP_DB_ALLOWED_CIDRS": "203.0.113.7/32",
        "CDK_OUTDIR": str(tmp_path),
    }
    result = subprocess.run(
        [sys.executable, "app.py"], cwd=INFRA, env=env, capture_output=True, text=True, timeout=300
    )
    assert result.returncode == 0, result.stderr
    artifacts = json.loads((tmp_path / "manifest.json").read_text())["artifacts"]
    assert "PpLocalDevAuth" not in artifacts
    auth = json.loads((tmp_path / "PpAuth-dev.template.json").read_text())
    assert "LocalClientId" in auth["Outputs"]
    data = json.loads((tmp_path / "PpData-dev.template.json").read_text())
    assert "DbEndpoint" in data["Outputs"]
