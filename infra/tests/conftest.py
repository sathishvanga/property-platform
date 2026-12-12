import pytest

from pp_infra.config import EnvConfig


@pytest.fixture
def cfg() -> EnvConfig:
    return EnvConfig(
        env="dev",
        account="111122223333",
        domain_name="example.com",
        hosted_zone_id="Z0123456789ABC",
        alarm_email="alerts@example.com",
        github_repo="owner/property-platform",
    )
