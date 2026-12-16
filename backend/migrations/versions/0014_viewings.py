"""viewings: viewing requests, bookings and outcomes, with their three permissions

Revision ID: 0014
Revises: 0013
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
VIEWING_PERMISSIONS = ("viewings.view", "viewings.manage", "viewings.request")
# Spec 5.2. owner_landlord is listed explicitly: migration 0011 copied the agency admin's
# permissions once and does not follow later additions.
ROLE_GRANTS = {
    "viewings.view": ("agency_admin", "agency_staff", "owner_landlord", "landlord", "applicant"),
    "viewings.manage": ("agency_admin", "agency_staff", "owner_landlord"),
    "viewings.request": ("applicant",),
}

UPGRADE = [
    """
    CREATE TABLE viewings (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      listing_id uuid NOT NULL,
      property_id uuid NOT NULL,
      requester_user_id uuid NOT NULL REFERENCES users (id),
      status text NOT NULL DEFAULT 'requested'
        CHECK (status IN ('requested', 'scheduled', 'attended', 'no_show', 'cancelled')),
      preferred_times jsonb NOT NULL,
      message text CHECK (message IS NULL OR char_length(message) <= 1000),
      starts_at timestamptz,
      duration_minutes smallint CHECK (duration_minutes IN (15, 30, 45, 60)),
      arrival_instructions text
        CHECK (arrival_instructions IS NULL OR char_length(arrival_instructions) <= 500),
      scheduled_by uuid REFERENCES users (id),
      scheduled_at timestamptz,
      applicant_confirmed_at timestamptz,
      outcome_by uuid REFERENCES users (id),
      outcome_at timestamptz,
      staff_note text CHECK (staff_note IS NULL OR char_length(staff_note) <= 1000),
      cancelled_by uuid REFERENCES users (id),
      cancelled_at timestamptz,
      cancel_reason text CHECK (cancel_reason IN
        ('applicant_cancelled', 'no_longer_available', 'no_suitable_time', 'listing_closed',
         'other')),
      erased_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, listing_id, property_id)
        REFERENCES listings (agency_id, id, property_id),
      CONSTRAINT viewings_booked_fields CHECK (
        status NOT IN ('scheduled', 'attended', 'no_show')
        OR (starts_at IS NOT NULL AND duration_minutes IS NOT NULL
            AND scheduled_by IS NOT NULL AND scheduled_at IS NOT NULL)
      ),
      CONSTRAINT viewings_outcome_fields CHECK (
        (status IN ('attended', 'no_show')) = (outcome_at IS NOT NULL)
        AND (outcome_at IS NULL OR outcome_by IS NOT NULL)
      ),
      CONSTRAINT viewings_cancel_fields CHECK (
        (status = 'cancelled') = (cancelled_at IS NOT NULL)
        AND (cancelled_at IS NULL) = (cancel_reason IS NULL)
      ),
      CONSTRAINT viewings_confirm_fields
        CHECK (applicant_confirmed_at IS NULL OR status <> 'requested'),
      CONSTRAINT viewings_preferred_count CHECK (
        CASE WHEN jsonb_typeof(preferred_times) = 'array'
          THEN jsonb_array_length(preferred_times) BETWEEN 1 AND 3
          ELSE false END
      )
    )
    """,
    """
    CREATE UNIQUE INDEX viewings_one_open ON viewings (listing_id, requester_user_id)
      WHERE status IN ('requested', 'scheduled')
    """,
    "CREATE INDEX viewings_agency_status_idx ON viewings (agency_id, status, starts_at)",
    "CREATE INDEX viewings_listing_idx ON viewings (agency_id, listing_id)",
    "CREATE INDEX viewings_requester_idx ON viewings (requester_user_id, listing_id)",
    "ALTER TABLE viewings ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE viewings FORCE ROW LEVEL SECURITY",
    f"""
    CREATE POLICY agency_isolation ON viewings
      USING (agency_id = {AGENCY}) WITH CHECK (agency_id = {AGENCY})
    """,
    # No DELETE: rows are kept and blanked, as applications are.
    "GRANT SELECT, INSERT, UPDATE ON viewings TO app_user",
    "INSERT INTO permissions (id, key, description) VALUES (24, 'viewings.view', 'View viewings')",
    """
    INSERT INTO permissions (id, key, description)
      VALUES (25, 'viewings.manage', 'Book, move, cancel and record the outcome of viewings')
    """,
    """
    INSERT INTO permissions (id, key, description)
      VALUES (26, 'viewings.request', 'Request and cancel own viewings')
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

DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {VIEWING_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {VIEWING_PERMISSIONS!r}",  # noqa: S608 - constants only
    "REVOKE ALL ON viewings FROM app_user",
    "DROP TABLE viewings",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
