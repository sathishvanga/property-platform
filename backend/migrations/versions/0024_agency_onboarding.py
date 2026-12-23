"""agency onboarding: workspace status and advertising, invite timing, operator console

Revision ID: 0024
Revises: 0023
"""

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
USER = "nullif(current_setting('app.user_id', true), '')::uuid"
DEFINER = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
PLAIN = "SET search_path = pg_catalog, public, pg_temp"
# What a uuid looks like as text, as an SQL literal: the guard before a cast in a function.
UUID_TEXT = "'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'"
REDRESS = ("tpo", "property_redress", "other")
CMP_SCHEMES = (
    "client_money_protect",
    "money_shield",
    "propertymark",
    "rics",
    "safeagent",
    "ukala",
    "other",
)
STATED = "redress_scheme, redress_number, cmp_state, cmp_scheme, cmp_number, fees_url"
RUNTIME_COLUMNS = (
    f"contact_email, contact_phone, office_address, office_postcode, {STATED}, "
    "checklist_dismissed_at"
)
HISTORY_ACTIONS = (
    "workspace.create",
    "advertising.approve",
    "advertising.refuse",
    "workspace.suspend",
    "workspace.reinstate",
    "workspace.admin_invite",
    "operator.grant",
    "operator.revoke",
)
# The audit actions the operator activity log shows (spec D37).
ACTIVITY_ACTIONS = (
    "operator.workspace_create",
    "operator.advertising_approve",
    "operator.advertising_refuse",
    "operator.workspace_suspend",
    "operator.workspace_reinstate",
    "operator.admin_invite",
    "operator.grant",
    "operator.revoke",
    "operator.account_lookup",
    "operator.invite_resend",
    "marketplace.take_down",
    "marketplace.restore",
    "marketplace.dismiss",
)
PERMISSION_ROWS = [
    (50, "people.manage", "Invite, resend, remove and restore landlords and tenants"),
    (51, "platform.workspaces.view", "See the workspaces on the platform and their counts"),
    (52, "platform.workspaces.manage", "Review advertising, suspend, reinstate, recover"),
    (53, "platform.operators.manage", "See, add and remove platform operators"),
    (54, "platform.activity.view", "See the log of operator actions"),
    (55, "platform.accounts.lookup", "Look up an account by its exact email"),
]
NEW_PERMISSIONS = tuple(key for _, key, _ in PERMISSION_ROWS)
ROLE_GRANTS = {
    "people.manage": ("agency_admin", "agency_staff", "owner_landlord"),
    "workspace.manage": ("agency_admin",),
    "platform.workspaces.view": ("platform_operator",),
    "platform.workspaces.manage": ("platform_operator",),
    "platform.operators.manage": ("platform_operator",),
    "platform.activity.view": ("platform_operator",),
    "platform.accounts.lookup": ("platform_operator",),
}
RUNTIME_FUNCTIONS = (
    "workspace_person_accepted(uuid, uuid)",
    "workspace_person_name(uuid, uuid)",
    "workspace_person_email(uuid, uuid)",
    "create_agency(uuid, text, text, jsonb, text)",
    "request_advertising_review(uuid)",
    "agencies_for_reminders()",
    "person_remove_unaccepted_elsewhere(uuid)",
    "operator_overview()",
    "operator_workspaces(text, text, text, text, integer, integer, integer)",
    "operator_workspace(uuid)",
    "operator_workspace_action(uuid, text, text, text)",
    "operator_create_agency(text, text, text)",
    "operator_add_admin(uuid, uuid, text, text, text)",
    "operator_account(uuid)",
    "operator_resend_invite(uuid)",
    "operator_grant(uuid, text)",
    "operator_revoke(uuid, text)",
    "operator_activity(text, uuid, integer, integer)",
)
INTERNAL_FUNCTIONS = ("operator_check()", "operator_workspace_row(agencies)")

# create_self_managed_workspace as migration 0011 wrote it, with two slots: the upgrade fills
# them with the advertising status (spec D9), the downgrade leaves them empty.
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
        INSERT INTO agencies (name, slug, kind, owner_user_id, public_label{extra_columns})
          VALUES (btrim(p_name), v_slug, 'self_managed', p_owner, btrim(p_label){extra_values})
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
PUBLISHED_FN = """
    CREATE OR REPLACE FUNCTION published_listing_agency(p_slug text) RETURNS uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        SELECT l.agency_id FROM listings l
        WHERE l.slug = p_slug AND l.status = 'published'
          AND NOT EXISTS (
            SELECT 1 FROM listing_moderation m
            WHERE m.listing_id = l.id AND m.restored_at IS NULL
          ){extra}
    $fn$
"""

# person_other_agency_membership as migration 0008 wrote it, with one slot: the upgrade fills
# it so that only access the person accepted counts (spec D60), the downgrade leaves it empty.
OTHER_AGENCY_FN = """
    CREATE OR REPLACE FUNCTION person_other_agency_membership(p_user uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        SELECT {agency} IS NOT NULL AND EXISTS (
          SELECT 1 FROM memberships
          WHERE user_id = p_user AND agency_id <> {agency} AND status IN ('active', 'pending')
            {extra}
        )
    $fn$
"""


