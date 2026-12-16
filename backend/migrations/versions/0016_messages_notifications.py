"""messages and notifications: conversations, messages, attachments, read state, in-app
notifications, notification preferences, the extended notification log and the two message
permissions

Revision ID: 0016
Revises: 0015
"""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
# Agency-owned tables (Foundation rules): row-level security enabled and forced.
AGENCY_TABLES = (
    "conversations",
    "messages",
    "message_attachments",
    "conversation_reads",
    "notifications",
)
NEW_TABLES = (*AGENCY_TABLES, "notification_preferences")
MESSAGE_PERMISSIONS = ("messages.use", "messages.manage")
# Spec section 5.8. owner_landlord is listed explicitly: migration 0011 copied the agency admin's
# permissions once and does not follow later additions.
ROLE_GRANTS = {
    "messages.use": (
        "agency_admin",
        "agency_staff",
        "owner_landlord",
        "landlord",
        "tenant",
        "applicant",
    ),
    "messages.manage": ("agency_admin", "agency_staff", "owner_landlord"),
}
# Widened by later sub-projects (rent, inspections, issues, tenancy).
CATEGORIES = "'agreements', 'messages'"

UPGRADE = [
    """
    CREATE TABLE conversations (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      kind text NOT NULL CHECK (kind IN ('tenancy', 'property')),
      property_id uuid NOT NULL,
      tenancy_id uuid,
      subject text NOT NULL,
      created_by uuid NOT NULL REFERENCES users (id),
      last_message_at timestamptz NOT NULL,
      purged_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      CONSTRAINT conversations_kind_fields CHECK ((kind = 'tenancy') = (tenancy_id IS NOT NULL)),
      CONSTRAINT conversations_subject_length CHECK (
        char_length(subject) BETWEEN 1 AND 120 OR (subject = '' AND purged_at IS NOT NULL)
      )
    )
    """,
    """
    CREATE INDEX conversations_agency_recent_idx
      ON conversations (agency_id, last_message_at DESC)
    """,
    "CREATE INDEX conversations_tenancy_idx ON conversations (tenancy_id)",
    "CREATE INDEX conversations_property_idx ON conversations (property_id, kind)",
    """
    CREATE TABLE messages (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      conversation_id uuid NOT NULL,
      sender_user_id uuid NOT NULL REFERENCES users (id),
      body text NOT NULL,
      blanked_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, conversation_id) REFERENCES conversations (agency_id, id),
      CONSTRAINT messages_body_length CHECK (
        (blanked_at IS NULL AND char_length(body) BETWEEN 1 AND 5000)
        OR (blanked_at IS NOT NULL AND body = '')
      )
    )
    """,
    "CREATE INDEX messages_conversation_idx ON messages (conversation_id, created_at)",
    """
    CREATE TABLE message_attachments (
      id uuid PRIMARY KEY,
      agency_id uuid NOT NULL,
      conversation_id uuid NOT NULL,
      message_id uuid,
      uploaded_by uuid NOT NULL REFERENCES users (id),
      object_key text NOT NULL UNIQUE,
      display_filename text NOT NULL CHECK (char_length(display_filename) <= 200),
      content_type text NOT NULL
        CHECK (content_type IN ('application/pdf', 'image/jpeg', 'image/png')),
      size_bytes bigint NOT NULL CHECK (size_bytes BETWEEN 1 AND 10485760),
      sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
      scan_status text NOT NULL DEFAULT 'pending'
        CHECK (scan_status IN ('pending', 'clean', 'infected', 'failed')),
      purged_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, conversation_id) REFERENCES conversations (agency_id, id),
      FOREIGN KEY (agency_id, message_id) REFERENCES messages (agency_id, id)
    )
    """,
    "CREATE INDEX message_attachments_message_idx ON message_attachments (message_id)",
    """
    CREATE INDEX message_attachments_unsent_idx ON message_attachments (created_at)
      WHERE message_id IS NULL
    """,
    """
    CREATE TABLE conversation_reads (
      agency_id uuid NOT NULL,
      conversation_id uuid NOT NULL,
      user_id uuid NOT NULL REFERENCES users (id),
      last_read_at timestamptz NOT NULL,
      PRIMARY KEY (conversation_id, user_id),
      FOREIGN KEY (agency_id, conversation_id) REFERENCES conversations (agency_id, id)
    )
    """,
    "CREATE INDEX conversation_reads_user_idx ON conversation_reads (user_id)",
    f"""
    CREATE TABLE notifications (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      recipient_user_id uuid NOT NULL REFERENCES users (id),
      type text NOT NULL CHECK (char_length(type) BETWEEN 1 AND 60),
      category text NOT NULL CHECK (category IN ({CATEGORIES})),
      target_type text NOT NULL CHECK (target_type IN ('agreement', 'conversation')),
      target_id uuid NOT NULL,
      read_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE INDEX notifications_recipient_idx
      ON notifications (recipient_user_id, agency_id, created_at DESC)
    """,
    """
    CREATE INDEX notifications_unread_idx ON notifications (recipient_user_id, agency_id)
      WHERE read_at IS NULL
    """,
    "CREATE INDEX notifications_target_idx ON notifications (target_id)",
    "CREATE INDEX notifications_created_idx ON notifications (created_at)",
    # Not agency-owned: preferences are per person across every workspace (spec D10), like users.
    f"""
    CREATE TABLE notification_preferences (
      user_id uuid NOT NULL REFERENCES users (id),
      category text NOT NULL CHECK (category IN ({CATEGORIES})),
      email_enabled boolean NOT NULL,
      updated_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (user_id, category)
    )
    """,
    # --- notification_log (0015): link to the in-app entry, channel, the suppressed status -----
    """
    ALTER TABLE notification_log ADD COLUMN notification_id uuid
      REFERENCES notifications (id) ON DELETE SET NULL
    """,
    """
    ALTER TABLE notification_log ADD COLUMN channel text NOT NULL DEFAULT 'email'
      CHECK (channel IN ('email'))
    """,
    "ALTER TABLE notification_log DROP CONSTRAINT notification_log_status_check",
    """
    ALTER TABLE notification_log ADD CONSTRAINT notification_log_status_check
      CHECK (status IN ('sent', 'failed', 'skipped', 'suppressed'))
    """,
    """
    CREATE INDEX notification_log_recipient_idx ON notification_log (recipient_user_id, created_at)
    """,
    "CREATE INDEX notification_log_notification_idx ON notification_log (notification_id)",
    "CREATE INDEX notification_log_created_idx ON notification_log (created_at)",
    # --- Guards ---------------------------------------------------------------------------------
    # Messages are a record (spec D5): the only change is blanking by erasure or retention.
    """
    CREATE FUNCTION messages_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NEW.blanked_at IS NULL OR NEW.body <> ''
         OR (OLD.blanked_at IS NOT NULL AND NEW.blanked_at IS DISTINCT FROM OLD.blanked_at) THEN
        RAISE EXCEPTION 'messages can only be blanked' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER messages_guard BEFORE UPDATE ON messages
      FOR EACH ROW EXECUTE FUNCTION messages_guard()
    """,
    # Attachments: the scan result is final once it leaves pending, the message is set once, and
    # the display name changes only to '' with the purge, which is final.
    """
    CREATE FUNCTION message_attachments_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NEW.scan_status IS DISTINCT FROM OLD.scan_status AND OLD.scan_status <> 'pending' THEN
        RAISE EXCEPTION 'attachment scan result is final' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.message_id IS DISTINCT FROM OLD.message_id AND OLD.message_id IS NOT NULL THEN
        RAISE EXCEPTION 'attachment message is set once' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.purged_at IS NOT NULL AND NEW.purged_at IS DISTINCT FROM OLD.purged_at THEN
        RAISE EXCEPTION 'attachment purge is final' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.display_filename IS DISTINCT FROM OLD.display_filename
         AND (NEW.display_filename <> '' OR NEW.purged_at IS NULL) THEN
        RAISE EXCEPTION 'attachment names change only to blank at purge'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER message_attachments_guard BEFORE UPDATE ON message_attachments
      FOR EACH ROW EXECUTE FUNCTION message_attachments_guard()
    """,
    # --- Security ------------------------------------------------------------------------------
    *(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY" for t in AGENCY_TABLES),
    *(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY" for t in AGENCY_TABLES),
    *(
        f"""
        CREATE POLICY agency_isolation ON {t}
          USING (agency_id = {AGENCY}) WITH CHECK (agency_id = {AGENCY})
        """
        for t in AGENCY_TABLES
    ),
    "GRANT SELECT, INSERT ON conversations TO app_user",
    """
    GRANT UPDATE (last_message_at, updated_at, subject, purged_at) ON conversations TO app_user
    """,
    "GRANT SELECT, INSERT ON messages TO app_user",
    "GRANT UPDATE (body, blanked_at) ON messages TO app_user",
    "GRANT SELECT, INSERT ON message_attachments TO app_user",
    """
    GRANT UPDATE (message_id, scan_status, display_filename, purged_at)
      ON message_attachments TO app_user
    """,
    "GRANT SELECT, INSERT, UPDATE, DELETE ON conversation_reads TO app_user",
    "GRANT SELECT, INSERT, DELETE ON notifications TO app_user",
    "GRANT UPDATE (read_at) ON notifications TO app_user",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON notification_preferences TO app_user",
    "GRANT DELETE ON notification_log TO app_user",
    # --- Permissions ---------------------------------------------------------------------------
    """
    INSERT INTO permissions (id, key, description)
      VALUES (31, 'messages.use', 'Read and write in conversations you take part in')
    """,
    """
    INSERT INTO permissions (id, key, description)
      VALUES (32, 'messages.manage',
              'Act as the managing side in every conversation in the workspace')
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

# `suppressed` cannot be expressed before 0016, so those log rows are deleted first (row-level
# security is lifted for that step, as 0015 did for its backfill: the owner is not a superuser).
DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {MESSAGE_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {MESSAGE_PERMISSIONS!r}",  # noqa: S608 - constants
    "REVOKE DELETE ON notification_log FROM app_user",
    "ALTER TABLE notification_log NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM notification_log WHERE status = 'suppressed'",
    "ALTER TABLE notification_log FORCE ROW LEVEL SECURITY",
    "DROP INDEX notification_log_created_idx",
    "DROP INDEX notification_log_notification_idx",
    "DROP INDEX notification_log_recipient_idx",
    "ALTER TABLE notification_log DROP CONSTRAINT notification_log_status_check",
    """
    ALTER TABLE notification_log ADD CONSTRAINT notification_log_status_check
      CHECK (status IN ('sent', 'failed', 'skipped'))
    """,
    "ALTER TABLE notification_log DROP COLUMN channel",
    "ALTER TABLE notification_log DROP COLUMN notification_id",
    *(f"REVOKE ALL ON {t} FROM app_user" for t in NEW_TABLES),
    "DROP TABLE notification_preferences",
    "DROP TABLE notifications",
    "DROP TABLE conversation_reads",
    "DROP TABLE message_attachments",
    "DROP TABLE messages",
    "DROP TABLE conversations",
    "DROP FUNCTION message_attachments_guard()",
    "DROP FUNCTION messages_guard()",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
