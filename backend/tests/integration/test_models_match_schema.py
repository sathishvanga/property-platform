import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models_registry import Base

pytestmark = pytest.mark.integration


async def test_every_model_column_exists_in_the_database(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT table_name, column_name FROM information_schema.columns "
                    "WHERE table_schema = 'public'"
                )
            )
        ).all()
    db_columns = {(t, c) for t, c in rows}
    missing = [
        (table.name, column.name)
        for table in Base.metadata.sorted_tables
        for column in table.columns
        if (table.name, column.name) not in db_columns
    ]
    assert missing == []


def test_registry_knows_portfolio_tables() -> None:
    assert {"properties", "property_landlords", "tenancies", "tenancy_tenants"} <= set(
        Base.metadata.tables
    )
