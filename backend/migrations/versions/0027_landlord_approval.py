"""a self-managed landlord is approved once before advertising, like an agency

Until now a workspace advertising as "Private landlord" was approved by its name alone. Now every
workspace starts waiting and an operator decides, whatever its name.

Revision ID: 0027
Revises: 0026
"""

from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

USER = "nullif(current_setting('app.user_id', true), '')::uuid"
DEFINER = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
PLAIN = "SET search_path = pg_catalog, public, pg_temp"

# The three functions as migration 0024 wrote them, each with a slot for the part that changes.
LABEL_FN = """
    CREATE OR REPLACE FUNCTION agencies_label_review() RETURNS trigger
      LANGUAGE plpgsql {plain} AS $fn$
    BEGIN
      NEW.advertising_status := {status};
      NEW.advertising_note := '';
      RETURN NEW;
    END
    $fn$
"""
WORKSPACE_FN = """
    CREATE OR REPLACE FUNCTION create_self_managed_workspace(
      p_owner uuid, p_name text, p_label text
    ) RETURNS TABLE (agency_id uuid, membership_id uuid)
      LANGUAGE plpgsql VOLATILE SECURITY DEFINER
      SET search_path = pg_catalog, public, pg_temp AS $fn$
    DECLARE
      v_slug text;
      v_agency uuid;
      v_membership uuid;
      v_constraint text;
    BEGIN
      IF p_owner IS NULL OR p_owner IS DISTINCT FROM {user} THEN
        RAISE EXCEPTION 'a workspace can only be created for the scoped user'
          USING ERRCODE = 'insufficient_privilege';
      END IF;
      IF char_length(btrim(coalesce(p_name, ''))) NOT BETWEEN 1 AND 120 THEN
        RAISE EXCEPTION 'workspace name must be 1 to 120 characters'
          USING ERRCODE = 'check_violation';
      END IF;
      LOOP
        v_slug := 'landlord-' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 12);
        EXIT WHEN NOT EXISTS (SELECT 1 FROM agencies a WHERE a.slug = v_slug);
      END LOOP;
      IF EXISTS (
        SELECT 1 FROM agencies a WHERE a.kind = 'self_managed' AND a.owner_user_id = p_owner
      ) THEN
        RAISE EXCEPTION 'workspace_exists' USING ERRCODE = 'P0001';
      END IF;
      BEGIN
        INSERT INTO agencies (name, slug, kind, owner_user_id, public_label, advertising_status)
          VALUES (btrim(p_name), v_slug, 'self_managed', p_owner, btrim(p_label), {status})
          RETURNING id INTO v_agency;
      EXCEPTION WHEN unique_violation THEN
        GET STACKED DIAGNOSTICS v_constraint = CONSTRAINT_NAME;
        IF v_constraint = 'agencies_one_self_managed_per_owner' THEN
          RAISE EXCEPTION 'workspace_exists' USING ERRCODE = 'P0001';
        END IF;
        RAISE;
      END;
      INSERT INTO memberships (agency_id, user_id, role_id, status)
        VALUES (v_agency, p_owner, (SELECT id FROM roles WHERE key = 'owner_landlord'), 'active')
        RETURNING id INTO v_membership;
      RETURN QUERY SELECT v_agency, v_membership;
    END
    $fn$
"""
ACTION_FN = """
    CREATE OR REPLACE FUNCTION operator_workspace_action(
      p_id uuid, p_action text, p_reason text, p_label text
    ) RETURNS uuid LANGUAGE plpgsql VOLATILE {definer} AS $fn$
    DECLARE
      v_operator uuid;
      v_row agencies%ROWTYPE;
      v_action text;
      v_id uuid;
    BEGIN
      v_operator := operator_check();
      SELECT a.* INTO v_row FROM agencies a WHERE a.id = p_id FOR UPDATE;
      IF NOT FOUND THEN
        RAISE EXCEPTION 'not_found' USING ERRCODE = 'P0001';
      END IF;
      IF p_action = 'approve' THEN
        IF v_row.advertising_status = 'approved' THEN
          RAISE EXCEPTION 'no_change' USING ERRCODE = 'P0001';
        END IF;
        -- The operator approved the name they were shown; a rename in between is refused.
        IF p_label IS DISTINCT FROM v_row.public_label THEN
          RAISE EXCEPTION 'stale_state' USING ERRCODE = 'P0001';
        END IF;
        UPDATE agencies SET advertising_status = 'approved', advertising_note = ''
          WHERE id = p_id;
        v_action := 'advertising.approve';
      ELSIF p_action = 'refuse' THEN
{refuse_guard}        IF v_row.advertising_status = 'refused' THEN
          RAISE EXCEPTION 'no_change' USING ERRCODE = 'P0001';
        END IF;
        UPDATE agencies SET advertising_status = 'refused', advertising_note = btrim(p_reason)
          WHERE id = p_id;
        v_action := 'advertising.refuse';
      ELSIF p_action = 'suspend' THEN
        IF v_row.status = 'suspended' THEN
          RAISE EXCEPTION 'no_change' USING ERRCODE = 'P0001';
        END IF;
        UPDATE agencies SET status = 'suspended', suspension_note = btrim(p_reason)
          WHERE id = p_id;
        v_action := 'workspace.suspend';
      ELSIF p_action = 'reinstate' THEN
        IF v_row.status = 'active' THEN
          RAISE EXCEPTION 'no_change' USING ERRCODE = 'P0001';
        END IF;
        UPDATE agencies SET status = 'active', suspension_note = '' WHERE id = p_id;
        v_action := 'workspace.reinstate';
      ELSE
        RAISE EXCEPTION 'unknown action' USING ERRCODE = 'invalid_parameter_value';
      END IF;
      INSERT INTO operator_actions (action, agency_id, operator_user_id, reason)
        VALUES (v_action, p_id, v_operator, btrim(p_reason)) RETURNING id INTO v_id;
      RETURN v_id;
    END
    $fn$
"""

