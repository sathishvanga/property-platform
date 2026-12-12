"""people: lookup of a person's memberships in other agencies (for the erasure refusal)

Revision ID: 0008
Revises: 0007
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"

UPGRADE = [
    # Lets the owner (and so the SECURITY DEFINER function below) read memberships across
    # agencies. app_user never gets this policy.
    "CREATE POLICY memberships_owner_select ON memberships FOR SELECT TO app_migrator USING (true)",
    # True when the person holds an active or pending membership in an agency other than the
    # caller's current scope. Returns only a boolean, and only for the scoped agency.
    f"""
    CREATE FUNCTION person_other_agency_membership(p_user uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        SELECT {AGENCY} IS NOT NULL AND EXISTS (
          SELECT 1 FROM memberships
          WHERE user_id = p_user AND agency_id <> {AGENCY} AND status IN ('active', 'pending')
        )
    $fn$
    """,  # noqa: S608 - constants only, no user input
    "REVOKE ALL ON FUNCTION person_other_agency_membership(uuid) FROM PUBLIC",
    "GRANT EXECUTE ON FUNCTION person_other_agency_membership(uuid) TO app_user",
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    op.execute("DROP FUNCTION person_other_agency_membership(uuid)")
    op.execute("DROP POLICY memberships_owner_select ON memberships")
