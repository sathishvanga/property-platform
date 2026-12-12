"""lettings: listings, listing photos, applications, application people and checks

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
AGENCY_TABLES = [
    "listings",
    "listing_photos",
    "applications",
    "application_people",
    "application_checks",
]
GRANTS = {
    "listings": "SELECT, INSERT, UPDATE",
    "listing_photos": "SELECT, INSERT, UPDATE, DELETE",
    "applications": "SELECT, INSERT, UPDATE",
    "application_people": "SELECT, INSERT, UPDATE",
    "application_checks": "SELECT, INSERT, UPDATE",
}

TABLES = [
    """
    CREATE TABLE listings (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies(id),
      property_id uuid NOT NULL,
      slug text NOT NULL UNIQUE CHECK (slug ~ '^[A-Za-z0-9]{12}$'),
      status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'closed')),
      headline text NOT NULL CHECK (char_length(headline) BETWEEN 1 AND 120),
      description text NOT NULL CHECK (char_length(description) BETWEEN 1 AND 5000),
      area_label text NOT NULL CHECK (char_length(area_label) BETWEEN 1 AND 80),
      rent_pence bigint NOT NULL CHECK (rent_pence > 0),
      rent_frequency text NOT NULL CHECK (rent_frequency IN ('monthly', 'weekly')),
      available_from date NOT NULL,
      accepting_applications boolean NOT NULL DEFAULT true,
      published_at timestamptz,
      closed_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      UNIQUE (agency_id, id, property_id),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      CONSTRAINT listings_published_at CHECK (status <> 'published' OR published_at IS NOT NULL),
      CONSTRAINT listings_closed_at CHECK ((status = 'closed') = (closed_at IS NOT NULL))
    )
    """,
    """
    CREATE UNIQUE INDEX listings_one_open_per_property
      ON listings (property_id) WHERE status <> 'closed'
    """,
    "CREATE INDEX listings_agency_created_idx ON listings (agency_id, created_at, id)",
    """
    CREATE TABLE listing_photos (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      listing_id uuid NOT NULL,
      position smallint NOT NULL CHECK (position >= 0),
      status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'ready', 'rejected')),
      width integer CHECK (width IS NULL OR width > 0),
      height integer CHECK (height IS NULL OR height > 0),
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, listing_id) REFERENCES listings (agency_id, id),
      CONSTRAINT listing_photos_position_uq UNIQUE (listing_id, position)
        DEFERRABLE INITIALLY DEFERRED,
      CONSTRAINT listing_photos_ready_size
        CHECK (status <> 'ready' OR (width IS NOT NULL AND height IS NOT NULL))
    )
    """,
    """
    CREATE TABLE applications (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies(id),
      listing_id uuid NOT NULL,
      property_id uuid NOT NULL,
      lead_user_id uuid NOT NULL REFERENCES users(id),
      status text NOT NULL DEFAULT 'submitted' CHECK (status IN
        ('submitted', 'under_review', 'approved', 'rejected', 'withdrawn')),
      move_in_date date NOT NULL,
      children_count smallint NOT NULL DEFAULT 0 CHECK (children_count BETWEEN 0 AND 20),
      has_pets boolean NOT NULL DEFAULT false,
      pets_detail text CHECK (pets_detail IS NULL OR char_length(pets_detail) <= 500),
      message text CHECK (message IS NULL OR char_length(message) <= 2000),
      decided_by uuid REFERENCES users(id),
      decided_at timestamptz,
      decision_reason text CHECK (decision_reason IS NULL OR char_length(decision_reason) <= 2000),
      withdrawn_at timestamptz,
      erased_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, listing_id, property_id)
        REFERENCES listings (agency_id, id, property_id),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      CONSTRAINT applications_decided_fields CHECK (
        status NOT IN ('approved', 'rejected')
        OR (decided_at IS NOT NULL AND decided_by IS NOT NULL)
      ),
      CONSTRAINT applications_reject_reason
        CHECK (status <> 'rejected' OR decision_reason IS NOT NULL),
      CONSTRAINT applications_withdrawn_at CHECK (status <> 'withdrawn' OR withdrawn_at IS NOT NULL)
    )
    """,
    """
    CREATE UNIQUE INDEX applications_one_open_per_lead
      ON applications (listing_id, lead_user_id) WHERE status IN ('submitted', 'under_review')
    """,
    "CREATE INDEX applications_agency_created_idx ON applications (agency_id, created_at, id)",
    "CREATE INDEX applications_property_idx ON applications (property_id, status)",
    "CREATE INDEX applications_lead_user_idx ON applications (lead_user_id)",
    """
    CREATE TABLE application_people (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      application_id uuid NOT NULL,
      kind text NOT NULL CHECK (kind IN ('lead', 'joint_applicant', 'occupier')),
      user_id uuid REFERENCES users(id),
      full_name text NOT NULL CHECK (char_length(full_name) <= 200),
      email text CHECK (email IS NULL OR char_length(email) <= 320),
      employment_status text CHECK (employment_status IS NULL OR employment_status IN
        ('employed', 'self_employed', 'student', 'retired', 'unemployed', 'other')),
      annual_income_pence bigint CHECK (annual_income_pence IS NULL OR annual_income_pence >= 0),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, application_id) REFERENCES applications (agency_id, id),
      CONSTRAINT application_people_lead_has_user CHECK (kind <> 'lead' OR user_id IS NOT NULL),
      CONSTRAINT application_people_occupier_no_finances CHECK (
        kind <> 'occupier' OR (employment_status IS NULL AND annual_income_pence IS NULL)
      )
    )
    """,
    """
    CREATE UNIQUE INDEX application_people_one_lead
      ON application_people (application_id) WHERE kind = 'lead'
    """,
    "CREATE INDEX application_people_user_idx ON application_people (agency_id, user_id)",
    "CREATE INDEX application_people_application_idx ON application_people (application_id)",
    """
    CREATE TABLE application_checks (
      agency_id uuid NOT NULL,
      application_person_id uuid NOT NULL,
      check_type_id smallint NOT NULL REFERENCES check_types(id),
      status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'passed', 'failed', 'not_required')),
      checked_by uuid REFERENCES users(id),
      checked_at timestamptz,
      note text CHECK (note IS NULL OR char_length(note) <= 1000),
      follow_up_on date,
      PRIMARY KEY (application_person_id, check_type_id),
      FOREIGN KEY (agency_id, application_person_id)
        REFERENCES application_people (agency_id, id),
      CONSTRAINT application_checks_recorded CHECK (
        status = 'pending' OR (checked_by IS NOT NULL AND checked_at IS NOT NULL)
      )
    )
    """,
    """
    ALTER TABLE tenancies ADD CONSTRAINT tenancies_application_fk
      FOREIGN KEY (agency_id, application_id) REFERENCES applications (agency_id, id)
    """,
    # Lets the owner (and so the SECURITY DEFINER function below) find a listing by slug
    # before any agency scope exists. app_user never gets this policy.
    "CREATE POLICY listings_owner_select ON listings FOR SELECT TO app_migrator USING (true)",
    """
    CREATE FUNCTION published_listing_agency(p_slug text) RETURNS uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        SELECT agency_id FROM listings WHERE slug = p_slug AND status = 'published'
    $fn$
    """,
    "REVOKE ALL ON FUNCTION published_listing_agency(text) FROM PUBLIC",
    "GRANT EXECUTE ON FUNCTION published_listing_agency(text) TO app_user",
]


def _rls(table: str) -> list[str]:
    return [
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
        f"""
        CREATE POLICY agency_isolation ON {table}
          USING (agency_id = {AGENCY}) WITH CHECK (agency_id = {AGENCY})
        """,
        f"GRANT {GRANTS[table]} ON {table} TO app_user",
    ]


def upgrade() -> None:
    for stmt in TABLES:
        op.execute(stmt)
    for table in AGENCY_TABLES:
        for stmt in _rls(table):
            op.execute(stmt)


def downgrade() -> None:
    op.execute("DROP FUNCTION published_listing_agency(text)")
    op.execute("ALTER TABLE tenancies DROP CONSTRAINT tenancies_application_fk")
    for table in reversed(AGENCY_TABLES):
        op.execute(f"REVOKE ALL ON {table} FROM app_user")
        op.execute(f"DROP TABLE {table}")
