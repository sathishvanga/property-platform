"""row-level security and runtime grants

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
USER = "nullif(current_setting('app.user_id', true), '')::uuid"

# asyncpg rejects multi-statement strings, so each statement is executed on its own.
UPGRADE_STATEMENTS = [
    "GRANT SELECT ON roles, permissions, role_permissions TO app_user",
    "GRANT SELECT, INSERT, UPDATE ON users TO app_user",
    "GRANT SELECT ON agencies TO app_user",
    "GRANT SELECT, INSERT, UPDATE ON memberships TO app_user",
    "GRANT SELECT, INSERT ON audit_log TO app_user",
    "GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO app_user",
    "ALTER TABLE agencies ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE agencies FORCE ROW LEVEL SECURITY",
    f"""
    CREATE POLICY agencies_select ON agencies FOR SELECT USING (
      id = {AGENCY}
      OR EXISTS (SELECT 1 FROM memberships m WHERE m.agency_id = agencies.id AND m.user_id = {USER})
    )
    """,  # noqa: S608 - constants only, no user input
    # The migrator (owner) can still read and create agencies, e.g. from the seed CLI.
    "CREATE POLICY agencies_owner_select ON agencies FOR SELECT TO app_migrator USING (true)",
    "CREATE POLICY agencies_owner_insert ON agencies FOR INSERT TO app_migrator WITH CHECK (true)",
    "ALTER TABLE memberships ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE memberships FORCE ROW LEVEL SECURITY",
    f"""
    CREATE POLICY memberships_select ON memberships FOR SELECT
      USING (agency_id = {AGENCY} OR user_id = {USER})
    """,
    f"""
    CREATE POLICY memberships_insert ON memberships FOR INSERT
      WITH CHECK (agency_id = {AGENCY})
    """,
    f"""
    CREATE POLICY memberships_update ON memberships FOR UPDATE
      USING (agency_id = {AGENCY} OR user_id = {USER})
      WITH CHECK (agency_id = {AGENCY} OR user_id = {USER})
    """,
    "ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE audit_log FORCE ROW LEVEL SECURITY",
    f"CREATE POLICY audit_select ON audit_log FOR SELECT USING (agency_id = {AGENCY})",
    f"""
    CREATE POLICY audit_insert ON audit_log FOR INSERT
      WITH CHECK (agency_id IS NULL OR agency_id = {AGENCY})
    """,
    # Policies alone let a user-scoped session rewrite agency_id/role_id on its own rows.
    """
    CREATE FUNCTION memberships_immutable_keys() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.user_id IS DISTINCT FROM OLD.user_id
         OR NEW.role_id IS DISTINCT FROM OLD.role_id THEN
        RAISE EXCEPTION 'memberships.agency_id, user_id and role_id are immutable';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER memberships_immutable_keys BEFORE UPDATE ON memberships
      FOR EACH ROW EXECUTE FUNCTION memberships_immutable_keys()
    """,
]

DOWNGRADE_STATEMENTS = [
    "DROP TRIGGER memberships_immutable_keys ON memberships",
    "DROP FUNCTION memberships_immutable_keys()",
    "DROP POLICY audit_insert ON audit_log",
    "DROP POLICY audit_select ON audit_log",
    "ALTER TABLE audit_log NO FORCE ROW LEVEL SECURITY",
    "ALTER TABLE audit_log DISABLE ROW LEVEL SECURITY",
    "DROP POLICY memberships_update ON memberships",
    "DROP POLICY memberships_insert ON memberships",
    "DROP POLICY memberships_select ON memberships",
    "ALTER TABLE memberships NO FORCE ROW LEVEL SECURITY",
    "ALTER TABLE memberships DISABLE ROW LEVEL SECURITY",
    "DROP POLICY agencies_owner_insert ON agencies",
    "DROP POLICY agencies_owner_select ON agencies",
    "DROP POLICY agencies_select ON agencies",
    "ALTER TABLE agencies NO FORCE ROW LEVEL SECURITY",
    "ALTER TABLE agencies DISABLE ROW LEVEL SECURITY",
    "REVOKE ALL ON roles, permissions, role_permissions, users, agencies, memberships, audit_log"
    " FROM app_user",
]


def upgrade() -> None:
    for stmt in UPGRADE_STATEMENTS:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE_STATEMENTS:
        op.execute(stmt)
