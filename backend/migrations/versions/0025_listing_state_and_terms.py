"""why a listing is not public, for the operator console

Revision ID: 0025
Revises: 0024
"""

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

DEFINER = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
RUNTIME_FUNCTIONS = ("operator_workspace_states(uuid[])",)

UPGRADE = [
    # The public copy says only whether a workspace may advertise (`live`), not why it may not.
    # An operator reading reports needs the reason (spec 12, D89): the two states, nothing else.
    f"""
    CREATE FUNCTION operator_workspace_states(p_agencies uuid[]) RETURNS jsonb
      LANGUAGE plpgsql STABLE {DEFINER} AS $fn$
    BEGIN
      PERFORM operator_check();
      RETURN coalesce((
        SELECT jsonb_object_agg(a.id, jsonb_build_object(
          'status', a.status, 'advertising_status', a.advertising_status))
        FROM agencies a WHERE a.id = ANY (p_agencies)
      ), '{{}}'::jsonb);
    END
    $fn$
    """,
    *(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC" for fn in RUNTIME_FUNCTIONS),
    *(f"GRANT EXECUTE ON FUNCTION {fn} TO app_user" for fn in RUNTIME_FUNCTIONS),
]

DOWNGRADE = [f"DROP FUNCTION {fn}" for fn in reversed(RUNTIME_FUNCTIONS)]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
