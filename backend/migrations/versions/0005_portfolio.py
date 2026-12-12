"""portfolio: properties, property landlords, tenancies, tenancy tenants

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
POSTCODE_RE = "^[A-Z]{1,2}[0-9][A-Z0-9]? [0-9][A-Z]{2}$"
# Search text for the trigram index; repository queries must use the identical expression.
SEARCH_EXPR = (
    "(coalesce(reference, '') || ' ' || address_line1 || ' ' || coalesce(address_line2, '') "
    "|| ' ' || town || ' ' || postcode)"
)
AGENCY_TABLES = ["properties", "property_landlords", "tenancies", "tenancy_tenants"]
GRANTS = {
    "properties": "SELECT, INSERT, UPDATE",
    "property_landlords": "SELECT, INSERT, UPDATE, DELETE",
    "tenancies": "SELECT, INSERT, UPDATE",
    "tenancy_tenants": "SELECT, INSERT, UPDATE, DELETE",
}

TABLES = [
    f"""
    CREATE TABLE properties (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies(id),
      reference text CHECK (reference IS NULL OR char_length(reference) BETWEEN 1 AND 50),
      address_line1 text NOT NULL CHECK (char_length(address_line1) BETWEEN 1 AND 200),
      address_line2 text CHECK (address_line2 IS NULL OR char_length(address_line2) <= 200),
      town text NOT NULL CHECK (char_length(town) BETWEEN 1 AND 100),
      postcode text NOT NULL CHECK (postcode ~ '{POSTCODE_RE}'),
      jurisdiction text NOT NULL
        CHECK (jurisdiction IN ('england', 'wales', 'scotland', 'northern_ireland')),
      property_type text NOT NULL CHECK (property_type IN
        ('flat', 'house', 'maisonette', 'bungalow', 'studio', 'room', 'other')),
      bedrooms smallint NOT NULL CHECK (bedrooms BETWEEN 0 AND 20),
      bathrooms smallint NOT NULL CHECK (bathrooms BETWEEN 0 AND 20),
      furnishing text NOT NULL
        CHECK (furnishing IN ('furnished', 'part_furnished', 'unfurnished')),
      approval_authority text NOT NULL DEFAULT 'landlord'
        CHECK (approval_authority IN ('landlord', 'agency')),
      archived_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id)
    )
    """,
    "CREATE INDEX properties_agency_created_idx ON properties (agency_id, created_at, id)",
    f"CREATE INDEX properties_search_idx ON properties USING gin ({SEARCH_EXPR} gin_trgm_ops)",
    """
    CREATE TABLE property_landlords (
      agency_id uuid NOT NULL,
      property_id uuid NOT NULL,
      user_id uuid NOT NULL REFERENCES users(id),
      is_primary boolean NOT NULL DEFAULT false,
      added_by uuid REFERENCES users(id),
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (property_id, user_id),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id)
    )
    """,
    """
    CREATE UNIQUE INDEX property_landlords_one_primary
      ON property_landlords (property_id) WHERE is_primary
    """,
    "CREATE INDEX property_landlords_user_idx ON property_landlords (agency_id, user_id)",
    """
    CREATE TABLE tenancies (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies(id),
      property_id uuid NOT NULL,
      application_id uuid,
      status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'active', 'ended')),
      start_date date NOT NULL,
      end_date date,
      rent_pence bigint NOT NULL CHECK (rent_pence > 0),
      rent_frequency text NOT NULL CHECK (rent_frequency IN ('monthly', 'weekly')),
      notice_period_days smallint NOT NULL DEFAULT 30
        CHECK (notice_period_days BETWEEN 0 AND 365),
      ended_on date,
      end_reason text CHECK (end_reason IS NULL OR end_reason IN
        ('notice_given', 'fixed_term_ended', 'surrender', 'eviction', 'created_in_error',
         'other')),
      activated_at timestamptz,
      activated_by uuid REFERENCES users(id),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      CONSTRAINT tenancies_end_after_start CHECK (end_date IS NULL OR end_date > start_date),
      CONSTRAINT tenancies_ended_on_after_start
        CHECK (ended_on IS NULL OR ended_on >= start_date),
      CONSTRAINT tenancies_ended_fields
        CHECK ((status = 'ended') = (ended_on IS NOT NULL AND end_reason IS NOT NULL)),
      CONSTRAINT tenancies_activation_fields
        CHECK (status = 'draft' OR activated_at IS NOT NULL),
      CONSTRAINT tenancies_no_overlap EXCLUDE USING gist (
        property_id WITH =,
        daterange(start_date, coalesce(end_date, 'infinity'::date), '[]') WITH &&
      ) WHERE (status = 'active')
    )
    """,
    "CREATE INDEX tenancies_agency_created_idx ON tenancies (agency_id, created_at, id)",
    "CREATE INDEX tenancies_property_idx ON tenancies (property_id, status)",
    """
    CREATE UNIQUE INDEX tenancies_one_per_application
      ON tenancies (application_id) WHERE application_id IS NOT NULL
    """,
    """
    CREATE TABLE tenancy_tenants (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      tenancy_id uuid NOT NULL,
      user_id uuid REFERENCES users(id),
      invite_full_name text
        CHECK (invite_full_name IS NULL OR char_length(invite_full_name) <= 200),
      invite_email text CHECK (invite_email IS NULL OR char_length(invite_email) <= 320),
      is_lead boolean NOT NULL DEFAULT false,
      created_at timestamptz NOT NULL DEFAULT now(),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      CONSTRAINT tenancy_tenants_user_or_invite CHECK (
        (user_id IS NOT NULL AND invite_full_name IS NULL AND invite_email IS NULL)
        OR (user_id IS NULL AND invite_full_name IS NOT NULL AND invite_email IS NOT NULL)
      )
    )
    """,
    """
    CREATE UNIQUE INDEX tenancy_tenants_user_uq
      ON tenancy_tenants (tenancy_id, user_id) WHERE user_id IS NOT NULL
    """,
    """
    CREATE UNIQUE INDEX tenancy_tenants_invite_uq
      ON tenancy_tenants (tenancy_id, lower(invite_email)) WHERE invite_email IS NOT NULL
    """,
    "CREATE UNIQUE INDEX tenancy_tenants_one_lead ON tenancy_tenants (tenancy_id) WHERE is_lead",
    "CREATE INDEX tenancy_tenants_user_idx ON tenancy_tenants (agency_id, user_id)",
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
    for table in reversed(AGENCY_TABLES):
        op.execute(f"REVOKE ALL ON {table} FROM app_user")
        op.execute(f"DROP TABLE {table}")