# What 0024 did, for the downgrade.
OLD_LABEL_STATUS = (
    "CASE WHEN NEW.kind = 'self_managed' "
    "AND lower(btrim(NEW.public_label)) = 'private landlord' THEN 'approved' ELSE 'waiting' END"
)
OLD_WORKSPACE_STATUS = (
    "CASE WHEN lower(btrim(p_label)) = 'private landlord' THEN 'approved' ELSE 'waiting' END"
)
OLD_REFUSE_GUARD = """\
        -- "Private landlord" needs no look and is approved by its name alone (D9, D11), so a
        -- refusal would be undone by renaming away and back. Suspension is the tool (D46).
        IF v_row.kind = 'self_managed'
           AND lower(btrim(v_row.public_label)) = 'private landlord' THEN
          RAISE EXCEPTION 'private_landlord' USING ERRCODE = 'P0001';
        END IF;
"""


def _functions(label_status: str, workspace_status: str, refuse_guard: str) -> list[str]:
    return [
        LABEL_FN.format(plain=PLAIN, status=label_status),
        WORKSPACE_FN.format(user=USER, status=workspace_status),
        ACTION_FN.format(definer=DEFINER, refuse_guard=refuse_guard),
    ]


UPGRADE = [
    *_functions("'waiting'", "'waiting'", ""),
    # Landlords who were never looked at now wait: their published listings leave the public site
    # (nothing is deleted) and return when an operator approves them. One whose latest decision
    # by an operator was an approval, under an earlier name, keeps it.
    """
    UPDATE agencies a SET advertising_status = 'waiting'
      WHERE a.kind = 'self_managed' AND a.advertising_status = 'approved'
        AND (
          SELECT oa.action FROM operator_actions oa
          WHERE oa.agency_id = a.id
            AND oa.action IN ('advertising.approve', 'advertising.refuse')
          ORDER BY oa.created_at DESC, oa.id DESC LIMIT 1
        ) IS DISTINCT FROM 'advertising.approve'
    """,
]

DOWNGRADE = [
    *_functions(OLD_LABEL_STATUS, OLD_WORKSPACE_STATUS, OLD_REFUSE_GUARD),
    # Under the old rule this name is always approved.
    """
    UPDATE agencies SET advertising_status = 'approved', advertising_note = ''
      WHERE kind = 'self_managed' AND lower(btrim(public_label)) = 'private landlord'
    """,
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
