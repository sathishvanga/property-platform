"""notifications about applications and viewings: category lettings, two target types

Revision ID: 0026
Revises: 0025
"""

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

OLD_CATEGORIES = (
    "'agreements', 'messages', 'issues', 'complaints', 'inspections', 'rent', 'tenancy'"
)
NEW_CATEGORIES = OLD_CATEGORIES + ", 'lettings'"
OLD_TARGETS = (
    "'agreement', 'conversation', 'issue', 'complaint', 'inspection', 'inspection_summary', "
    "'rent', 'tenancy'"
)
NEW_TARGETS = OLD_TARGETS + ", 'application', 'viewing'"


def _check(table: str, column: str, values: str) -> list[str]:
    return [
        f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_check",
        f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_check CHECK ({column} IN ({values}))",
    ]


UPGRADE = [
    *_check("notifications", "category", NEW_CATEGORIES),
    *_check("notifications", "target_type", NEW_TARGETS),
    *_check("notification_preferences", "category", NEW_CATEGORIES),
]

# Rows using the new values cannot satisfy the 0025 checks, so they are deleted first (row-level
# security is lifted for that step: the owner is not a superuser).
DOWNGRADE = [
    "ALTER TABLE notifications NO FORCE ROW LEVEL SECURITY",
    """
    DELETE FROM notifications
      WHERE category = 'lettings' OR target_type IN ('application', 'viewing')
    """,
    "ALTER TABLE notifications FORCE ROW LEVEL SECURITY",
    "DELETE FROM notification_preferences WHERE category = 'lettings'",
    *_check("notification_preferences", "category", OLD_CATEGORIES),
    *_check("notifications", "target_type", OLD_TARGETS),
    *_check("notifications", "category", OLD_CATEGORIES),
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