UPGRADE = [
    # --- agencies -------------------------------------------------------------------------------
    f"""
    ALTER TABLE agencies
      ADD COLUMN status text NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'suspended')),
      ADD COLUMN advertising_status text NOT NULL DEFAULT 'approved'
        CHECK (advertising_status IN ('waiting', 'approved', 'refused')),
      ADD COLUMN advertising_note text NOT NULL DEFAULT ''
        CHECK (char_length(advertising_note) <= 500),
      ADD COLUMN suspension_note text NOT NULL DEFAULT ''
        CHECK (char_length(suspension_note) <= 500),
      ADD COLUMN contact_email text NOT NULL DEFAULT ''
        CHECK (char_length(contact_email) <= 320),
      ADD COLUMN contact_phone text NOT NULL DEFAULT ''
        CHECK (char_length(contact_phone) <= 30),
      ADD COLUMN office_address text NOT NULL DEFAULT ''
        CHECK (char_length(office_address) <= 200),
      ADD COLUMN office_postcode text NOT NULL DEFAULT ''
        CHECK (char_length(office_postcode) <= 10),
      ADD COLUMN redress_scheme text CHECK (redress_scheme IN {REDRESS!r}),
      ADD COLUMN redress_number text NOT NULL DEFAULT ''
        CHECK (char_length(redress_number) <= 40),
      ADD COLUMN cmp_state text NOT NULL DEFAULT 'not_recorded'
        CHECK (cmp_state IN ('not_recorded', 'member', 'no_client_money')),
      ADD COLUMN cmp_scheme text CHECK (cmp_scheme IN {CMP_SCHEMES!r}),
      ADD COLUMN cmp_number text NOT NULL DEFAULT ''
        CHECK (char_length(cmp_number) <= 40),
      ADD COLUMN fees_url text NOT NULL DEFAULT '' CHECK (char_length(fees_url) <= 300),
      ADD COLUMN terms_version text,
      ADD COLUMN terms_accepted_at timestamptz,
      ADD COLUMN terms_accepted_by uuid REFERENCES users (id),
      ADD COLUMN created_by uuid REFERENCES users (id),
      ADD COLUMN checklist_dismissed_at timestamptz
    """,  # noqa: S608 - constants only, no user input
    """
    ALTER TABLE agencies ADD CONSTRAINT agencies_cmp_scheme
      CHECK ((cmp_state = 'member') = (cmp_scheme IS NOT NULL))
    """,
    """
    ALTER TABLE agencies ADD CONSTRAINT agencies_stated_agency_only CHECK (
      kind = 'agency'
      OR (redress_scheme IS NULL AND redress_number = '' AND cmp_state = 'not_recorded'
          AND cmp_number = '' AND fees_url = '')
    )
    """,
    """
    ALTER TABLE agencies ADD CONSTRAINT agencies_terms
      CHECK ((terms_accepted_at IS NULL) = (terms_version IS NULL))
    """,
    "CREATE INDEX agencies_created_by_idx ON agencies (created_by) WHERE created_by IS NOT NULL",
    f"GRANT UPDATE ({RUNTIME_COLUMNS}) ON agencies TO app_user",
    f"""
    CREATE POLICY agencies_agency_update ON agencies FOR UPDATE TO app_user
      USING (id = {AGENCY} AND kind = 'agency')
      WITH CHECK (id = {AGENCY} AND kind = 'agency')
    """,
    # Used only inside the SECURITY DEFINER functions below. app_user never gets this policy.
    """
    CREATE POLICY agencies_owner_update ON agencies FOR UPDATE TO app_migrator
      USING (true) WITH CHECK (true)
    """,
    # --- the public copy of who advertises (spec D13) -------------------------------------------
    """
    CREATE TABLE marketplace_advertisers (
      agency_id uuid PRIMARY KEY REFERENCES agencies (id),
      live boolean NOT NULL,
      is_agent boolean NOT NULL,
      redress_scheme text,
      redress_number text NOT NULL DEFAULT '',
      cmp_state text NOT NULL DEFAULT 'not_recorded',
      cmp_scheme text,
      cmp_number text NOT NULL DEFAULT '',
      fees_url text NOT NULL DEFAULT '',
      updated_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "GRANT SELECT ON marketplace_advertisers TO app_user",
    f"""
    CREATE FUNCTION agencies_advertiser_sync() RETURNS trigger
      LANGUAGE plpgsql {DEFINER} AS $fn$
    BEGIN
      INSERT INTO marketplace_advertisers (agency_id, live, is_agent, {STATED})
        VALUES (NEW.id, NEW.status = 'active' AND NEW.advertising_status = 'approved',
                NEW.kind = 'agency', NEW.redress_scheme, NEW.redress_number, NEW.cmp_state,
                NEW.cmp_scheme, NEW.cmp_number, NEW.fees_url)
      ON CONFLICT (agency_id) DO UPDATE SET
        live = EXCLUDED.live, is_agent = EXCLUDED.is_agent,
        redress_scheme = EXCLUDED.redress_scheme, redress_number = EXCLUDED.redress_number,
        cmp_state = EXCLUDED.cmp_state, cmp_scheme = EXCLUDED.cmp_scheme,
        cmp_number = EXCLUDED.cmp_number, fees_url = EXCLUDED.fees_url, updated_at = now();
      RETURN NULL;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    """
    CREATE TRIGGER agencies_advertiser_sync AFTER INSERT OR UPDATE ON agencies
      FOR EACH ROW EXECUTE FUNCTION agencies_advertiser_sync()
    """,
    f"""
    INSERT INTO marketplace_advertisers (agency_id, live, is_agent, {STATED})
      SELECT id, status = 'active' AND advertising_status = 'approved', kind = 'agency', {STATED}
      FROM agencies
    """,  # noqa: S608 - constants only, no user input
    # A changed public name is looked at again; "Private landlord" needs no look (spec D9, D11).
    f"""
    CREATE FUNCTION agencies_label_review() RETURNS trigger LANGUAGE plpgsql {PLAIN} AS $fn$
    BEGIN
      IF NEW.kind = 'self_managed' AND lower(btrim(NEW.public_label)) = 'private landlord' THEN
        NEW.advertising_status := 'approved';
      ELSE
        NEW.advertising_status := 'waiting';
      END IF;
      NEW.advertising_note := '';
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER agencies_label_review BEFORE UPDATE OF public_label ON agencies
      FOR EACH ROW WHEN (OLD.public_label IS DISTINCT FROM NEW.public_label)
      EXECUTE FUNCTION agencies_label_review()
    """,
    # --- memberships: invite timing (spec D18), acceptance and what the inviter typed (D47) ------
    """
    ALTER TABLE memberships
      ADD COLUMN invite_sent_at timestamptz DEFAULT now(),
      ADD COLUMN status_changed_at timestamptz NOT NULL DEFAULT now(),
      -- When the person first held this access: they accepted the invite, or the access came
      -- from their own act (an application, their own workspace). Never cleared.
      ADD COLUMN accepted_at timestamptz,
      -- The name and email the workspace typed. All it may read until the person accepts.
      ADD COLUMN invite_full_name text NOT NULL DEFAULT ''
        CONSTRAINT memberships_invite_full_name_length CHECK (char_length(invite_full_name) <= 200),
      ADD COLUMN invite_email text NOT NULL DEFAULT ''
        CONSTRAINT memberships_invite_email_length CHECK (char_length(invite_email) <= 320)
    """,
    # memberships has FORCE ROW LEVEL SECURITY, which also binds the owner (RDS). Lift it.
    "ALTER TABLE memberships NO FORCE ROW LEVEL SECURITY",
    """
    UPDATE memberships SET
      invite_sent_at = CASE WHEN status = 'pending' THEN now() ELSE created_at END,
      status_changed_at = updated_at,
      -- Every row that is not waiting today was accepted under the old rule (sign-in).
      accepted_at = CASE WHEN status = 'pending' THEN NULL ELSE created_at END
    """,
    # An invite that is waiting today was made when the workspace could already read the
    # account's name and email, so those stand in for what was typed.
    """
    UPDATE memberships m SET
      invite_full_name = left(u.full_name, 200), invite_email = left(u.email::text, 320)
      FROM users u
      WHERE u.id = m.user_id AND m.status = 'pending' AND u.erased_at IS NULL
    """,
    "ALTER TABLE memberships FORCE ROW LEVEL SECURITY",
    # Every path that makes a membership active passes here, so `accepted_at` cannot be missed.
    # Once accepted, the typed name and email are of no more use and are blanked.
    f"""
    CREATE FUNCTION memberships_accepted() RETURNS trigger LANGUAGE plpgsql {PLAIN} AS $fn$
    BEGIN
      IF NEW.status = 'active' AND NEW.accepted_at IS NULL THEN
        NEW.accepted_at := now();
      END IF;
      IF NEW.accepted_at IS NOT NULL THEN
        NEW.invite_full_name := '';
        NEW.invite_email := '';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER memberships_accepted BEFORE INSERT OR UPDATE ON memberships
      FOR EACH ROW EXECUTE FUNCTION memberships_accepted()
    """,
    f"""
    CREATE FUNCTION memberships_status_changed() RETURNS trigger LANGUAGE plpgsql {PLAIN} AS $fn$
    BEGIN
      IF NEW.status IS DISTINCT FROM OLD.status THEN
        NEW.status_changed_at := now();
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER memberships_status_changed BEFORE UPDATE ON memberships
      FOR EACH ROW EXECUTE FUNCTION memberships_status_changed()
    """,
    """
    CREATE POLICY memberships_owner_update ON memberships FOR UPDATE TO app_migrator
      USING (true) WITH CHECK (true)
    """,
    # --- users and operators --------------------------------------------------------------------
    "ALTER TABLE users ADD COLUMN last_login_at timestamptz",
    "ALTER TABLE audit_log NO FORCE ROW LEVEL SECURITY",
    """
    UPDATE users u SET last_login_at = s.at
      FROM (
        SELECT actor_user_id, max(created_at) AS at FROM audit_log
        WHERE action = 'auth.login' AND outcome = 'allowed' AND actor_user_id IS NOT NULL
        GROUP BY actor_user_id
      ) s
      WHERE s.actor_user_id = u.id
    """,
    "ALTER TABLE audit_log FORCE ROW LEVEL SECURITY",
    "ALTER TABLE platform_operators ADD COLUMN granted_by_user_id uuid REFERENCES users (id)",
    f"""
    CREATE TABLE operator_actions (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      action text NOT NULL CHECK (action IN {HISTORY_ACTIONS!r}),
      agency_id uuid REFERENCES agencies (id),
      target_user_id uuid REFERENCES users (id),
      operator_user_id uuid NOT NULL REFERENCES users (id),
      reason text NOT NULL CHECK (char_length(reason) BETWEEN 10 AND 500),
      -- The wall clock, not the transaction's start: two actions in one transaction (an agency
      -- is created, then its admin invited) keep their order in the history.
      created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      CONSTRAINT operator_actions_target
        CHECK (agency_id IS NOT NULL OR target_user_id IS NOT NULL)
    )
    """,  # noqa: S608 - constants only, no user input
    "CREATE INDEX operator_actions_agency_idx ON operator_actions (agency_id, created_at DESC)",
    "ALTER TABLE operator_actions ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE operator_actions FORCE ROW LEVEL SECURITY",
    # No grant and no policy for app_user: the table is reached only inside the functions.
    """
    CREATE POLICY operator_actions_owner ON operator_actions TO app_migrator
      USING (true) WITH CHECK (true)
    """,
    # Owner-role reads for the counts and the activity log. app_user never gets these.
    "CREATE POLICY properties_owner_select ON properties FOR SELECT TO app_migrator USING (true)",
    "CREATE POLICY tenancies_owner_select ON tenancies FOR SELECT TO app_migrator USING (true)",
    """
    CREATE POLICY audit_log_owner_select ON audit_log FOR SELECT TO app_migrator
      USING (agency_id IS NULL)
    """,
    # --- what a workspace may read about a person (spec D47) -------------------------------------
    # Caller's rights, so row-level security keeps each to the caller's own workspace: asked
    # about another workspace they answer "not accepted" and an empty name.
    f"""
    CREATE FUNCTION workspace_person_accepted(p_agency uuid, p_user uuid) RETURNS boolean
      LANGUAGE sql STABLE STRICT {PLAIN} AS $fn$
        SELECT EXISTS (
          SELECT 1 FROM memberships m
          WHERE m.agency_id = p_agency AND m.user_id = p_user AND m.accepted_at IS NOT NULL
        )
    $fn$
    """,  # noqa: S608 - constants only, no user input
    f"""
    CREATE FUNCTION workspace_person_name(p_agency uuid, p_user uuid) RETURNS text
      LANGUAGE sql STABLE STRICT {PLAIN} AS $fn$
        SELECT CASE
          WHEN workspace_person_accepted(p_agency, p_user)
            THEN coalesce((SELECT u.full_name FROM users u WHERE u.id = p_user), '')
          ELSE coalesce((
            SELECT m.invite_full_name FROM memberships m
            WHERE m.agency_id = p_agency AND m.user_id = p_user AND m.invite_full_name <> ''
            ORDER BY m.updated_at DESC, m.id LIMIT 1
          ), '')
        END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    f"""
    CREATE FUNCTION workspace_person_email(p_agency uuid, p_user uuid) RETURNS text
      LANGUAGE sql STABLE STRICT {PLAIN} AS $fn$
        SELECT CASE
          WHEN workspace_person_accepted(p_agency, p_user)
            THEN coalesce((SELECT u.email::text FROM users u WHERE u.id = p_user), '')
          ELSE coalesce((
            SELECT m.invite_email FROM memberships m
            WHERE m.agency_id = p_agency AND m.user_id = p_user AND m.invite_email <> ''
            ORDER BY m.updated_at DESC, m.id LIMIT 1
          ), '')
        END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    # --- erasure and other workspaces (spec D60) -------------------------------------------------
    # A row another workspace made and the person never accepted is not "access to another
    # agency": it must not let a stranger's workspace block a rightful erasure.
    OTHER_AGENCY_FN.format(agency=AGENCY, extra="AND accepted_at IS NOT NULL"),
    # Such rows are removed when the person is erased. Only for a person whose data is already
    # erased (in the same transaction), and never in the caller's own workspace, so it cannot
    # be used to cancel another workspace's invite to anyone else. Returns nothing about them.
    f"""
    CREATE FUNCTION person_remove_unaccepted_elsewhere(p_user uuid) RETURNS void
      LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    BEGIN
      IF {AGENCY} IS NULL THEN
        RAISE EXCEPTION 'an agency scope is needed' USING ERRCODE = 'insufficient_privilege';
      END IF;
      IF NOT EXISTS (SELECT 1 FROM users u WHERE u.id = p_user AND u.erased_at IS NOT NULL) THEN
        RAISE EXCEPTION 'only for a person whose data has been erased'
          USING ERRCODE = 'insufficient_privilege';
      END IF;
      UPDATE memberships SET status = 'removed', updated_at = now()
        WHERE user_id = p_user AND agency_id <> {AGENCY}
          AND status = 'pending' AND accepted_at IS NULL;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    # --- functions for a workspace's own people -------------------------------------------------
    f"""
    CREATE FUNCTION create_agency(
      p_user uuid, p_name text, p_label text, p_details jsonb, p_terms_version text
    ) RETURNS TABLE (agency_id uuid, membership_id uuid)
      LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    DECLARE
      v_slug text;
      v_agency uuid;
      v_membership uuid;
    BEGIN
      IF p_user IS NULL OR p_user IS DISTINCT FROM {USER} THEN
        RAISE EXCEPTION 'an agency can only be created by the scoped user'
          USING ERRCODE = 'insufficient_privilege';
      END IF;
      -- One creation at a time per account, so the limit cannot be passed by a race.
      PERFORM pg_advisory_xact_lock(hashtextextended('agency-create:' || p_user::text, 0));
      IF (SELECT count(*) FROM agencies a WHERE a.created_by = p_user) >= 3 THEN
        RAISE EXCEPTION 'agency_limit' USING ERRCODE = 'P0001';
      END IF;
      LOOP
        v_slug := 'agency-' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 12);
        EXIT WHEN NOT EXISTS (SELECT 1 FROM agencies a WHERE a.slug = v_slug);
      END LOOP;
      INSERT INTO agencies (
        name, slug, kind, public_label, advertising_status,
        contact_email, contact_phone, office_address, office_postcode,
        redress_scheme, redress_number, cmp_state, cmp_scheme, cmp_number, fees_url,
        terms_version, terms_accepted_at, terms_accepted_by, created_by
      ) VALUES (
        btrim(p_name), v_slug, 'agency', btrim(p_label), 'waiting',
        coalesce(p_details->>'contact_email', ''), coalesce(p_details->>'contact_phone', ''),
        coalesce(p_details->>'office_address', ''), coalesce(p_details->>'office_postcode', ''),
        nullif(p_details->>'redress_scheme', ''), coalesce(p_details->>'redress_number', ''),
        coalesce(nullif(p_details->>'cmp_state', ''), 'not_recorded'),
        nullif(p_details->>'cmp_scheme', ''), coalesce(p_details->>'cmp_number', ''),
        coalesce(p_details->>'fees_url', ''),
        p_terms_version, now(), p_user, p_user
      ) RETURNING id INTO v_agency;
      INSERT INTO memberships (agency_id, user_id, role_id, status)
        VALUES (v_agency, p_user, (SELECT id FROM roles WHERE key = 'agency_admin'), 'active')
        RETURNING id INTO v_membership;
      RETURN QUERY SELECT v_agency, v_membership;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    WORKSPACE_FN.format(
        user=USER,
        extra_columns=", advertising_status",
        extra_values=(
            ", CASE WHEN lower(btrim(p_label)) = 'private landlord' "
            "THEN 'approved' ELSE 'waiting' END"
        ),
    ),
    f"""
    CREATE FUNCTION request_advertising_review(p_agency uuid) RETURNS void
      LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    BEGIN
      IF p_agency IS NULL OR p_agency IS DISTINCT FROM {AGENCY} THEN
        RAISE EXCEPTION 'a review can only be asked for the scoped workspace'
          USING ERRCODE = 'insufficient_privilege';
      END IF;
      UPDATE agencies SET advertising_status = 'waiting', advertising_note = ''
        WHERE id = p_agency AND advertising_status = 'refused';
      IF NOT FOUND THEN
        RAISE EXCEPTION 'not_refused' USING ERRCODE = 'P0001';
      END IF;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    PUBLISHED_FN.format(
        extra=(
            "\n          AND EXISTS (SELECT 1 FROM marketplace_advertisers a "
            "WHERE a.agency_id = l.agency_id AND a.live)"
        )
    ),
    """
    CREATE FUNCTION agencies_for_reminders() RETURNS SETOF uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        SELECT id FROM agencies WHERE status = 'active' ORDER BY id
    $fn$
    """,
    # --- functions for operators (spec D30) -----------------------------------------------------
    f"""
    CREATE FUNCTION operator_check() RETURNS uuid LANGUAGE plpgsql STABLE {PLAIN} AS $fn$
    DECLARE
      v_user uuid := {USER};
    BEGIN
      IF v_user IS NULL
         OR NOT EXISTS (SELECT 1 FROM platform_operators po WHERE po.user_id = v_user) THEN
        RAISE EXCEPTION 'operators only' USING ERRCODE = 'insufficient_privilege';
      END IF;
      RETURN v_user;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    f"""
    CREATE FUNCTION operator_workspace_row(a agencies) RETURNS jsonb
      LANGUAGE sql STABLE {PLAIN} AS $fn$
      SELECT jsonb_build_object(
        'id', a.id, 'name', a.name, 'public_label', a.public_label,
        'owner_name', (
          SELECT u.full_name FROM users u WHERE u.id = a.owner_user_id AND u.erased_at IS NULL
        ),
        'kind', a.kind, 'status', a.status, 'advertising_status', a.advertising_status,
        'created_at', a.created_at,
        'admins', (
          SELECT count(*) FROM memberships m JOIN roles r ON r.id = m.role_id
          WHERE m.agency_id = a.id AND m.status = 'active'
            AND r.key IN ('agency_admin', 'owner_landlord')
        ),
        'staff', (
          SELECT count(*) FROM memberships m JOIN roles r ON r.id = m.role_id
          WHERE m.agency_id = a.id AND m.status = 'active' AND r.key = 'agency_staff'
        ),
        'properties', (
          SELECT count(*) FROM properties p WHERE p.agency_id = a.id AND p.archived_at IS NULL
        ),
        'active_tenancies', (
          SELECT count(*) FROM tenancies t WHERE t.agency_id = a.id AND t.status = 'active'
        ),
        'live_listings', (
          SELECT count(*) FROM marketplace_listings ml
          WHERE ml.agency_id = a.id AND ml.hidden_at IS NULL
            AND a.status = 'active' AND a.advertising_status = 'approved'
        ),
        'last_team_sign_in', (
          SELECT max(u.last_login_at) FROM memberships m
          JOIN roles r ON r.id = m.role_id JOIN users u ON u.id = m.user_id
          WHERE m.agency_id = a.id AND m.status = 'active'
            AND r.key IN ('agency_admin', 'agency_staff', 'owner_landlord')
        )
      )
    $fn$
    """,  # noqa: S608 - constants only, no user input
    f"""
    CREATE FUNCTION operator_overview() RETURNS jsonb LANGUAGE plpgsql STABLE {DEFINER} AS $fn$
    BEGIN
      PERFORM operator_check();
      RETURN (
        SELECT jsonb_build_object(
          'agencies_active',
            count(*) FILTER (WHERE a.kind = 'agency' AND a.status = 'active'),
          'agencies_suspended',
            count(*) FILTER (WHERE a.kind = 'agency' AND a.status = 'suspended'),
          'landlords_active',
            count(*) FILTER (WHERE a.kind = 'self_managed' AND a.status = 'active'),
          'landlords_suspended',
            count(*) FILTER (WHERE a.kind = 'self_managed' AND a.status = 'suspended'),
          'waiting_to_advertise', count(*) FILTER (WHERE a.advertising_status = 'waiting'),
          'new_7_days', count(*) FILTER (WHERE a.created_at > now() - interval '7 days'),
          'new_30_days', count(*) FILTER (WHERE a.created_at > now() - interval '30 days')
        ) FROM agencies a
      );
    END
    $fn$
    """,
    f"""
    CREATE FUNCTION operator_workspaces(
      p_q text, p_kind text, p_status text, p_advertising text, p_created_days integer,
      p_limit integer, p_offset integer
    ) RETURNS jsonb LANGUAGE plpgsql STABLE {DEFINER} AS $fn$
    DECLARE
      v_q text := nullif(btrim(coalesce(p_q, '')), '');
      v_like text;
      v_out jsonb;
    BEGIN
      PERFORM operator_check();
      v_like := '%'
        || replace(replace(replace(coalesce(v_q, ''), '!', '!!'), '%', '!%'), '_', '!_') || '%';
      WITH matched AS (
        SELECT a.id, a.created_at FROM agencies a
        WHERE (p_kind IS NULL OR a.kind = p_kind)
          AND (p_status IS NULL OR a.status = p_status)
          AND (p_advertising IS NULL OR a.advertising_status = p_advertising)
          AND (p_created_days IS NULL
               OR a.created_at > now() - make_interval(days => p_created_days))
          AND (
            v_q IS NULL
            OR a.name ILIKE v_like ESCAPE '!'
            OR a.public_label ILIKE v_like ESCAPE '!'
            OR EXISTS (
              SELECT 1 FROM memberships m
              JOIN roles r ON r.id = m.role_id JOIN users u ON u.id = m.user_id
              WHERE m.agency_id = a.id AND m.status <> 'removed'
                AND r.key IN ('agency_admin', 'owner_landlord') AND u.email = v_q::citext
            )
          )
      ), page AS (
        SELECT mt.id, row_number() OVER (
          ORDER BY CASE WHEN p_advertising = 'waiting' THEN mt.created_at END ASC NULLS LAST,
                   mt.created_at DESC, mt.id
        ) AS rn
        FROM matched mt ORDER BY rn LIMIT p_limit OFFSET p_offset
      )
      SELECT jsonb_build_object(
        'total', (SELECT count(*) FROM matched),
        'items', coalesce(
          (SELECT jsonb_agg(operator_workspace_row(a) ORDER BY pg.rn)
             FROM page pg JOIN agencies a ON a.id = pg.id),
          '[]'::jsonb)
      ) INTO v_out;
      RETURN v_out;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    f"""
    CREATE FUNCTION operator_workspace(p_id uuid) RETURNS jsonb
      LANGUAGE plpgsql STABLE {DEFINER} AS $fn$
    DECLARE
      v_out jsonb;
    BEGIN
      PERFORM operator_check();
      SELECT operator_workspace_row(a) || jsonb_build_object(
        'advertising_note', a.advertising_note, 'suspension_note', a.suspension_note,
        'contact_email', a.contact_email, 'contact_phone', a.contact_phone,
        'office_address', a.office_address, 'office_postcode', a.office_postcode,
        'redress_scheme', a.redress_scheme, 'redress_number', a.redress_number,
        'cmp_state', a.cmp_state, 'cmp_scheme', a.cmp_scheme, 'cmp_number', a.cmp_number,
        'fees_url', a.fees_url, 'terms_accepted_at', a.terms_accepted_at,
        -- Compared on the folded name (lower case, letters and digits only), the form
        -- app.workspaces.names.fold gives: "Hartley-Lettings" is "hartley lettings" (D55).
        'same_name_workspaces', (
          SELECT count(*) FROM agencies o
          WHERE o.id <> a.id
            AND lower(regexp_replace(o.public_label, '[^A-Za-z0-9]', '', 'g'))
              = lower(regexp_replace(a.public_label, '[^A-Za-z0-9]', '', 'g'))
            AND lower(regexp_replace(a.public_label, '[^A-Za-z0-9]', '', 'g'))
              NOT IN ('', 'privatelandlord')
        ),
        'people', coalesce((
          SELECT jsonb_agg(jsonb_build_object(
            'user_id', u.id,
            -- An invited person whose account has no name yet (added somewhere without an
            -- invite, D49) is shown by the name typed in this invite.
            'full_name', CASE WHEN u.erased_at IS NULL
                              THEN coalesce(nullif(u.full_name, ''), m.invite_full_name)
                              ELSE '' END,
            'email', CASE WHEN u.erased_at IS NULL THEN u.email::text ELSE '' END,
            'role', r.key, 'status', m.status, 'invite_sent_at', m.invite_sent_at
          ) ORDER BY m.created_at, m.id)
          FROM memberships m JOIN roles r ON r.id = m.role_id JOIN users u ON u.id = m.user_id
          WHERE m.agency_id = a.id AND m.status <> 'removed'
            AND r.key IN ('agency_admin', 'owner_landlord')
        ), '[]'::jsonb),
        'history', coalesce((
          SELECT jsonb_agg(jsonb_build_object(
            'id', oa.id, 'action', oa.action, 'reason', oa.reason,
            'operator_name', ou.full_name, 'created_at', oa.created_at
          ) ORDER BY oa.created_at DESC, oa.id)
          FROM operator_actions oa JOIN users ou ON ou.id = oa.operator_user_id
          WHERE oa.agency_id = a.id
        ), '[]'::jsonb)
      ) INTO v_out FROM agencies a WHERE a.id = p_id;
      RETURN v_out;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    f"""
    CREATE FUNCTION operator_workspace_action(
      p_id uuid, p_action text, p_reason text, p_label text
    ) RETURNS uuid LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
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
        -- "Private landlord" needs no look and is approved by its name alone (D9, D11), so a
        -- refusal would be undone by renaming away and back. Suspension is the tool (D46).
        IF v_row.kind = 'self_managed'
           AND lower(btrim(v_row.public_label)) = 'private landlord' THEN
          RAISE EXCEPTION 'private_landlord' USING ERRCODE = 'P0001';
        END IF;
        IF v_row.advertising_status = 'refused' THEN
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
    """,  # noqa: S608 - constants only, no user input
    f"""
    CREATE FUNCTION operator_create_agency(p_name text, p_label text, p_reason text)
      RETURNS jsonb LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    DECLARE
      v_operator uuid;
      v_slug text;
      v_agency uuid;
      v_id uuid;
    BEGIN
      v_operator := operator_check();
      LOOP
        v_slug := 'agency-' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 12);
        EXIT WHEN NOT EXISTS (SELECT 1 FROM agencies a WHERE a.slug = v_slug);
      END LOOP;
      INSERT INTO agencies (name, slug, kind, public_label, advertising_status)
        VALUES (btrim(p_name), v_slug, 'agency', btrim(p_label), 'waiting')
        RETURNING id INTO v_agency;
      INSERT INTO operator_actions (action, agency_id, operator_user_id, reason)
        VALUES ('workspace.create', v_agency, v_operator, btrim(p_reason)) RETURNING id INTO v_id;
      RETURN jsonb_build_object('agency_id', v_agency, 'action_id', v_id);
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    f"""
    CREATE FUNCTION operator_add_admin(
      p_agency uuid, p_user uuid, p_reason text, p_full_name text, p_email text
    ) RETURNS jsonb LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    DECLARE
      v_operator uuid;
      v_kind text;
      v_status text;
      v_admin smallint := (SELECT r.id FROM roles r WHERE r.key = 'agency_admin');
      v_staff smallint := (SELECT r.id FROM roles r WHERE r.key = 'agency_staff');
      v_was_staff boolean;
      v_membership uuid;
      v_id uuid;
    BEGIN
      v_operator := operator_check();
      -- First, the lock every membership change of the agency takes in the app
      -- (access.service.lock_agency_members), so the admin count cannot move underneath
      -- and the two sides never wait for each other in opposite orders.
      PERFORM pg_advisory_xact_lock(hashtextextended(p_agency::text, 0));
      -- FOR SHARE: the agency cannot be suspended underneath, and an app transaction that
      -- holds a key-share lock on the row (any insert that points at the agency) is not
      -- made to wait.
      SELECT a.kind, a.status INTO v_kind, v_status
        FROM agencies a WHERE a.id = p_agency FOR SHARE;
      IF NOT FOUND
         OR NOT EXISTS (SELECT 1 FROM users u WHERE u.id = p_user AND u.erased_at IS NULL) THEN
        RAISE EXCEPTION 'not_found' USING ERRCODE = 'P0001';
      END IF;
      IF v_kind <> 'agency' THEN
        RAISE EXCEPTION 'not_agency' USING ERRCODE = 'P0001';
      END IF;
      -- Nobody is invited into a suspended workspace: reinstate it first (D54).
      IF v_status <> 'active' THEN
        RAISE EXCEPTION 'workspace_suspended' USING ERRCODE = 'P0001';
      END IF;
      -- An operator is never made an admin of an agency from the console, themselves or a
      -- colleague (D52): the console must not be a way into an agency's records.
      IF EXISTS (SELECT 1 FROM platform_operators po WHERE po.user_id = p_user) THEN
        RAISE EXCEPTION 'operator_target' USING ERRCODE = 'P0001';
      END IF;
      IF EXISTS (
        SELECT 1 FROM memberships m
        WHERE m.agency_id = p_agency AND m.user_id = p_user AND m.role_id = v_admin
          AND m.status = 'active'
      ) THEN
        RAISE EXCEPTION 'already_admin' USING ERRCODE = 'P0001';
      END IF;
      -- The same ten minutes as every resend (D22 and D53): an admin invite that is still
      -- waiting is not sent again at once.
      IF EXISTS (
        SELECT 1 FROM memberships m
        WHERE m.agency_id = p_agency AND m.user_id = p_user AND m.role_id = v_admin
          AND m.status = 'pending' AND m.invite_sent_at > now() - interval '10 minutes'
      ) THEN
        RAISE EXCEPTION 'too_soon' USING ERRCODE = 'P0001';
      END IF;
      v_was_staff := EXISTS (
        SELECT 1 FROM memberships m
        WHERE m.agency_id = p_agency AND m.user_id = p_user AND m.role_id = v_staff
          AND m.status = 'active'
      );
      -- A person holds one team role: any staff row (active or invited) ends here.
      UPDATE memberships SET status = 'removed', updated_at = now()
        WHERE agency_id = p_agency AND user_id = p_user AND role_id = v_staff
          AND status <> 'removed';
      -- The typed name and email are what the agency reads until the person accepts (D47);
      -- the trigger memberships_accepted blanks them on a row that was ever accepted.
      INSERT INTO memberships (agency_id, user_id, role_id, status, invited_by, invite_sent_at,
                               invite_full_name, invite_email)
        VALUES (p_agency, p_user, v_admin,
                CASE WHEN v_was_staff THEN 'active' ELSE 'pending' END, v_operator, now(),
                left(btrim(coalesce(p_full_name, '')), 200),
                left(lower(btrim(coalesce(p_email, ''))), 320))
        ON CONFLICT (agency_id, user_id, role_id) DO UPDATE SET
          status = EXCLUDED.status, removed_by_retention = false,
          invited_by = EXCLUDED.invited_by, invite_sent_at = now(), updated_at = now(),
          invite_full_name = EXCLUDED.invite_full_name, invite_email = EXCLUDED.invite_email
        RETURNING id INTO v_membership;
      INSERT INTO operator_actions (action, agency_id, target_user_id, operator_user_id, reason)
        VALUES ('workspace.admin_invite', p_agency, p_user, v_operator, btrim(p_reason))
        RETURNING id INTO v_id;
      RETURN jsonb_build_object(
        'membership_id', v_membership, 'active', v_was_staff, 'action_id', v_id);
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    f"""
    CREATE FUNCTION operator_account(p_user uuid) RETURNS jsonb
      LANGUAGE plpgsql STABLE {DEFINER} AS $fn$
    BEGIN
      PERFORM operator_check();
      RETURN coalesce((
        SELECT jsonb_agg(jsonb_build_object(
          'membership_id', m.id, 'workspace_id', a.id,
          'workspace_name', CASE
            WHEN a.kind = 'self_managed' AND r.key NOT IN ('owner_landlord', 'landlord')
              THEN a.public_label ELSE a.name END,
          'workspace_kind', a.kind, 'workspace_status', a.status, 'role', r.key,
          'status', m.status, 'invite_sent_at', m.invite_sent_at,
          'status_changed_at', m.status_changed_at
        ) ORDER BY m.created_at, m.id)
        FROM memberships m JOIN agencies a ON a.id = m.agency_id JOIN roles r ON r.id = m.role_id
        WHERE m.user_id = p_user
      ), '[]'::jsonb);
    END
    $fn$
    """,
    f"""
    CREATE FUNCTION operator_resend_invite(p_membership uuid) RETURNS uuid
      LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    DECLARE
      v_row memberships%ROWTYPE;
    BEGIN
      PERFORM operator_check();
      SELECT m.* INTO v_row FROM memberships m WHERE m.id = p_membership FOR UPDATE;
      IF NOT FOUND OR v_row.status <> 'pending' OR v_row.invite_sent_at IS NULL THEN
        RAISE EXCEPTION 'not_pending' USING ERRCODE = 'P0001';
      END IF;
      -- Nobody is invited into a suspended workspace: reinstate it first (D54).
      IF EXISTS (
        SELECT 1 FROM agencies a WHERE a.id = v_row.agency_id AND a.status <> 'active'
      ) THEN
        RAISE EXCEPTION 'workspace_suspended' USING ERRCODE = 'P0001';
      END IF;
      IF v_row.invite_sent_at > now() - interval '10 minutes' THEN
        RAISE EXCEPTION 'too_soon' USING ERRCODE = 'P0001';
      END IF;
      UPDATE memberships SET invite_sent_at = now(), updated_at = now() WHERE id = p_membership;
      RETURN v_row.user_id;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    f"""
    CREATE FUNCTION operator_grant(p_user uuid, p_reason text) RETURNS uuid
      LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    DECLARE
      v_operator uuid;
      v_id uuid;
    BEGIN
      v_operator := operator_check();
      PERFORM pg_advisory_xact_lock(hashtextextended('platform-operators', 0));
      IF NOT EXISTS (
        SELECT 1 FROM users u
        WHERE u.id = p_user AND u.erased_at IS NULL AND u.last_login_at IS NOT NULL
      ) THEN
        RAISE EXCEPTION 'no_account' USING ERRCODE = 'P0001';
      END IF;
      IF EXISTS (SELECT 1 FROM platform_operators po WHERE po.user_id = p_user) THEN
        RAISE EXCEPTION 'already_operator' USING ERRCODE = 'P0001';
      END IF;
      INSERT INTO platform_operators (user_id, created_by, granted_by_user_id)
        VALUES (p_user, 'operator console', v_operator);
      INSERT INTO operator_actions (action, target_user_id, operator_user_id, reason)
        VALUES ('operator.grant', p_user, v_operator, btrim(p_reason)) RETURNING id INTO v_id;
      RETURN v_id;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    f"""
    CREATE FUNCTION operator_revoke(p_user uuid, p_reason text) RETURNS uuid
      LANGUAGE plpgsql VOLATILE {DEFINER} AS $fn$
    DECLARE
      v_operator uuid;
      v_id uuid;
    BEGIN
      v_operator := operator_check();
      PERFORM pg_advisory_xact_lock(hashtextextended('platform-operators', 0));
      IF p_user = v_operator THEN
        RAISE EXCEPTION 'self' USING ERRCODE = 'P0001';
      END IF;
      IF NOT EXISTS (SELECT 1 FROM platform_operators po WHERE po.user_id = p_user) THEN
        RAISE EXCEPTION 'not_operator' USING ERRCODE = 'P0001';
      END IF;
      IF (SELECT count(*) FROM platform_operators) <= 1 THEN
        RAISE EXCEPTION 'last_operator' USING ERRCODE = 'P0001';
      END IF;
      DELETE FROM platform_operators po WHERE po.user_id = p_user;
      INSERT INTO operator_actions (action, target_user_id, operator_user_id, reason)
        VALUES ('operator.revoke', p_user, v_operator, btrim(p_reason)) RETURNING id INTO v_id;
      RETURN v_id;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    f"""
    CREATE FUNCTION operator_activity(
      p_action text, p_operator uuid, p_limit integer, p_offset integer
    ) RETURNS jsonb LANGUAGE plpgsql STABLE {DEFINER} AS $fn$
    DECLARE
      v_out jsonb;
    BEGIN
      PERFORM operator_check();
      -- The page is cut first, so the look-ups below run for its rows only, and the ids the
      -- audit log keeps as text are compared as uuid (through the primary keys). The guard
      -- makes a target that is not a uuid give no label instead of an error.
      WITH page AS (
        SELECT al.id, al.created_at, al.action, al.actor_user_id, al.target_type, al.target_id,
               al.metadata,
               CASE WHEN al.target_id ~ {UUID_TEXT} THEN al.target_id::uuid END AS target_uuid,
               CASE WHEN al.metadata->>'action_id' ~ {UUID_TEXT}
                    THEN (al.metadata->>'action_id')::uuid END AS action_uuid
        FROM audit_log al
        WHERE al.agency_id IS NULL AND al.outcome = 'allowed'
          AND al.action IN {ACTIVITY_ACTIONS!r}
          AND (p_action IS NULL OR al.action = p_action)
          AND (p_operator IS NULL OR al.actor_user_id = p_operator)
        ORDER BY al.created_at DESC, al.id DESC
        LIMIT p_limit OFFSET p_offset
      )
      SELECT jsonb_build_object(
        'total', (
          SELECT count(*) FROM audit_log al
          WHERE al.agency_id IS NULL AND al.outcome = 'allowed'
            AND al.action IN {ACTIVITY_ACTIONS!r}
            AND (p_action IS NULL OR al.action = p_action)
            AND (p_operator IS NULL OR al.actor_user_id = p_operator)
        ),
        'items', coalesce((
          SELECT jsonb_agg(jsonb_build_object(
            'id', pg.id, 'at', pg.created_at, 'action', pg.action,
            'operator_name', (SELECT u.full_name FROM users u WHERE u.id = pg.actor_user_id),
            'target_type', pg.target_type, 'target_id', pg.target_id,
            'target_label', CASE
              WHEN pg.target_type = 'agency' THEN (
                SELECT CASE WHEN a.kind = 'self_managed' THEN coalesce(
                         (SELECT u.full_name FROM users u
                           WHERE u.id = a.owner_user_id AND u.erased_at IS NULL),
                         a.public_label)
                       ELSE a.name END
                FROM agencies a WHERE a.id = pg.target_uuid)
              WHEN pg.target_type = 'listing' THEN (
                SELECT l.slug FROM listings l WHERE l.id = pg.target_uuid)
              WHEN pg.target_type = 'user' AND pg.action IN ('operator.grant', 'operator.revoke')
                THEN (SELECT u.full_name FROM users u WHERE u.id = pg.target_uuid)
            END,
            'reason', coalesce(
              (SELECT oa.reason FROM operator_actions oa WHERE oa.id = pg.action_uuid),
              pg.metadata->>'reason')
          ) ORDER BY pg.created_at DESC, pg.id DESC)
          FROM page pg
        ), '[]'::jsonb)
      ) INTO v_out;
      RETURN v_out;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    *(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC" for fn in RUNTIME_FUNCTIONS + INTERNAL_FUNCTIONS),
    *(f"GRANT EXECUTE ON FUNCTION {fn} TO app_user" for fn in RUNTIME_FUNCTIONS),
    # --- permissions ----------------------------------------------------------------------------
    *(
        f"INSERT INTO permissions (id, key, description) VALUES ({pid}, '{key}', '{desc}')"  # noqa: S608 - constants only
        for pid, key, desc in PERMISSION_ROWS
    ),
    *(
        f"""
        INSERT INTO role_permissions (role_id, permission_id)
          SELECT r.id, p.id FROM roles r, permissions p
          WHERE p.key = '{permission}' AND r.key IN ('{"', '".join(roles)}')
        """  # noqa: S608 - constants only, no user input
        for permission, roles in ROLE_GRANTS.items()
    ),
]

