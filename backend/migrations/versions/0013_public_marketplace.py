"""public marketplace: public copy of listings, postcode reference data, moderation, reports,
platform operators and the listing deposit

Revision ID: 0013
Revises: 0012
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

REASONS = "('scam', 'discriminatory', 'misleading', 'already_let', 'offensive', 'other')"
OPERATOR_PERMISSIONS = (
    "marketplace.reports.view",
    "marketplace.listings.view",
    "marketplace.listings.moderate",
)
OUTWARD = "[A-Z]{1,2}[0-9][A-Z0-9]?"

UPGRADE = [
    """
    ALTER TABLE listings ADD COLUMN deposit_pence bigint
      CONSTRAINT listings_deposit_not_negative CHECK (deposit_pence IS NULL OR deposit_pence >= 0)
    """,
    # Reference data from the ONS Postcode Directory (import-postcodes). No personal data and
    # no row-level security: every role may read it, only the owner writes it.
    f"""
    CREATE TABLE postcode_sectors (
      sector text PRIMARY KEY CHECK (sector ~ '^{OUTWARD} [0-9]$'),
      district text NOT NULL CHECK (district ~ '^{OUTWARD}$'),
      town text NOT NULL CHECK (char_length(town) BETWEEN 1 AND 100),
      lat double precision NOT NULL CHECK (lat BETWEEN -90 AND 90),
      lng double precision NOT NULL CHECK (lng BETWEEN -180 AND 180)
    )
    """,
    "CREATE INDEX postcode_sectors_district_idx ON postcode_sectors (district)",
    "CREATE INDEX postcode_sectors_town_idx ON postcode_sectors (lower(town))",
    f"""
    CREATE TABLE postcodes (
      postcode text PRIMARY KEY CHECK (postcode ~ '^{OUTWARD} [0-9][A-Z]{{2}}$'),
      sector text NOT NULL REFERENCES postcode_sectors (sector),
      lat double precision NOT NULL CHECK (lat BETWEEN -90 AND 90),
      lng double precision NOT NULL CHECK (lng BETWEEN -180 AND 180)
    )
    """,
    "CREATE INDEX postcodes_sector_idx ON postcodes (sector)",
    # The public copy: one row per published listing (hidden rows stay, flagged). Public
    # fields only; agency_id and listing_id are for the sync and are never exposed.
    f"""
    CREATE TABLE marketplace_listings (
      listing_id uuid PRIMARY KEY REFERENCES listings (id),
      slug text NOT NULL UNIQUE CHECK (slug ~ '^[A-Za-z0-9]{{12}}$'),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      headline text NOT NULL,
      description text NOT NULL,
      area_label text NOT NULL,
      postcode_district text NOT NULL,
      postcode_sector text NOT NULL,
      sector_lat double precision,
      sector_lng double precision,
      town text NOT NULL,
      property_type text NOT NULL,
      bedrooms smallint NOT NULL,
      bathrooms smallint NOT NULL,
      furnishing text NOT NULL,
      rent_pence bigint NOT NULL,
      rent_frequency text NOT NULL CHECK (rent_frequency IN ('monthly', 'weekly')),
      rent_pcm_pence bigint NOT NULL,
      deposit_pence bigint,
      available_from date NOT NULL,
      accepting_applications boolean NOT NULL,
      published_at timestamptz NOT NULL,
      advertiser_label text NOT NULL,
      photos jsonb NOT NULL DEFAULT '[]'::jsonb,
      hidden_at timestamptz,
      hidden_reason text CHECK (hidden_reason IS NULL OR hidden_reason IN {REASONS}),
      updated_at timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT marketplace_position_pair CHECK ((sector_lat IS NULL) = (sector_lng IS NULL)),
      CONSTRAINT marketplace_hidden_pair CHECK ((hidden_at IS NULL) = (hidden_reason IS NULL))
    )
    """,
    "CREATE INDEX marketplace_agency_idx ON marketplace_listings (agency_id)",
    "CREATE INDEX marketplace_town_idx ON marketplace_listings (lower(town))",
    "CREATE INDEX marketplace_district_idx ON marketplace_listings (postcode_district)",
    """
    CREATE INDEX marketplace_live_newest_idx ON marketplace_listings (published_at DESC, listing_id)
      WHERE hidden_at IS NULL
    """,
    # Take-downs. One open record per listing; a restore closes it (kept for review).
    f"""
    CREATE TABLE listing_moderation (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      listing_id uuid NOT NULL REFERENCES listings (id),
      slug text NOT NULL,
      agency_id uuid NOT NULL REFERENCES agencies (id),
      hidden_at timestamptz NOT NULL DEFAULT now(),
      reason text NOT NULL CHECK (reason IN {REASONS}),
      note text NOT NULL CHECK (char_length(note) BETWEEN 1 AND 1000),
      operator_user_id uuid NOT NULL REFERENCES users (id),
      restored_at timestamptz,
      restored_by uuid REFERENCES users (id),
      restore_note text
        CHECK (restore_note IS NULL OR char_length(restore_note) BETWEEN 1 AND 1000),
      CONSTRAINT listing_moderation_restored CHECK (
        (restored_at IS NULL) = (restored_by IS NULL)
        AND (restored_at IS NULL) = (restore_note IS NULL)
      )
    )
    """,
    """
    CREATE UNIQUE INDEX listing_moderation_one_open
      ON listing_moderation (listing_id) WHERE restored_at IS NULL
    """,
    "CREATE INDEX listing_moderation_slug_idx ON listing_moderation (slug)",
    f"""
    CREATE TABLE listing_reports (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      listing_id uuid NOT NULL REFERENCES listings (id),
      listing_slug text NOT NULL,
      reason text NOT NULL CHECK (reason IN {REASONS}),
      note text CHECK (note IS NULL OR char_length(note) <= 1000),
      contact_email text CHECK (contact_email IS NULL OR char_length(contact_email) <= 320),
      ip_hash text,
      created_at timestamptz NOT NULL DEFAULT now(),
      resolved_at timestamptz,
      resolution text CHECK (resolution IS NULL OR resolution IN ('taken_down', 'dismissed')),
      CONSTRAINT listing_reports_resolved CHECK ((resolved_at IS NULL) = (resolution IS NULL))
    )
    """,
    """
    CREATE INDEX listing_reports_open_idx ON listing_reports (listing_id, created_at)
      WHERE resolved_at IS NULL
    """,
    "CREATE INDEX listing_reports_dedupe_idx ON listing_reports (listing_id, ip_hash, created_at)",
    "CREATE INDEX listing_reports_slug_idx ON listing_reports (listing_slug)",
    """
    CREATE TABLE platform_operators (
      user_id uuid PRIMARY KEY REFERENCES users (id),
      created_at timestamptz NOT NULL DEFAULT now(),
      created_by text NOT NULL CHECK (char_length(created_by) BETWEEN 1 AND 200)
    )
    """,
    "GRANT SELECT ON postcode_sectors, postcodes, platform_operators TO app_user",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON marketplace_listings TO app_user",
    "GRANT SELECT, INSERT, UPDATE ON listing_moderation TO app_user",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON listing_reports TO app_user",
    # The operator role: held through platform_operators, never through a membership.
    "INSERT INTO roles (id, key, name) VALUES (7, 'platform_operator', 'Platform operator')",
    """
    INSERT INTO permissions (id, key, description) VALUES
      (21, 'marketplace.reports.view', 'View reports about marketplace listings'),
      (22, 'marketplace.listings.view', 'Look up marketplace listings (public fields only)'),
      (23, 'marketplace.listings.moderate', 'Take down and restore marketplace listings')
    """,
    f"""
    INSERT INTO role_permissions (role_id, permission_id)
      SELECT 7, p.id FROM permissions p WHERE p.key IN {OPERATOR_PERMISSIONS!r}
    """,  # noqa: S608 - constants only, no user input
    """
    CREATE FUNCTION memberships_no_platform_role() RETURNS trigger
      LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $fn$
    BEGIN
      IF NEW.role_id = (SELECT id FROM roles WHERE key = 'platform_operator') THEN
        RAISE EXCEPTION 'platform_operator is held through platform_operators only'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER memberships_no_platform_role BEFORE INSERT OR UPDATE OF role_id ON memberships
      FOR EACH ROW EXECUTE FUNCTION memberships_no_platform_role()
    """,
    # A listing taken down by an operator stops resolving for the single-listing public route
    # and for apply links (the same 404 as a closed listing; existing applications untouched).
    """
    CREATE OR REPLACE FUNCTION published_listing_agency(p_slug text) RETURNS uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        SELECT l.agency_id FROM listings l
        WHERE l.slug = p_slug AND l.status = 'published'
          AND NOT EXISTS (
            SELECT 1 FROM listing_moderation m
            WHERE m.listing_id = l.id AND m.restored_at IS NULL
          )
    $fn$
    """,
]

DOWNGRADE = [
    """
    CREATE OR REPLACE FUNCTION published_listing_agency(p_slug text) RETURNS uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        SELECT agency_id FROM listings WHERE slug = p_slug AND status = 'published'
    $fn$
    """,
    "DROP TRIGGER memberships_no_platform_role ON memberships",
    "DROP FUNCTION memberships_no_platform_role()",
    "DELETE FROM role_permissions WHERE role_id = 7",
    f"DELETE FROM permissions WHERE key IN {OPERATOR_PERMISSIONS!r}",  # noqa: S608 - constants
    "DELETE FROM roles WHERE key = 'platform_operator'",
    "REVOKE ALL ON platform_operators, listing_reports, listing_moderation FROM app_user",
    "REVOKE ALL ON marketplace_listings, postcodes, postcode_sectors FROM app_user",
    "DROP TABLE platform_operators",
    "DROP TABLE listing_reports",
    "DROP TABLE listing_moderation",
    "DROP TABLE marketplace_listings",
    "DROP TABLE postcodes",
    "DROP TABLE postcode_sectors",
    "ALTER TABLE listings DROP COLUMN deposit_pence",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
