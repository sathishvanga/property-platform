"""rent tracking (sub-project 6a): one rent account per tenancy and its ledger of entries
(charges, opening balances, payments, debits and credits), reversed but never edited; receipt
numbers from the record counters; the two rent permissions

The downgrade is for development only: it deletes every rent account and entry.

Revision ID: 0019
Revises: 0018
"""

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
# Agency-owned tables (Foundation rules): row-level security enabled and forced.
AGENCY_TABLES = ("rent_accounts", "rent_entries")
RENT_PERMISSIONS = ("rent.view", "rent.manage")
# Spec section 3. owner_landlord is listed explicitly: migration 0011 copied the agency
# admin's permissions once and does not follow later additions. Applicants get none.
ROLE_GRANTS = {
    "rent.view": ("agency_admin", "agency_staff", "owner_landlord", "landlord", "tenant"),
    "rent.manage": ("agency_admin", "agency_staff", "owner_landlord"),
}
PERMISSION_ROWS = (
    (44, "rent.view", "See the rent ledger and receipts of your properties or your tenancy"),
    (45, "rent.manage", "Set up rent tracking and record or reverse rent entries"),
)
KINDS = "'charge', 'opening_owed', 'opening_credit', 'payment', 'debit', 'credit'"
METHODS = "'bank_transfer', 'standing_order', 'cash', 'cheque', 'card', 'other'"
OLD_COUNTER_KINDS = "'issue', 'complaint', 'inspection'"
NEW_COUNTER_KINDS = "'issue', 'complaint', 'inspection', 'receipt'"


def _check(table: str, column: str, values: str) -> list[str]:
    return [
        f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_check",
        f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_check CHECK ({column} IN ({values}))",
    ]


