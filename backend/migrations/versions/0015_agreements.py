"""agreements: per-tenancy agreement workflow, files, signers, events, notification log,
the cancelled tenancy status and the four agreement permissions

Revision ID: 0015
Revises: 0014
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
AGREEMENT_TABLES = (
    "agreements",
    "agreement_signers",
    "agreement_files",
    "agreement_events",
    "notification_log",
)
AGREEMENT_PERMISSIONS = (
    "agreements.view",
    "agreements.manage",
    "agreements.approve",
    "agreements.sign",
)
# Spec section 5. owner_landlord is listed explicitly: migration 0011 copied the agency admin's
# permissions once and does not follow later additions. Applicants hold view and sign because the
# people on a draft tenancy are usually still applicants: the tenant role comes with activation,
# which needs the completed agreement.
ROLE_GRANTS = {
    "agreements.view": (
        "agency_admin",
        "agency_staff",
        "owner_landlord",
        "landlord",
        "tenant",
        "applicant",
    ),
    "agreements.manage": ("agency_admin", "agency_staff", "owner_landlord"),
    "agreements.approve": ("landlord",),
    "agreements.sign": ("landlord", "owner_landlord", "tenant", "applicant"),
}
STATUSES = (
    "'awaiting_agency_upload', 'agency_draft_uploaded', 'awaiting_tenant_signature', "
    "'signed_document_received', 'under_agency_review', 'correction_requested', "
    "'awaiting_other_signature', 'completed', 'cancelled'"
)
OPEN_STATUSES = "status NOT IN ('completed', 'cancelled')"

UPGRADE = [
    # --- Tenancies: the cancelled status (spec section 2) ---------------------------------------
    "ALTER TABLE tenancies DROP CONSTRAINT tenancies_status_check",
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_status_check
      CHECK (status IN ('draft', 'active', 'ended', 'cancelled'))
    """,
    "ALTER TABLE tenancies ADD COLUMN cancelled_at timestamptz",
    "ALTER TABLE tenancies ADD COLUMN cancelled_by uuid REFERENCES users (id)",
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_cancelled_fields
      CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL))
    """,
    "ALTER TABLE tenancies DROP CONSTRAINT tenancies_activation_fields",
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_activation_fields
      CHECK (status IN ('draft', 'cancelled') OR activated_at IS NOT NULL)
    """,
    """
    CREATE OR REPLACE FUNCTION tenancies_status_change() RETURNS trigger
      LANGUAGE plpgsql AS $fn$
    BEGIN
      IF (OLD.status, NEW.status) NOT IN
          (('draft', 'active'), ('active', 'ended'), ('draft', 'cancelled')) THEN
        RAISE EXCEPTION 'Invalid tenancy status change' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    # --- Agreements -----------------------------------------------------------------------------
    f"""
    CREATE TABLE agreements (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      tenancy_id uuid NOT NULL,
      status text NOT NULL DEFAULT 'awaiting_agency_upload' CHECK (status IN ({STATUSES})),
      title text CHECK (title IS NULL OR char_length(title) BETWEEN 1 AND 200),
      document_type text
        CHECK (document_type IN ('tenancy_agreement', 'addendum', 'other')),
      jurisdiction text NOT NULL
        CHECK (jurisdiction IN ('england', 'wales', 'scotland', 'northern_ireland')),
      signing_deadline date,
      landlord_approval_required boolean NOT NULL,
      landlord_approved_at timestamptz,
      landlord_approved_by uuid REFERENCES users (id),
      responsibility_confirmed_at timestamptz,
      responsibility_confirmed_by uuid REFERENCES users (id),
      released_at timestamptz,
      released_by uuid REFERENCES users (id),
      completed_at timestamptz,
      executed_file_id uuid,
      cancelled_at timestamptz,
      cancelled_by uuid REFERENCES users (id),
      cancel_reason text CHECK (cancel_reason IS NULL OR char_length(cancel_reason) <= 500),
      files_purged_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      CONSTRAINT agreements_approval_fields CHECK (
        (landlord_approved_at IS NULL) = (landlord_approved_by IS NULL)
        AND (landlord_approved_at IS NULL OR landlord_approval_required)
      ),
      CONSTRAINT agreements_completed_fields CHECK (
        (status = 'completed') = (completed_at IS NOT NULL)
        AND (completed_at IS NULL OR executed_file_id IS NOT NULL)
      ),
      CONSTRAINT agreements_cancel_fields CHECK (
        (status = 'cancelled') = (cancelled_at IS NOT NULL)
        AND (cancelled_at IS NULL) = (cancel_reason IS NULL)
      ),
      CONSTRAINT agreements_uploaded_fields CHECK (
        status IN ('awaiting_agency_upload', 'cancelled')
        OR (title IS NOT NULL AND document_type IS NOT NULL
            AND responsibility_confirmed_at IS NOT NULL)
      ),
      CONSTRAINT agreements_released_fields CHECK (
        status IN ('awaiting_agency_upload', 'agency_draft_uploaded', 'cancelled')
        OR (released_at IS NOT NULL AND released_by IS NOT NULL)
      )
    )
    """,
    """
    CREATE UNIQUE INDEX agreements_one_open_per_tenancy ON agreements (tenancy_id)
      WHERE status <> 'cancelled'
    """,
    "CREATE INDEX agreements_agency_status_idx ON agreements (agency_id, status, created_at)",
    f"CREATE INDEX agreements_open_idx ON agreements (agency_id) WHERE {OPEN_STATUSES}",
    """
    CREATE TABLE agreement_signers (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      agreement_id uuid NOT NULL,
      party text NOT NULL CHECK (party IN ('tenant', 'landlord', 'other')),
      tenancy_tenant_id uuid,
      user_id uuid REFERENCES users (id),
      label text CHECK (label IS NULL OR char_length(label) <= 120),
      status text NOT NULL DEFAULT 'awaiting'
        CHECK (status IN ('awaiting', 'received', 'accepted', 'correction_requested')),
      current_file_id uuid,
      correction_reason text
        CHECK (correction_reason IS NULL OR char_length(correction_reason) <= 500),
      accepted_at timestamptz,
      accepted_by uuid REFERENCES users (id),
      removed_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, agreement_id) REFERENCES agreements (agency_id, id),
      CONSTRAINT agreement_signers_party_fields CHECK (
        (party = 'tenant') = (tenancy_tenant_id IS NOT NULL)
        AND (party <> 'landlord' OR user_id IS NOT NULL)
        AND (party <> 'other' OR (label IS NOT NULL AND user_id IS NULL))
      ),
      CONSTRAINT agreement_signers_status_fields CHECK (
        (status = 'awaiting' OR current_file_id IS NOT NULL)
        AND ((status = 'accepted') = (accepted_at IS NOT NULL))
        AND ((accepted_at IS NULL) = (accepted_by IS NULL))
        AND ((status = 'correction_requested') = (correction_reason IS NOT NULL))
      )
    )
    """,
    "CREATE INDEX agreement_signers_agreement_idx ON agreement_signers (agreement_id)",
    "CREATE INDEX agreement_signers_user_idx ON agreement_signers (user_id)",
    """
    CREATE TABLE agreement_files (
      id uuid PRIMARY KEY,
      agency_id uuid NOT NULL,
      agreement_id uuid NOT NULL,
      kind text NOT NULL CHECK (kind IN ('unsigned', 'signed', 'executed')),
      version_no integer NOT NULL CHECK (version_no >= 1),
      version_label text CHECK (version_label IS NULL OR char_length(version_label) <= 50),
      supersedes_file_id uuid,
      signed_against_file_id uuid,
      signer_id uuid,
      uploaded_by uuid NOT NULL REFERENCES users (id),
      uploaded_on_behalf_of_signer_id uuid,
      on_behalf_reason text
        CHECK (on_behalf_reason IS NULL OR char_length(on_behalf_reason) <= 500),
      object_key text NOT NULL UNIQUE,
      display_filename text NOT NULL CHECK (char_length(display_filename) <= 200),
      content_type text NOT NULL CHECK (content_type IN (
        'application/pdf', 'image/jpeg', 'image/png',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document')),
      size_bytes bigint NOT NULL CHECK (size_bytes BETWEEN 1 AND 20971520),
      sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
      scan_status text NOT NULL DEFAULT 'pending'
        CHECK (scan_status IN ('pending', 'clean', 'infected', 'failed')),
      purged_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      UNIQUE (agreement_id, kind, version_no),
      FOREIGN KEY (agency_id, agreement_id) REFERENCES agreements (agency_id, id),
      FOREIGN KEY (agency_id, supersedes_file_id) REFERENCES agreement_files (agency_id, id),
      FOREIGN KEY (agency_id, signed_against_file_id) REFERENCES agreement_files (agency_id, id),
      FOREIGN KEY (agency_id, signer_id) REFERENCES agreement_signers (agency_id, id),
      FOREIGN KEY (agency_id, uploaded_on_behalf_of_signer_id)
        REFERENCES agreement_signers (agency_id, id),
      CONSTRAINT agreement_files_signed_fields CHECK (
        (kind = 'signed') = (signer_id IS NOT NULL)
        AND (kind <> 'signed' OR signed_against_file_id IS NOT NULL)
        AND (uploaded_on_behalf_of_signer_id IS NULL
             OR (uploaded_on_behalf_of_signer_id = signer_id AND on_behalf_reason IS NOT NULL))
      )
    )
    """,
    "CREATE INDEX agreement_files_agreement_idx ON agreement_files (agreement_id, created_at)",
    """
    ALTER TABLE agreements ADD CONSTRAINT agreements_executed_file_fk
      FOREIGN KEY (agency_id, executed_file_id) REFERENCES agreement_files (agency_id, id)
    """,
    """
    ALTER TABLE agreement_signers ADD CONSTRAINT agreement_signers_current_file_fk
      FOREIGN KEY (agency_id, current_file_id) REFERENCES agreement_files (agency_id, id)
    """,
    """
    CREATE TABLE agreement_events (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      agreement_id uuid NOT NULL,
      actor_user_id uuid REFERENCES users (id),
      action text NOT NULL CHECK (action IN (
        'upload_unsigned', 'landlord_approve', 'release', 'download', 'upload_signed',
        'start_review', 'accept', 'request_correction', 'upload_other_signature', 'complete',
        'cancel', 'upload_executed')),
      file_id uuid,
      signer_id uuid,
      reason text CHECK (reason IS NULL OR char_length(reason) <= 500),
      created_at timestamptz NOT NULL DEFAULT now(),
      FOREIGN KEY (agency_id, agreement_id) REFERENCES agreements (agency_id, id),
      FOREIGN KEY (agency_id, file_id) REFERENCES agreement_files (agency_id, id),
      FOREIGN KEY (agency_id, signer_id) REFERENCES agreement_signers (agency_id, id)
    )
    """,
    "CREATE INDEX agreement_events_agreement_idx ON agreement_events (agreement_id, created_at)",
    """
    CREATE TABLE notification_log (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      recipient_user_id uuid REFERENCES users (id),
      type text NOT NULL CHECK (char_length(type) BETWEEN 1 AND 60),
      status text NOT NULL CHECK (status IN ('sent', 'failed', 'skipped')),
      provider_message_id text
        CHECK (provider_message_id IS NULL OR char_length(provider_message_id) <= 200),
      created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX notification_log_agency_idx ON notification_log (agency_id, created_at)",
    # Files keep their content fields for ever: the runtime role may change only the scan result
    # (once, from pending) and, at purge, clear the display name and on-behalf reason.
    """
    CREATE FUNCTION agreement_files_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NEW.scan_status IS DISTINCT FROM OLD.scan_status AND OLD.scan_status <> 'pending' THEN
        RAISE EXCEPTION 'agreement file scan result is final' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.purged_at IS NOT NULL AND NEW.purged_at IS DISTINCT FROM OLD.purged_at THEN
        RAISE EXCEPTION 'agreement file purge is final' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.purged_at IS NULL AND (
          NEW.display_filename IS DISTINCT FROM OLD.display_filename
          OR NEW.on_behalf_reason IS DISTINCT FROM OLD.on_behalf_reason) THEN
        RAISE EXCEPTION 'agreement file fields change only at purge'
          USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.purged_at IS NOT NULL AND (
          (NEW.display_filename IS DISTINCT FROM OLD.display_filename
           AND NEW.display_filename <> '')
          OR (NEW.on_behalf_reason IS DISTINCT FROM OLD.on_behalf_reason
              AND NEW.on_behalf_reason IS NOT NULL)) THEN
        RAISE EXCEPTION 'a purge only clears agreement file fields'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER agreement_files_guard BEFORE UPDATE ON agreement_files
      FOR EACH ROW EXECUTE FUNCTION agreement_files_guard()
    """,
    # Events are append-only; the retention purge may only clear the free-text reason.
    """
    CREATE FUNCTION agreement_events_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NEW.reason IS NOT NULL THEN
        RAISE EXCEPTION 'agreement events are append-only' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER agreement_events_guard BEFORE UPDATE ON agreement_events
      FOR EACH ROW EXECUTE FUNCTION agreement_events_guard()
    """,
    # An agreement can be deleted (with its draft tenancy) only while it has no file and no event.
    """
    CREATE FUNCTION agreements_delete_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF EXISTS (SELECT 1 FROM agreement_files WHERE agreement_id = OLD.id)
         OR EXISTS (SELECT 1 FROM agreement_events WHERE agreement_id = OLD.id) THEN
        RAISE EXCEPTION 'an agreement with files or history cannot be deleted'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN OLD;
    END
    $fn$
    """,
    """
    CREATE TRIGGER agreements_delete_guard BEFORE DELETE ON agreements
      FOR EACH ROW EXECUTE FUNCTION agreements_delete_guard()
    """,
    *(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY" for t in AGREEMENT_TABLES),
    *(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY" for t in AGREEMENT_TABLES),
    *(
        f"""
        CREATE POLICY agency_isolation ON {t}
          USING (agency_id = {AGENCY}) WITH CHECK (agency_id = {AGENCY})
        """
        for t in AGREEMENT_TABLES
    ),
    "GRANT SELECT, INSERT, UPDATE, DELETE ON agreements TO app_user",
    "GRANT SELECT, INSERT, UPDATE ON agreement_signers TO app_user",
    "GRANT SELECT, INSERT ON agreement_files TO app_user",
    """
    GRANT UPDATE (scan_status, purged_at, display_filename, on_behalf_reason)
      ON agreement_files TO app_user
    """,
    "GRANT SELECT, INSERT ON agreement_events TO app_user",
    "GRANT UPDATE (reason) ON agreement_events TO app_user",
    "GRANT SELECT, INSERT ON notification_log TO app_user",
    # Every draft tenancy gets its agreement (spec section 2). Drafts that exist now get one here.
    # Row-level security is lifted for the copy: on RDS the owner is neither superuser nor
    # BYPASSRLS, so with FORCE on, the SELECT would see no tenancies.
    *(
        f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY"
        for t in ("tenancies", "properties", "agencies", "agreements")
    ),
    """
    INSERT INTO agreements (agency_id, tenancy_id, jurisdiction, landlord_approval_required)
      SELECT t.agency_id, t.id, p.jurisdiction,
             a.kind = 'agency' AND p.approval_authority = 'landlord'
      FROM tenancies t
      JOIN properties p ON p.id = t.property_id
      JOIN agencies a ON a.id = t.agency_id
      WHERE t.status = 'draft'
    """,
    *(
        f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY"
        for t in ("tenancies", "properties", "agencies", "agreements")
    ),
    """
    INSERT INTO permissions (id, key, description)
      VALUES (27, 'agreements.view', 'View tenancy agreements and their history')
    """,
    """
    INSERT INTO permissions (id, key, description)
      VALUES (28, 'agreements.manage',
              'Upload, release, review, complete and cancel tenancy agreements')
    """,
    """
    INSERT INTO permissions (id, key, description)
      VALUES (29, 'agreements.approve', 'Approve a tenancy agreement before it is released')
    """,
    """
    INSERT INTO permissions (id, key, description)
      VALUES (30, 'agreements.sign', 'Upload a signed copy of own tenancy agreement')
    """,
    *(
        f"""
        INSERT INTO role_permissions (role_id, permission_id)
          SELECT r.id, p.id FROM roles r, permissions p
          WHERE p.key = '{permission}' AND r.key IN ('{"', '".join(roles)}')
        """  # noqa: S608 - constants only, no user input
        for permission, roles in ROLE_GRANTS.items()
    ),
]

# A cancelled tenancy cannot be expressed before 0015, so the downgrade deletes cancelled
# tenancies with their tenant rows (history only, like the agreement tables it drops). Row-level
# security and the draft-only delete trigger are lifted for that step, as for the backfill.
DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {AGREEMENT_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {AGREEMENT_PERMISSIONS!r}",  # noqa: S608 - constants
    *(f"REVOKE ALL ON {t} FROM app_user" for t in AGREEMENT_TABLES),
    "DROP TABLE notification_log",
    "DROP TABLE agreement_events",
    "ALTER TABLE agreements DROP CONSTRAINT agreements_executed_file_fk",
    "ALTER TABLE agreement_signers DROP CONSTRAINT agreement_signers_current_file_fk",
    "DROP TABLE agreement_files",
    "DROP TABLE agreement_signers",
    "DROP TABLE agreements",
    "DROP FUNCTION agreements_delete_guard()",
    "DROP FUNCTION agreement_events_guard()",
    "DROP FUNCTION agreement_files_guard()",
    "ALTER TABLE tenancies NO FORCE ROW LEVEL SECURITY",
    "ALTER TABLE tenancy_tenants NO FORCE ROW LEVEL SECURITY",
    """
    DELETE FROM tenancy_tenants
      WHERE tenancy_id IN (SELECT id FROM tenancies WHERE status = 'cancelled')
    """,
    "ALTER TABLE tenancies DISABLE TRIGGER tenancies_only_draft_delete",
    "DELETE FROM tenancies WHERE status = 'cancelled'",
    "ALTER TABLE tenancies ENABLE TRIGGER tenancies_only_draft_delete",
    "ALTER TABLE tenancy_tenants FORCE ROW LEVEL SECURITY",
    "ALTER TABLE tenancies FORCE ROW LEVEL SECURITY",
    """
    CREATE OR REPLACE FUNCTION tenancies_status_change() RETURNS trigger
      LANGUAGE plpgsql AS $fn$
    BEGIN
      IF (OLD.status, NEW.status) NOT IN (('draft', 'active'), ('active', 'ended')) THEN
        RAISE EXCEPTION 'Invalid tenancy status change' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    "ALTER TABLE tenancies DROP CONSTRAINT tenancies_activation_fields",
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_activation_fields
      CHECK (status = 'draft' OR activated_at IS NOT NULL)
    """,
    "ALTER TABLE tenancies DROP CONSTRAINT tenancies_cancelled_fields",
    "ALTER TABLE tenancies DROP COLUMN cancelled_by",
    "ALTER TABLE tenancies DROP COLUMN cancelled_at",
    "ALTER TABLE tenancies DROP CONSTRAINT tenancies_status_check",
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_status_check
      CHECK (status IN ('draft', 'active', 'ended'))
    """,
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
