"""landlords manage their own properties: properties.manage_own and listings.manage_own

Revision ID: 0012
Revises: 0011
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

OWN_PERMISSIONS = ("properties.manage_own", "listings.manage_own")

UPGRADE = [
    """
    INSERT INTO permissions (id, key, description)
      VALUES (19, 'properties.manage_own',
              'Add properties and edit the properties one is a landlord of')
    """,
    """
    INSERT INTO permissions (id, key, description)
      VALUES (20, 'listings.manage_own', 'Run the listings of properties one is a landlord of')
    """,
    f"""
    INSERT INTO role_permissions (role_id, permission_id)
      SELECT r.id, p.id FROM roles r, permissions p
      WHERE r.key = 'landlord' AND p.key IN {OWN_PERMISSIONS!r}
    """,  # noqa: S608 - constants only, no user input
]

DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {OWN_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {OWN_PERMISSIONS!r}",  # noqa: S608 - constants only
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