UPGRADE = [
    # --- Rent accounts (spec 4.2): one per tenancy, created by the setup ----------------------
    """
    CREATE TABLE rent_accounts (
      agency_id uuid NOT NULL REFERENCES agencies (id),
      tenancy_id uuid NOT NULL,
      first_due_on date NOT NULL,
      charged_through date,
      created_by uuid NOT NULL REFERENCES users (id),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      purged_at timestamptz,
      PRIMARY KEY (agency_id, tenancy_id),
      UNIQUE (tenancy_id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      CONSTRAINT rent_accounts_charged CHECK (
        charged_through IS NULL OR charged_through >= first_due_on
      )
    )
    """,
    # --- Entries (spec 4.2): never edited; reversed once; blanked by the retention purge -------
    f"""
    CREATE TABLE rent_entries (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      tenancy_id uuid NOT NULL,
      kind text NOT NULL CHECK (kind IN ({KINDS})),
      amount_pence bigint NOT NULL CHECK (amount_pence > 0 AND amount_pence <= 100000000),
      effective_on date NOT NULL,
      method text CHECK (method IN ({METHODS})),
      reference text NOT NULL DEFAULT '' CHECK (char_length(reference) <= 100),
      note text NOT NULL DEFAULT '' CHECK (char_length(note) <= 500),
      receipt_number integer CHECK (receipt_number >= 1),
      request_key uuid,
      created_by uuid REFERENCES users (id),
      created_at timestamptz NOT NULL DEFAULT now(),
      reversed_at timestamptz,
      reversed_by uuid REFERENCES users (id),
      reversal_reason text NOT NULL DEFAULT '' CHECK (char_length(reversal_reason) <= 500),
      purged_at timestamptz,
      UNIQUE (agency_id, id),
      UNIQUE (tenancy_id, request_key),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES rent_accounts (agency_id, tenancy_id),
      CONSTRAINT rent_entries_payment CHECK (
        (kind = 'payment') = (method IS NOT NULL)
        AND (kind = 'payment') = (receipt_number IS NOT NULL)
      ),
      CONSTRAINT rent_entries_manual CHECK (
        kind IN ('charge', 'opening_owed', 'opening_credit')
        OR (request_key IS NOT NULL AND created_by IS NOT NULL)
      ),
      -- A note, when given, holds more than whitespace; debits and credits need one.
      CONSTRAINT rent_entries_note CHECK (
        (note = '' OR note ~ '[^[:space:]]')
        AND (kind NOT IN ('debit', 'credit') OR note <> '' OR purged_at IS NOT NULL)
      ),
      CONSTRAINT rent_entries_reversal CHECK (
        (reversed_at IS NULL AND reversed_by IS NULL AND reversal_reason = '')
        OR (reversed_at IS NOT NULL AND reversed_by IS NOT NULL
            AND (reversal_reason ~ '[^[:space:]]'
                 OR (reversal_reason = '' AND purged_at IS NOT NULL)))
      ),
      CONSTRAINT rent_entries_text_purge CHECK (
        purged_at IS NULL OR (reference = '' AND note = '' AND reversal_reason = '')
      )
    )
    """,
    # Creating a charge twice is impossible: one live charge per tenancy and due date.
    """
    CREATE UNIQUE INDEX rent_entries_one_charge ON rent_entries (tenancy_id, effective_on)
      WHERE kind = 'charge' AND reversed_at IS NULL
    """,
    """
    CREATE UNIQUE INDEX rent_entries_one_opening ON rent_entries (tenancy_id)
      WHERE kind IN ('opening_owed', 'opening_credit') AND reversed_at IS NULL
    """,
    """
    CREATE UNIQUE INDEX rent_entries_receipt ON rent_entries (agency_id, receipt_number)
      WHERE receipt_number IS NOT NULL
    """,
    "CREATE INDEX rent_entries_ledger_idx ON rent_entries (tenancy_id, effective_on, created_at)",
    """
    CREATE INDEX rent_entries_month_idx ON rent_entries (agency_id, kind, effective_on)
      WHERE reversed_at IS NULL
    """,
    # --- Guards ---------------------------------------------------------------------------------
    # An entry is never edited (spec 4.2): only the reversal fields are set, once, and the
    # retention purge blanks the reference, note and reason. A purged entry never changes.
    """
    CREATE FUNCTION rent_entries_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged rent entry never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.id IS DISTINCT FROM OLD.id
         OR NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.tenancy_id IS DISTINCT FROM OLD.tenancy_id
         OR NEW.kind IS DISTINCT FROM OLD.kind
         OR NEW.amount_pence IS DISTINCT FROM OLD.amount_pence
         OR NEW.effective_on IS DISTINCT FROM OLD.effective_on
         OR NEW.method IS DISTINCT FROM OLD.method
         OR NEW.receipt_number IS DISTINCT FROM OLD.receipt_number
         OR NEW.request_key IS DISTINCT FROM OLD.request_key
         OR NEW.created_by IS DISTINCT FROM OLD.created_by
         OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'a rent entry is never edited' USING ERRCODE = 'check_violation';
      END IF;
      -- The purge blanks the reason, so a reversal in the same update would have none.
      IF OLD.reversed_at IS NULL AND NEW.reversed_at IS NOT NULL AND NEW.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a rent entry is not reversed and purged at once'
          USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.reversed_at IS NOT NULL
         AND (NEW.reversed_at IS DISTINCT FROM OLD.reversed_at
              OR NEW.reversed_by IS DISTINCT FROM OLD.reversed_by) THEN
        RAISE EXCEPTION 'a rent entry is reversed once' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.reversal_reason IS DISTINCT FROM OLD.reversal_reason
         AND NOT (OLD.reversed_at IS NULL AND NEW.reversed_at IS NOT NULL)
         AND NOT (NEW.purged_at IS NOT NULL AND NEW.reversal_reason = '') THEN
        RAISE EXCEPTION 'a reversal reason is written once' USING ERRCODE = 'check_violation';
      END IF;
      IF (NEW.reference IS DISTINCT FROM OLD.reference OR NEW.note IS DISTINCT FROM OLD.note)
         AND NOT (NEW.purged_at IS NOT NULL AND NEW.reference = '' AND NEW.note = '') THEN
        RAISE EXCEPTION 'a rent entry is never edited' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER rent_entries_guard BEFORE UPDATE ON rent_entries
      FOR EACH ROW EXECUTE FUNCTION rent_entries_guard()
    """,
    # A purged account is frozen (spec 4.2): it takes no new entries either.
    """
    CREATE FUNCTION rent_entries_insert_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF EXISTS (
           SELECT 1 FROM rent_accounts a
           WHERE a.tenancy_id = NEW.tenancy_id AND a.purged_at IS NOT NULL) THEN
        RAISE EXCEPTION 'a purged rent account takes no new entries'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER rent_entries_insert_guard BEFORE INSERT ON rent_entries
      FOR EACH ROW EXECUTE FUNCTION rent_entries_insert_guard()
    """,
    # The setup changes only while no payment was ever recorded (spec 4.1); a purged account
    # never changes.
    """
    CREATE FUNCTION rent_accounts_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged rent account never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.first_due_on IS DISTINCT FROM OLD.first_due_on AND EXISTS (
           SELECT 1 FROM rent_entries e
           WHERE e.tenancy_id = OLD.tenancy_id AND e.kind = 'payment') THEN
        RAISE EXCEPTION 'tracking cannot change after a payment is recorded'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER rent_accounts_guard BEFORE UPDATE ON rent_accounts
      FOR EACH ROW EXECUTE FUNCTION rent_accounts_guard()
    """,
    # --- Receipt numbers (spec 4.2): RCT-00012, per workspace -----------------------------------
    *_check("record_counters", "kind", NEW_COUNTER_KINDS),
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
    "GRANT SELECT, INSERT ON rent_accounts TO app_user",
    """
    GRANT UPDATE (first_due_on, charged_through, updated_at, purged_at)
      ON rent_accounts TO app_user
    """,
    "GRANT SELECT, INSERT ON rent_entries TO app_user",
    """
    GRANT UPDATE (reversed_at, reversed_by, reversal_reason, reference, note, purged_at)
      ON rent_entries TO app_user
    """,
    # --- Permissions ----------------------------------------------------------------------------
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
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {RENT_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {RENT_PERMISSIONS!r}",  # noqa: S608 - constants
    "ALTER TABLE record_counters NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM record_counters WHERE kind = 'receipt'",
    "ALTER TABLE record_counters FORCE ROW LEVEL SECURITY",
    *_check("record_counters", "kind", OLD_COUNTER_KINDS),
    *(f"REVOKE ALL ON {t} FROM app_user" for t in AGENCY_TABLES),
    "DROP TABLE rent_entries",
    "DROP TABLE rent_accounts",
    "DROP FUNCTION rent_entries_guard()",
    "DROP FUNCTION rent_entries_insert_guard()",
    "DROP FUNCTION rent_accounts_guard()",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
