"""deposits, landlord statements and exports (sub-project 6c): one deposit record per tenancy
with certificate files as a fourth evidence subject, deductions per property (reversed, never
edited), and the permission to see statements and export rent records

The downgrade is for development only: it deletes every deposit, deduction and deposit file
row (stored objects stay).

Revision ID: 0022
Revises: 0021
"""

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
# Agency-owned tables (Foundation rules): row-level security enabled and forced.
AGENCY_TABLES = ("tenancy_deposits", "rent_deductions")
PERMISSION = "rent.statements"
# Spec section 3: statements and exports for the managing side and landlords; never tenants.
# owner_landlord is listed explicitly (migration 0011 copied the admin's grants once).
STATEMENT_ROLES = ("agency_admin", "agency_staff", "owner_landlord", "landlord")
OLD_SUBJECTS = "'issue', 'complaint', 'inspection'"
NEW_SUBJECTS = "'issue', 'complaint', 'inspection', 'deposit'"

# The evidence guard as migration 0018 left it, restored by the downgrade.
EVIDENCE_GUARD_0018 = """
    CREATE OR REPLACE FUNCTION evidence_files_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NEW.scan_status IS DISTINCT FROM OLD.scan_status AND OLD.scan_status <> 'pending' THEN
        RAISE EXCEPTION 'evidence scan result is final' USING ERRCODE = 'check_violation';
      END IF;
      IF (NEW.issue_id IS DISTINCT FROM OLD.issue_id AND OLD.issue_id IS NOT NULL)
         OR (NEW.complaint_id IS DISTINCT FROM OLD.complaint_id AND OLD.complaint_id IS NOT NULL)
         OR (NEW.issue_update_id IS DISTINCT FROM OLD.issue_update_id
             AND OLD.issue_update_id IS NOT NULL)
         OR (NEW.complaint_update_id IS DISTINCT FROM OLD.complaint_update_id
             AND OLD.complaint_update_id IS NOT NULL)
         OR (NEW.inspection_id IS DISTINCT FROM OLD.inspection_id
             AND OLD.inspection_id IS NOT NULL) THEN
        RAISE EXCEPTION 'evidence links are set once' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.captured_at IS DISTINCT FROM OLD.captured_at THEN
        RAISE EXCEPTION 'evidence capture time never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.purged_at IS NOT NULL AND NEW.purged_at IS DISTINCT FROM OLD.purged_at THEN
        RAISE EXCEPTION 'evidence purge is final' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.display_filename IS DISTINCT FROM OLD.display_filename
         AND (NEW.display_filename <> '' OR NEW.purged_at IS NULL) THEN
        RAISE EXCEPTION 'evidence names change only to blank at purge'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
"""
# 0022 adds: the deposit link is set once.
EVIDENCE_GUARD_0022 = EVIDENCE_GUARD_0018.replace(
    """         OR (NEW.inspection_id IS DISTINCT FROM OLD.inspection_id
             AND OLD.inspection_id IS NOT NULL) THEN""",
    """         OR (NEW.inspection_id IS DISTINCT FROM OLD.inspection_id
             AND OLD.inspection_id IS NOT NULL)
         OR (NEW.deposit_id IS DISTINCT FROM OLD.deposit_id
             AND OLD.deposit_id IS NOT NULL) THEN""",
)
EVIDENCE_SUBJECT_0018 = """
    ALTER TABLE evidence_files ADD CONSTRAINT evidence_subject CHECK (
      (subject_type = 'issue' OR (issue_id IS NULL AND issue_update_id IS NULL))
      AND (subject_type = 'complaint' OR (complaint_id IS NULL AND complaint_update_id IS NULL))
      AND (subject_type = 'inspection' OR (inspection_id IS NULL AND captured_at IS NULL))
      AND (issue_update_id IS NULL OR issue_id IS NOT NULL)
      AND (complaint_update_id IS NULL OR complaint_id IS NOT NULL)
    )
"""
# Only a deposit file has a deposit id, and a deposit file names its tenancy.
EVIDENCE_SUBJECT_0022 = EVIDENCE_SUBJECT_0018.replace(
    "      AND (issue_update_id IS NULL OR issue_id IS NOT NULL)",
    "      AND (subject_type = 'deposit' OR deposit_id IS NULL)\n"
    "      AND (subject_type <> 'deposit' OR tenancy_id IS NOT NULL)\n"
    "      AND (issue_update_id IS NULL OR issue_id IS NOT NULL)",
)
STAGED_0018 = """
    CREATE INDEX evidence_files_staged_idx ON evidence_files (created_at)
      WHERE issue_id IS NULL AND complaint_id IS NULL AND inspection_id IS NULL
"""
STAGED_0022 = """
    CREATE INDEX evidence_files_staged_idx ON evidence_files (created_at)
      WHERE issue_id IS NULL AND complaint_id IS NULL AND inspection_id IS NULL
        AND deposit_id IS NULL
"""


