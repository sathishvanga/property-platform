"""why a listing is not public, for the operator console; terms accepted after creation

Revision ID: 0025
Revises: 0024
"""

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
USER = "nullif(current_setting('app.user_id', true), '')::uuid"
DEFINER = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
RUNTIME_FUNCTIONS = ("operator_workspace_states(uuid[])", "accept_agency_terms(text)")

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
    # An agency made for someone has no acceptance (spec 12, D88). The runtime role still has no
    # grant on the terms columns: this is the only way to fill them, for the scoped person in the
    # scoped agency, once. True when this call recorded it, false when one was already there.
    f"""
    CREATE FUNCTION accept_agency_terms(p_version text) RETURNS boolean
      LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    DECLARE
      v_agency uuid := {AGENCY};
      v_user uuid := {USER};
    BEGIN
      IF v_agency IS NULL OR v_user IS NULL OR NOT EXISTS (
        SELECT 1 FROM memberships m JOIN roles r ON r.id = m.role_id
        WHERE m.agency_id = v_agency AND m.user_id = v_user AND m.status = 'active'
          AND m.accepted_at IS NOT NULL AND r.key = 'agency_admin'
      ) THEN
        RAISE EXCEPTION 'the terms can only be accepted by an admin of the agency'
          USING ERRCODE = 'insufficient_privilege';
      END IF;
      IF coalesce(btrim(p_version), '') = '' THEN
        RAISE EXCEPTION 'a terms version is needed' USING ERRCODE = 'invalid_parameter_value';
      END IF;
      UPDATE agencies
        SET terms_version = p_version, terms_accepted_at = now(), terms_accepted_by = v_user
        WHERE id = v_agency AND kind = 'agency' AND status = 'active'
          AND terms_accepted_at IS NULL;
      IF FOUND THEN
        RETURN true;
      END IF;
      IF EXISTS (SELECT 1 FROM agencies a WHERE a.id = v_agency AND a.status <> 'active') THEN
        RAISE EXCEPTION 'workspace_suspended' USING ERRCODE = 'P0001';
      END IF;
      RETURN false;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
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