DOWNGRADE = [
    """
    DELETE FROM role_permissions
      WHERE role_id = (SELECT id FROM roles WHERE key = 'agency_admin')
        AND permission_id = (SELECT id FROM permissions WHERE key = 'workspace.manage')
    """,
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {NEW_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {NEW_PERMISSIONS!r}",  # noqa: S608 - constants
    *(f"DROP FUNCTION {fn}" for fn in reversed(RUNTIME_FUNCTIONS)),
    *(f"DROP FUNCTION {fn}" for fn in reversed(INTERNAL_FUNCTIONS)),
    PUBLISHED_FN.format(extra=""),
    WORKSPACE_FN.format(user=USER, extra_columns="", extra_values=""),
    OTHER_AGENCY_FN.format(agency=AGENCY, extra=""),
    "DROP POLICY audit_log_owner_select ON audit_log",
    "DROP POLICY tenancies_owner_select ON tenancies",
    "DROP POLICY properties_owner_select ON properties",
    "DROP TABLE operator_actions",
    "ALTER TABLE platform_operators DROP COLUMN granted_by_user_id",
    "ALTER TABLE users DROP COLUMN last_login_at",
    "DROP POLICY memberships_owner_update ON memberships",
    "DROP TRIGGER memberships_accepted ON memberships",
    "DROP FUNCTION memberships_accepted()",
    "DROP TRIGGER memberships_status_changed ON memberships",
    "DROP FUNCTION memberships_status_changed()",
    """
    ALTER TABLE memberships
      DROP COLUMN invite_email, DROP COLUMN invite_full_name, DROP COLUMN accepted_at,
      DROP COLUMN status_changed_at, DROP COLUMN invite_sent_at
    """,
    "DROP TRIGGER agencies_label_review ON agencies",
    "DROP FUNCTION agencies_label_review()",
    "DROP TRIGGER agencies_advertiser_sync ON agencies",
    "DROP FUNCTION agencies_advertiser_sync()",
    "DROP TABLE marketplace_advertisers",
    "DROP POLICY agencies_owner_update ON agencies",
    "DROP POLICY agencies_agency_update ON agencies",
    f"REVOKE UPDATE ({RUNTIME_COLUMNS}) ON agencies FROM app_user",
    "DROP INDEX agencies_created_by_idx",
    """
    ALTER TABLE agencies
      DROP CONSTRAINT agencies_terms,
      DROP CONSTRAINT agencies_stated_agency_only,
      DROP CONSTRAINT agencies_cmp_scheme,
      DROP COLUMN checklist_dismissed_at, DROP COLUMN created_by,
      DROP COLUMN terms_accepted_by, DROP COLUMN terms_accepted_at, DROP COLUMN terms_version,
      DROP COLUMN fees_url, DROP COLUMN cmp_number, DROP COLUMN cmp_scheme,
      DROP COLUMN cmp_state, DROP COLUMN redress_number, DROP COLUMN redress_scheme,
      DROP COLUMN office_postcode, DROP COLUMN office_address, DROP COLUMN contact_phone,
      DROP COLUMN contact_email, DROP COLUMN suspension_note, DROP COLUMN advertising_note,
      DROP COLUMN advertising_status, DROP COLUMN status
    """,
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
