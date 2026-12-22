"""renewals and move-out (sub-project 9): a renewal is a new tenancy linked to the one it
renews; an ended tenancy can be archived (read-only, a flag beside the status); notices,
move-out records with a forwarding address, deductions from a deposit, renewal reminder
settings and the record of reminders sent; the `renewed` end reason; permissions 47 to 49;
the notification category and target `tenancy`

The downgrade is for development only: it deletes every notice, move-out record, deposit
deduction, renewal setting and reminder, every tenancy notification, clears archive flags and
renewal links, and turns `renewed` end reasons into `other`.

Revision ID: 0023
Revises: 0022
"""

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
# Agency-owned tables (Foundation rules): row-level security enabled and forced.
AGENCY_TABLES = (
    "renewal_settings",
    "renewal_reminders",
    "tenancy_notices",
    "move_outs",
    "deposit_deductions",
)
# Inserts refused for an archived tenancy (spec 4.4). Updates are checked by the services,
# because the retention purges update archived rows years later.
GUARDED_TABLES = (
    "rent_entries",
    "tenancy_deposits",
    "tenancy_notices",
    "move_outs",
    "deposit_deductions",
)
MOVE_OUT_PERMISSIONS = ("move_out.view", "move_out.manage", "move_out.give_address")
# Spec D17. owner_landlord is listed explicitly (migration 0011 copied the admin's grants once).
ROLE_GRANTS = {
    "move_out.view": ("agency_admin", "agency_staff", "owner_landlord", "landlord", "tenant"),
    "move_out.manage": ("agency_admin", "agency_staff", "owner_landlord"),
    "move_out.give_address": ("tenant",),
}
PERMISSION_ROWS = (
    (47, "move_out.view", "See renewals, notices, move-out records and deposit returns"),
    (48, "move_out.manage", "Record notices, move-out details and deposit deductions, archive"),
    (49, "move_out.give_address", "Give a forwarding address for own tenancy"),
)
OLD_REASONS = (
    "'notice_given', 'fixed_term_ended', 'surrender', 'eviction', 'created_in_error', 'other'"
)
NEW_REASONS = OLD_REASONS + ", 'renewed'"
OLD_CATEGORIES = "'agreements', 'messages', 'issues', 'complaints', 'inspections', 'rent'"
NEW_CATEGORIES = OLD_CATEGORIES + ", 'tenancy'"
OLD_TARGETS = (
    "'agreement', 'conversation', 'issue', 'complaint', 'inspection', 'inspection_summary', "
    "'rent'"
)
NEW_TARGETS = OLD_TARGETS + ", 'tenancy'"
NOT_BLANK = "~ '[^[:space:]]'"


def _check(table: str, column: str, values: str) -> list[str]:
    return [
        f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_check",
        f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_check CHECK ({column} IN ({values}))",
    ]


def _end_reason(values: str) -> list[str]:
    return [
        "ALTER TABLE tenancies DROP CONSTRAINT tenancies_end_reason_check",
        "ALTER TABLE tenancies ADD CONSTRAINT tenancies_end_reason_check "
        f"CHECK (end_reason IS NULL OR end_reason IN ({values}))",
    ]


