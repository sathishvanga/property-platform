"""rent reminders (sub-project 6b): the reminder settings of each workspace, the pause of one
tenancy on its rent account, the record of every reminder sent (one per charge and kind), and
the notification category and target `rent`

The downgrade is for development only: it deletes the reminder settings and records and every
rent notification.

Revision ID: 0020
Revises: 0019
"""

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
# Agency-owned tables (Foundation rules): row-level security enabled and forced.
AGENCY_TABLES = ("rent_reminder_settings", "rent_reminders")
OLD_CATEGORIES = "'agreements', 'messages', 'issues', 'complaints', 'inspections'"
NEW_CATEGORIES = "'agreements', 'messages', 'issues', 'complaints', 'inspections', 'rent'"
OLD_TARGETS = (
    "'agreement', 'conversation', 'issue', 'complaint', 'inspection', 'inspection_summary'"
)
NEW_TARGETS = (
    "'agreement', 'conversation', 'issue', 'complaint', 'inspection', 'inspection_summary', "
    "'rent'"
)


def _check(table: str, column: str, values: str) -> list[str]:
    return [
        f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_check",
        f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_check CHECK ({column} IN ({values}))",
    ]


UPGRADE = [
    # --- Settings (spec 5): one row per workspace, made the first time they are saved; no row
    # means reminders are off with the default timings. `enabled_on` is the London date they
    # were last turned on: charges due before it never get a reminder (no flood on first run).
    """
    CREATE TABLE rent_reminder_settings (
      agency_id uuid PRIMARY KEY REFERENCES agencies (id),
      enabled boolean NOT NULL DEFAULT false,
      before_days smallint NOT NULL DEFAULT 3 CHECK (before_days BETWEEN 1 AND 14),
      after_days smallint NOT NULL DEFAULT 3 CHECK (after_days BETWEEN 1 AND 29),
      final_days smallint NOT NULL DEFAULT 14 CHECK (final_days BETWEEN 2 AND 30),
      enabled_on date,
      updated_by uuid NOT NULL REFERENCES users (id),
      updated_at timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT rent_reminder_settings_order CHECK (final_days > after_days),
      CONSTRAINT rent_reminder_settings_enabled CHECK (NOT enabled OR enabled_on IS NOT NULL)
    )
    """,
    # --- The pause of one tenancy (spec 5), with an optional note the purge blanks ------------
    "ALTER TABLE rent_accounts ADD COLUMN reminders_paused_at timestamptz",
    "ALTER TABLE rent_accounts ADD COLUMN reminders_paused_by uuid REFERENCES users (id)",
    """
    ALTER TABLE rent_accounts ADD COLUMN reminders_pause_note text NOT NULL DEFAULT ''
      CHECK (char_length(reminders_pause_note) <= 200)
    """,
    """
    ALTER TABLE rent_accounts ADD CONSTRAINT rent_accounts_pause CHECK (
      (reminders_paused_at IS NULL) = (reminders_paused_by IS NULL)
      AND (reminders_paused_at IS NOT NULL OR reminders_pause_note = '')
      AND (reminders_pause_note = '' OR reminders_pause_note ~ '[^[:space:]]')
    )
    """,
    # --- What was sent (spec 5): each charge gets each reminder at most once. `alert` is the
    # managing side's one in-app arrears alert per charge. Never updated, never deleted.
    """
    CREATE TABLE rent_reminders (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      entry_id uuid NOT NULL,
      kind text NOT NULL CHECK (kind IN ('before', 'after', 'final', 'alert')),
      recipients smallint NOT NULL CHECK (recipients >= 0),
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (entry_id, kind),
      FOREIGN KEY (agency_id, entry_id) REFERENCES rent_entries (agency_id, id)
    )
    """,
    # Only charges get reminders (never an opening balance or an extra charge).
    """
    CREATE FUNCTION rent_reminders_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NOT EXISTS (
           SELECT 1 FROM rent_entries e WHERE e.id = NEW.entry_id AND e.kind = 'charge') THEN
        RAISE EXCEPTION 'only a charge gets a rent reminder' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER rent_reminders_guard BEFORE INSERT ON rent_reminders
      FOR EACH ROW EXECUTE FUNCTION rent_reminders_guard()
    """,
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
    "GRANT SELECT, INSERT ON rent_reminder_settings TO app_user",
    """
    GRANT UPDATE (enabled, before_days, after_days, final_days, enabled_on, updated_by,
                  updated_at)
      ON rent_reminder_settings TO app_user
    """,
    """
    GRANT UPDATE (reminders_paused_at, reminders_paused_by, reminders_pause_note)
      ON rent_accounts TO app_user
    """,
    "GRANT SELECT, INSERT ON rent_reminders TO app_user",
]

# Rows using the new values cannot satisfy the 0019 checks, so they are deleted first (row-level
# security is lifted for that step, as 0018 did: the owner is not a superuser).
DOWNGRADE = [
    "ALTER TABLE notifications NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM notifications WHERE category = 'rent' OR target_type = 'rent'",
    "ALTER TABLE notifications FORCE ROW LEVEL SECURITY",
    "DELETE FROM notification_preferences WHERE category = 'rent'",
    *_check("notification_preferences", "category", OLD_CATEGORIES),
    *_check("notifications", "target_type", OLD_TARGETS),
    *_check("notifications", "category", OLD_CATEGORIES),
    "REVOKE UPDATE (reminders_paused_at, reminders_paused_by, reminders_pause_note) "
    "ON rent_accounts FROM app_user",
    *(f"REVOKE ALL ON {t} FROM app_user" for t in AGENCY_TABLES),
    "DROP TABLE rent_reminders",
    "DROP FUNCTION rent_reminders_guard()",
    "ALTER TABLE rent_accounts DROP CONSTRAINT rent_accounts_pause",
    "ALTER TABLE rent_accounts DROP COLUMN reminders_pause_note",
    "ALTER TABLE rent_accounts DROP COLUMN reminders_paused_by",
    "ALTER TABLE rent_accounts DROP COLUMN reminders_paused_at",
    "DROP TABLE rent_reminder_settings",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