def _check(table: str, column: str, values: str) -> list[str]:
    return [
        f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_check",
        f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_check CHECK ({column} IN ({values}))",
    ]


UPGRADE = [
    # --- Deposits (spec 6.1): one record per tenancy, edited by the managing side ----------------
    """
    CREATE TABLE tenancy_deposits (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      tenancy_id uuid NOT NULL UNIQUE,
      amount_pence bigint NOT NULL CHECK (amount_pence > 0 AND amount_pence <= 100000000),
      received_on date NOT NULL,
      held_by text NOT NULL CHECK (held_by IN ('scheme', 'landlord', 'agency')),
      scheme_name text NOT NULL DEFAULT '' CHECK (char_length(scheme_name) <= 100),
      reference text NOT NULL DEFAULT '' CHECK (char_length(reference) <= 100),
      protected_on date,
      information_given_on date,
      note text NOT NULL DEFAULT '' CHECK (char_length(note) <= 500),
      created_by uuid NOT NULL REFERENCES users (id),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_by uuid NOT NULL REFERENCES users (id),
      updated_at timestamptz NOT NULL DEFAULT now(),
      purged_at timestamptz,
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      CONSTRAINT tenancy_deposits_scheme CHECK (held_by <> 'scheme' OR scheme_name <> ''),
      CONSTRAINT tenancy_deposits_protected CHECK (
        protected_on IS NULL OR protected_on >= received_on
      ),
      CONSTRAINT tenancy_deposits_information CHECK (
        information_given_on IS NULL OR information_given_on >= received_on
      ),
      CONSTRAINT tenancy_deposits_text CHECK (
        (scheme_name = '' OR scheme_name ~ '[^[:space:]]')
        AND (reference = '' OR reference ~ '[^[:space:]]')
        AND (note = '' OR note ~ '[^[:space:]]')
      ),
      CONSTRAINT tenancy_deposits_text_purge CHECK (
        purged_at IS NULL OR (reference = '' AND note = '')
      )
    )
    """,
    """
    CREATE FUNCTION tenancy_deposits_insert_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NOT EXISTS (
           SELECT 1 FROM tenancies t
           WHERE t.id = NEW.tenancy_id AND t.status IN ('active', 'ended')) THEN
        RAISE EXCEPTION 'a deposit is recorded only on an active or ended tenancy'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER tenancy_deposits_insert_guard BEFORE INSERT ON tenancy_deposits
      FOR EACH ROW EXECUTE FUNCTION tenancy_deposits_insert_guard()
    """,
    """
    CREATE FUNCTION tenancy_deposits_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged deposit record never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.id IS DISTINCT FROM OLD.id
         OR NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.tenancy_id IS DISTINCT FROM OLD.tenancy_id
         OR NEW.created_by IS DISTINCT FROM OLD.created_by
         OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'a deposit record keeps its tenancy and creator'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER tenancy_deposits_guard BEFORE UPDATE ON tenancy_deposits
      FOR EACH ROW EXECUTE FUNCTION tenancy_deposits_guard()
    """,
    # --- Deductions (spec 6.2): per property; reversed, never edited; blanked by retention -------
    """
    CREATE TABLE rent_deductions (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      property_id uuid NOT NULL,
      dated_on date NOT NULL,
      category text NOT NULL CHECK (category IN ('management_fee', 'repair', 'other')),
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
      UNIQUE (property_id, request_key),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      CONSTRAINT rent_deductions_description CHECK (
        description ~ '[^[:space:]]' OR (description = '' AND purged_at IS NOT NULL)
      ),
      CONSTRAINT rent_deductions_reversal CHECK (
        (reversed_at IS NULL AND reversed_by IS NULL AND reversal_reason = '')
        OR (reversed_at IS NOT NULL AND reversed_by IS NOT NULL
            AND (reversal_reason ~ '[^[:space:]]'
                 OR (reversal_reason = '' AND purged_at IS NOT NULL)))
      ),
      CONSTRAINT rent_deductions_text_purge CHECK (
        purged_at IS NULL OR (description = '' AND reversal_reason = '')
      )
    )
    """,
    "CREATE INDEX rent_deductions_property_idx ON rent_deductions (property_id, dated_on)",
    """
    CREATE FUNCTION rent_deductions_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged deduction never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.id IS DISTINCT FROM OLD.id
         OR NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.property_id IS DISTINCT FROM OLD.property_id
         OR NEW.dated_on IS DISTINCT FROM OLD.dated_on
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
    CREATE TRIGGER rent_deductions_guard BEFORE UPDATE ON rent_deductions
      FOR EACH ROW EXECUTE FUNCTION rent_deductions_guard()
    """,
    # --- Deposit certificates: a fourth evidence subject (spec 6.1) ------------------------------
    *_check("evidence_files", "subject_type", NEW_SUBJECTS),
    "ALTER TABLE evidence_files ADD COLUMN deposit_id uuid",
    """
    ALTER TABLE evidence_files ADD CONSTRAINT evidence_files_agency_id_deposit_id_fkey
      FOREIGN KEY (agency_id, deposit_id) REFERENCES tenancy_deposits (agency_id, id)
    """,
    "ALTER TABLE evidence_files DROP CONSTRAINT evidence_subject",
    EVIDENCE_SUBJECT_0022,
    EVIDENCE_GUARD_0022,
    "CREATE INDEX evidence_files_deposit_idx ON evidence_files (deposit_id)",
    "DROP INDEX evidence_files_staged_idx",
    STAGED_0022,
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
    "GRANT SELECT, INSERT ON tenancy_deposits TO app_user",
    """
    GRANT UPDATE (amount_pence, received_on, held_by, scheme_name, reference, protected_on,
                  information_given_on, note,
                  updated_by, updated_at, purged_at)
      ON tenancy_deposits TO app_user
    """,
    "GRANT SELECT, INSERT ON rent_deductions TO app_user",
    """
    GRANT UPDATE (reversed_at, reversed_by, reversal_reason, description, purged_at)
      ON rent_deductions TO app_user
    """,
    "GRANT UPDATE (deposit_id) ON evidence_files TO app_user",
    # --- Permission -----------------------------------------------------------------------------
    f"""
    INSERT INTO permissions (id, key, description)
      VALUES (46, '{PERMISSION}', 'See landlord statements and export rent records')
    """,  # noqa: S608 - constants only
    f"""
    INSERT INTO role_permissions (role_id, permission_id)
      SELECT r.id, p.id FROM roles r, permissions p
      WHERE p.key = '{PERMISSION}' AND r.key IN ('{"', '".join(STATEMENT_ROLES)}')
    """,  # noqa: S608 - constants only, no user input
]

DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key = '{PERMISSION}')
    """,  # noqa: S608 - constants only
    f"DELETE FROM permissions WHERE key = '{PERMISSION}'",  # noqa: S608 - constants only
    "ALTER TABLE evidence_files NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM evidence_files WHERE subject_type = 'deposit'",
    "ALTER TABLE evidence_files FORCE ROW LEVEL SECURITY",
    "REVOKE UPDATE (deposit_id) ON evidence_files FROM app_user",
    "DROP INDEX evidence_files_staged_idx",
    STAGED_0018,
    "DROP INDEX evidence_files_deposit_idx",
    "ALTER TABLE evidence_files DROP CONSTRAINT evidence_subject",
    EVIDENCE_SUBJECT_0018,
    EVIDENCE_GUARD_0018,
    "ALTER TABLE evidence_files DROP CONSTRAINT evidence_files_agency_id_deposit_id_fkey",
    "ALTER TABLE evidence_files DROP COLUMN deposit_id",
    *_check("evidence_files", "subject_type", OLD_SUBJECTS),
    *(f"REVOKE ALL ON {t} FROM app_user" for t in AGENCY_TABLES),
    "DROP TABLE rent_deductions",
    "DROP TABLE tenancy_deposits",
    "DROP FUNCTION rent_deductions_guard()",
    "DROP FUNCTION tenancy_deposits_guard()",
    "DROP FUNCTION tenancy_deposits_insert_guard()",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