UPGRADE = [
    # --- Tenancies: renewal link (D1), archive flag (D16), the renewed end reason (D3) ---------
    "ALTER TABLE tenancies ADD COLUMN renews_tenancy_id uuid",
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_renews_fkey
      FOREIGN KEY (agency_id, renews_tenancy_id) REFERENCES tenancies (agency_id, id)
    """,
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_renews_other
      CHECK (renews_tenancy_id IS NULL OR renews_tenancy_id <> id)
    """,
    """
    CREATE UNIQUE INDEX tenancies_one_renewal ON tenancies (renews_tenancy_id)
      WHERE renews_tenancy_id IS NOT NULL AND status <> 'cancelled'
    """,
    "ALTER TABLE tenancies ADD COLUMN archived_at timestamptz",
    "ALTER TABLE tenancies ADD COLUMN archived_by uuid REFERENCES users (id)",
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_archived
      CHECK (archived_at IS NULL OR status = 'ended')
    """,
    *_end_reason(NEW_REASONS),
    """
    CREATE FUNCTION tenancies_archive_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.archived_at IS NOT NULL AND (
           NEW.archived_at IS DISTINCT FROM OLD.archived_at
           OR NEW.archived_by IS DISTINCT FROM OLD.archived_by
           OR NEW.status IS DISTINCT FROM OLD.status
           OR NEW.ended_on IS DISTINCT FROM OLD.ended_on
           OR NEW.end_reason IS DISTINCT FROM OLD.end_reason) THEN
        RAISE EXCEPTION 'an archived tenancy stays archived' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.renews_tenancy_id IS NOT NULL
         AND NEW.renews_tenancy_id IS DISTINCT FROM OLD.renews_tenancy_id THEN
        RAISE EXCEPTION 'a renewal link is set once' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER tenancies_archive_guard BEFORE UPDATE ON tenancies
      FOR EACH ROW EXECUTE FUNCTION tenancies_archive_guard()
    """,
    # --- Deposits carried over to a renewal (D4) ------------------------------------------------
    "ALTER TABLE tenancy_deposits ADD COLUMN carried_from_tenancy_id uuid",
    """
    ALTER TABLE tenancy_deposits ADD CONSTRAINT tenancy_deposits_carried_fkey
      FOREIGN KEY (agency_id, carried_from_tenancy_id) REFERENCES tenancies (agency_id, id)
    """,
    # --- Renewal settings and reminders (D5, D6) -------------------------------------------------
    """
    CREATE TABLE renewal_settings (
      agency_id uuid PRIMARY KEY REFERENCES agencies (id),
      enabled boolean NOT NULL DEFAULT true,
      lead_days smallint NOT NULL DEFAULT 60 CHECK (lead_days BETWEEN 14 AND 180),
      updated_by uuid NOT NULL REFERENCES users (id),
      updated_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE renewal_reminders (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      tenancy_id uuid NOT NULL,
      end_date date NOT NULL,
      recipients smallint NOT NULL CHECK (recipients >= 0),
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      UNIQUE (tenancy_id, end_date),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id)
    )
    """,
    # --- Notices (D9): never edited; withdrawn once; blanked by retention -----------------------
    f"""
    CREATE TABLE tenancy_notices (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      tenancy_id uuid NOT NULL,
      given_by text NOT NULL CHECK (given_by IN ('tenant', 'landlord', 'agency')),
      given_on date NOT NULL,
      last_day date NOT NULL,
      note text NOT NULL DEFAULT '' CHECK (char_length(note) <= 500),
      recorded_by uuid NOT NULL REFERENCES users (id),
      recorded_at timestamptz NOT NULL DEFAULT now(),
      withdrawn_at timestamptz,
      withdrawn_by uuid REFERENCES users (id),
      withdrawal_reason text NOT NULL DEFAULT '' CHECK (char_length(withdrawal_reason) <= 500),
      purged_at timestamptz,
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      CONSTRAINT tenancy_notices_last_day CHECK (last_day >= given_on),
      CONSTRAINT tenancy_notices_note CHECK (note = '' OR note {NOT_BLANK}),
      CONSTRAINT tenancy_notices_withdrawal CHECK (
        (withdrawn_at IS NULL AND withdrawn_by IS NULL AND withdrawal_reason = '')
        OR (withdrawn_at IS NOT NULL AND withdrawn_by IS NOT NULL
            AND (withdrawal_reason {NOT_BLANK}
                 OR (withdrawal_reason = '' AND purged_at IS NOT NULL)))
      ),
      CONSTRAINT tenancy_notices_text_purge CHECK (
        purged_at IS NULL OR (note = '' AND withdrawal_reason = '')
      )
    )
    """,
    """
    CREATE UNIQUE INDEX tenancy_notices_one_live ON tenancy_notices (tenancy_id)
      WHERE withdrawn_at IS NULL
    """,
    """
    CREATE FUNCTION tenancy_notices_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged notice never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.id IS DISTINCT FROM OLD.id
         OR NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.tenancy_id IS DISTINCT FROM OLD.tenancy_id
         OR NEW.given_by IS DISTINCT FROM OLD.given_by
         OR NEW.given_on IS DISTINCT FROM OLD.given_on
         OR NEW.last_day IS DISTINCT FROM OLD.last_day
         OR NEW.recorded_by IS DISTINCT FROM OLD.recorded_by
         OR NEW.recorded_at IS DISTINCT FROM OLD.recorded_at THEN
        RAISE EXCEPTION 'a notice is never edited' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.withdrawn_at IS NOT NULL
         AND (NEW.withdrawn_at IS DISTINCT FROM OLD.withdrawn_at
              OR NEW.withdrawn_by IS DISTINCT FROM OLD.withdrawn_by) THEN
        RAISE EXCEPTION 'a notice is withdrawn once' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.note IS DISTINCT FROM OLD.note
         AND NOT (NEW.purged_at IS NOT NULL AND NEW.note = '') THEN
        RAISE EXCEPTION 'a notice is never edited' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.withdrawal_reason IS DISTINCT FROM OLD.withdrawal_reason
         AND NOT (OLD.withdrawn_at IS NULL AND NEW.withdrawn_at IS NOT NULL)
         AND NOT (NEW.purged_at IS NOT NULL AND NEW.withdrawal_reason = '') THEN
        RAISE EXCEPTION 'a withdrawal reason is written once' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER tenancy_notices_guard BEFORE UPDATE ON tenancy_notices
      FOR EACH ROW EXECUTE FUNCTION tenancy_notices_guard()
    """,
    # --- Move-out records (D10, D13, D14): one per tenancy, last save wins ---------------------
    f"""
    CREATE TABLE move_outs (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      tenancy_id uuid NOT NULL UNIQUE,
      move_out_on date,
      keys_returned_on date,
      keys_note text NOT NULL DEFAULT '' CHECK (char_length(keys_note) <= 200),
      meters_read_on date,
      meter_readings text NOT NULL DEFAULT '' CHECK (char_length(meter_readings) <= 500),
      forwarding_address text NOT NULL DEFAULT ''
        CHECK (char_length(forwarding_address) <= 500),
      forwarding_given_on date,
      forwarding_given_by uuid REFERENCES users (id),
      deposit_response text NOT NULL DEFAULT 'not_recorded'
        CHECK (deposit_response IN ('not_recorded', 'agreed', 'disputed')),
      deposit_returned_on date,
      note text NOT NULL DEFAULT '' CHECK (char_length(note) <= 500),
      created_by uuid NOT NULL REFERENCES users (id),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_by uuid NOT NULL REFERENCES users (id),
      updated_at timestamptz NOT NULL DEFAULT now(),
      forwarding_blanked_at timestamptz,
      purged_at timestamptz,
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      CONSTRAINT move_outs_forwarding CHECK (
        (forwarding_address = '') = (forwarding_given_on IS NULL)
        AND (forwarding_given_on IS NULL) = (forwarding_given_by IS NULL)
      ),
      CONSTRAINT move_outs_text CHECK (
        (keys_note = '' OR keys_note {NOT_BLANK})
        AND (meter_readings = '' OR meter_readings {NOT_BLANK})
        AND (forwarding_address = '' OR forwarding_address {NOT_BLANK})
        AND (note = '' OR note {NOT_BLANK})
      ),
      CONSTRAINT move_outs_text_purge CHECK (
        purged_at IS NULL
        OR (keys_note = '' AND meter_readings = '' AND note = '' AND forwarding_address = '')
      )
    )
    """,
    """
    CREATE FUNCTION move_outs_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged move-out record never changes'
          USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.id IS DISTINCT FROM OLD.id
         OR NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.tenancy_id IS DISTINCT FROM OLD.tenancy_id
         OR NEW.created_by IS DISTINCT FROM OLD.created_by
         OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'a move-out record keeps its tenancy and creator'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER move_outs_guard BEFORE UPDATE ON move_outs
      FOR EACH ROW EXECUTE FUNCTION move_outs_guard()
    """,
    # --- Deductions from a deposit (D14, D15): the 6c deduction rules -------------------------
    f"""
    CREATE TABLE deposit_deductions (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      tenancy_id uuid NOT NULL,
      deposit_id uuid NOT NULL,
      category text NOT NULL
        CHECK (category IN ('cleaning', 'damage', 'rent', 'missing_items', 'other')),
      description text NOT NULL DEFAULT '' CHECK (char_length(description) <= 200),
      amount_pence bigint NOT NULL CHECK (amount_pence > 0 AND amount_pence <= 100000000),
      request_key uuid NOT NULL,
      created_by uuid NOT NULL REFERENCES users (id),
      created_at timestamptz NOT NULL DEFAULT now(),
      reversed_at timestamptz,
      reversed_by uuid REFERENCES users (id),
      reversal_reason text NOT NULL DEFAULT '' CHECK (char_length(reversal_reason) <= 500),
      purged_at timestamptz,
      UNIQUE (agency_id, id),
      UNIQUE (deposit_id, request_key),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      FOREIGN KEY (agency_id, deposit_id) REFERENCES tenancy_deposits (agency_id, id),
      CONSTRAINT deposit_deductions_description CHECK (
        description {NOT_BLANK} OR (description = '' AND purged_at IS NOT NULL)
      ),
      CONSTRAINT deposit_deductions_reversal CHECK (
        (reversed_at IS NULL AND reversed_by IS NULL AND reversal_reason = '')
        OR (reversed_at IS NOT NULL AND reversed_by IS NOT NULL
            AND (reversal_reason {NOT_BLANK}
                 OR (reversal_reason = '' AND purged_at IS NOT NULL)))
      ),
      CONSTRAINT deposit_deductions_text_purge CHECK (
        purged_at IS NULL OR (description = '' AND reversal_reason = '')
      )
    )
    """,
    "CREATE INDEX deposit_deductions_deposit_idx ON deposit_deductions (deposit_id, created_at)",
    """
    CREATE FUNCTION deposit_deductions_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged deduction never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.id IS DISTINCT FROM OLD.id
         OR NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.tenancy_id IS DISTINCT FROM OLD.tenancy_id
         OR NEW.deposit_id IS DISTINCT FROM OLD.deposit_id
         OR NEW.category IS DISTINCT FROM OLD.category
         OR NEW.amount_pence IS DISTINCT FROM OLD.amount_pence
         OR NEW.request_key IS DISTINCT FROM OLD.request_key
         OR NEW.created_by IS DISTINCT FROM OLD.created_by
         OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'a deduction is never edited' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.reversed_at IS NULL AND NEW.reversed_at IS NOT NULL AND NEW.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a deduction is not reversed and purged at once'
          USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.reversed_at IS NOT NULL
         AND (NEW.reversed_at IS DISTINCT FROM OLD.reversed_at
              OR NEW.reversed_by IS DISTINCT FROM OLD.reversed_by) THEN
        RAISE EXCEPTION 'a deduction is reversed once' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.reversal_reason IS DISTINCT FROM OLD.reversal_reason
         AND NOT (OLD.reversed_at IS NULL AND NEW.reversed_at IS NOT NULL)
         AND NOT (NEW.purged_at IS NOT NULL AND NEW.reversal_reason = '') THEN
        RAISE EXCEPTION 'a reversal reason is written once' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.description IS DISTINCT FROM OLD.description
         AND NOT (NEW.purged_at IS NOT NULL AND NEW.description = '') THEN
        RAISE EXCEPTION 'a deduction is never edited' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER deposit_deductions_guard BEFORE UPDATE ON deposit_deductions
      FOR EACH ROW EXECUTE FUNCTION deposit_deductions_guard()
    """,
    # --- No new rows for an archived tenancy (spec 4.4) -----------------------------------------
    """
    CREATE FUNCTION refuse_archived_tenancy() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF EXISTS (
           SELECT 1 FROM tenancies t
           WHERE t.id = NEW.tenancy_id AND t.archived_at IS NOT NULL) THEN
        RAISE EXCEPTION 'this tenancy is archived' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    *(
        f"""
        CREATE TRIGGER {t}_archived_guard BEFORE INSERT ON {t}
          FOR EACH ROW EXECUTE FUNCTION refuse_archived_tenancy()
        """
        for t in GUARDED_TABLES
    ),
    # --- Notifications (D18) --------------------------------------------------------------------
    *_check("notifications", "category", NEW_CATEGORIES),
    *_check("notifications", "target_type", NEW_TARGETS),
    *_check("notification_preferences", "category", NEW_CATEGORIES),
    # --- Security -------------------------------------------------------------------------------
    *(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY" for t in AGENCY_TABLES),
    *(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY" for t in AGENCY_TABLES),
    *(
        f"""
        CREATE POLICY agency_isolation ON {t}
          USING (agency_id = {AGENCY}) WITH CHECK (agency_id = {AGENCY})
        """
        for t in AGENCY_TABLES
    ),
    *(f"GRANT SELECT, INSERT ON {t} TO app_user" for t in AGENCY_TABLES),
    "GRANT UPDATE (enabled, lead_days, updated_by, updated_at) ON renewal_settings TO app_user",
    """
    GRANT UPDATE (withdrawn_at, withdrawn_by, withdrawal_reason, note, purged_at)
      ON tenancy_notices TO app_user
    """,
    """
    GRANT UPDATE (move_out_on, keys_returned_on, keys_note, meters_read_on, meter_readings,
                  forwarding_address, forwarding_given_on, forwarding_given_by,
                  deposit_response, deposit_returned_on, note, updated_by, updated_at,
                  forwarding_blanked_at, purged_at)
      ON move_outs TO app_user
    """,
    """
    GRANT UPDATE (reversed_at, reversed_by, reversal_reason, description, purged_at)
      ON deposit_deductions TO app_user
    """,
    # --- Permissions (D17) ----------------------------------------------------------------------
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

# Rows using the new values cannot satisfy the 0022 checks, so they are changed or deleted first
# (row-level security is lifted for that step: the owner is not a superuser).
DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {MOVE_OUT_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {MOVE_OUT_PERMISSIONS!r}",  # noqa: S608 - constants
    *(f"REVOKE ALL ON {t} FROM app_user" for t in AGENCY_TABLES),
    *(f"DROP TRIGGER {t}_archived_guard ON {t}" for t in GUARDED_TABLES),
    "DROP FUNCTION refuse_archived_tenancy()",
    "DROP TABLE deposit_deductions",
    "DROP TABLE move_outs",
    "DROP TABLE tenancy_notices",
    "DROP TABLE renewal_reminders",
    "DROP TABLE renewal_settings",
    "DROP FUNCTION deposit_deductions_guard()",
    "DROP FUNCTION move_outs_guard()",
    "DROP FUNCTION tenancy_notices_guard()",
    "ALTER TABLE notifications NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM notifications WHERE category = 'tenancy' OR target_type = 'tenancy'",
    "ALTER TABLE notifications FORCE ROW LEVEL SECURITY",
    "DELETE FROM notification_preferences WHERE category = 'tenancy'",
    *_check("notification_preferences", "category", OLD_CATEGORIES),
    *_check("notifications", "target_type", OLD_TARGETS),
    *_check("notifications", "category", OLD_CATEGORIES),
    "ALTER TABLE tenancy_deposits DROP CONSTRAINT tenancy_deposits_carried_fkey",
    "ALTER TABLE tenancy_deposits DROP COLUMN carried_from_tenancy_id",
    "DROP TRIGGER tenancies_archive_guard ON tenancies",
    "DROP FUNCTION tenancies_archive_guard()",
    "ALTER TABLE tenancies NO FORCE ROW LEVEL SECURITY",
    "UPDATE tenancies SET end_reason = 'other' WHERE end_reason = 'renewed'",
    "ALTER TABLE tenancies FORCE ROW LEVEL SECURITY",
    *_end_reason(OLD_REASONS),
    "ALTER TABLE tenancies DROP CONSTRAINT tenancies_archived",
    "ALTER TABLE tenancies DROP COLUMN archived_by",
    "ALTER TABLE tenancies DROP COLUMN archived_at",
    "DROP INDEX tenancies_one_renewal",
    "ALTER TABLE tenancies DROP CONSTRAINT tenancies_renews_other",
    "ALTER TABLE tenancies DROP CONSTRAINT tenancies_renews_fkey",
    "ALTER TABLE tenancies DROP COLUMN renews_tenancy_id",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
