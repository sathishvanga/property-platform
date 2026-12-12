from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

pytestmark = pytest.mark.integration
BACKEND = Path(__file__).resolve().parents[2]


def test_downgrade_to_base_and_upgrade_again(migrated_db: dict[str, str]) -> None:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", migrated_db["migrator"])
    command.downgrade(cfg, "0001")
    command.upgrade(cfg, "head")
