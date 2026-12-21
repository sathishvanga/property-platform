"""tenancies: a last day after today is stored on an active tenancy (the daily job ends it once
that day has passed), and the overlap rule runs to that day

The downgrade is for development only: a tenancy with a scheduled end is marked ended, because
the older rules cannot hold its last day on an active tenancy.

Revision ID: 0021
Revises: 0020
"""

from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def _constraints(ended_fields: str, last_day: str) -> list[str]:
    return [
        "ALTER TABLE tenancies DROP CONSTRAINT tenancies_ended_fields",
        f"ALTER TABLE tenancies ADD CONSTRAINT tenancies_ended_fields CHECK ({ended_fields})",
        "ALTER TABLE tenancies DROP CONSTRAINT tenancies_no_overlap",
        f"""
        ALTER TABLE tenancies ADD CONSTRAINT tenancies_no_overlap EXCLUDE USING gist (
          property_id WITH =,
          daterange(start_date, coalesce({last_day}, 'infinity'::date), '[]') WITH &&
        ) WHERE (status = 'active')
        """,
    ]


# A last day and its reason go together; an ended tenancy has them, an active one may (the end
# is scheduled), a draft or cancelled one never does.
UPGRADE = _constraints(
    "(ended_on IS NULL) = (end_reason IS NULL) "
    "AND (status <> 'ended' OR ended_on IS NOT NULL) "
    "AND (ended_on IS NULL OR status IN ('active', 'ended'))",
    "ended_on, end_date",
)

DOWNGRADE = [
    # Row-level security is lifted for the data step (the owner is not a superuser).
    "ALTER TABLE tenancies NO FORCE ROW LEVEL SECURITY",
    "UPDATE tenancies SET status = 'ended' WHERE status = 'active' AND ended_on IS NOT NULL",
    "ALTER TABLE tenancies FORCE ROW LEVEL SECURITY",
    *_constraints(
        "(status = 'ended') = (ended_on IS NOT NULL AND end_reason IS NOT NULL)", "end_date"
    ),
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
