"""self-managed workspaces: agency kind, owner and public label; owner_landlord role

Revision ID: 0011
Revises: 0010
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
USER = "nullif(current_setting('app.user_id', true), '')::uuid"
# The permissions agency_admin holds that the owner of a self-managed workspace does not get:
# no staff management (co-owners are added from a property's landlords) and no delegation of
# decisions (the landlord always decides in their own workspace).
OWNER_EXCLUDED = ("staff.view", "staff.invite", "staff.remove", "properties.set_approval")

UPGRADE = [
    """
    ALTER TABLE agencies ADD COLUMN kind text NOT NULL DEFAULT 'agency'
      CHECK (kind IN ('agency', 'self_managed'))
    """,
    "ALTER TABLE agencies ADD COLUMN owner_user_id uuid REFERENCES users (id)",
    "ALTER TABLE agencies ADD COLUMN public_label text",
    # agencies has FORCE ROW LEVEL SECURITY and no UPDATE policy for the owner, so on RDS
    # (owner is neither superuser nor BYPASSRLS) the backfill would match no rows. Lift it.
    "ALTER TABLE agencies NO FORCE ROW LEVEL SECURITY",
    "UPDATE agencies SET public_label = coalesce(nullif(left(btrim(name), 80), ''), 'Agency')",
    # Names outside 1..120 characters (possible only in old data) are repaired, then constrained.
    "UPDATE agencies SET name = coalesce(nullif(left(btrim(name), 120), ''), 'Agency')",
    "ALTER TABLE agencies FORCE ROW LEVEL SECURITY",
    """
    ALTER TABLE agencies ADD CONSTRAINT agencies_name_length
      CHECK (char_length(name) BETWEEN 1 AND 120)
    """,
    "ALTER TABLE agencies ALTER COLUMN public_label SET NOT NULL",
    """
    ALTER TABLE agencies ADD CONSTRAINT agencies_public_label_length
      CHECK (char_length(public_label) BETWEEN 1 AND 80)
    """,
    """
    ALTER TABLE agencies ADD CONSTRAINT agencies_owner_kind
      CHECK ((kind = 'self_managed') = (owner_user_id IS NOT NULL))
    """,
    """
    CREATE UNIQUE INDEX agencies_one_self_managed_per_owner
      ON agencies (owner_user_id) WHERE kind = 'self_managed'
    """,
    "INSERT INTO roles (id, key, name) VALUES (6, 'owner_landlord', 'Owner landlord')",
    """
    INSERT INTO permissions (id, key, description)
      VALUES (18, 'workspace.manage', 'Edit the name and public label of own workspace')
    """,
    f"""
    INSERT INTO role_permissions (role_id, permission_id)
      SELECT (SELECT id FROM roles WHERE key = 'owner_landlord'), rp.permission_id
      FROM role_permissions rp
      JOIN roles r ON r.id = rp.role_id
      JOIN permissions p ON p.id = rp.permission_id
      WHERE r.key = 'agency_admin' AND p.key NOT IN {OWNER_EXCLUDED!r}
      UNION
      SELECT (SELECT id FROM roles WHERE key = 'owner_landlord'),
             (SELECT id FROM permissions WHERE key = 'workspace.manage')
    """,  # noqa: S608 - constants only, no user input
    # In a self-managed workspace the landlord always decides. Read as the invoker: app_user
    # sees the agency it is scoped to, which is the only agency it can write properties for.
    """
    CREATE FUNCTION properties_self_managed_authority() RETURNS trigger
      LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $fn$
    BEGIN
      IF NEW.approval_authority <> 'landlord' AND (
        SELECT kind FROM agencies WHERE id = NEW.agency_id
      ) IS DISTINCT FROM 'agency' THEN
        RAISE EXCEPTION 'approval authority must be landlord in a self-managed workspace'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER properties_self_managed_authority
      BEFORE INSERT OR UPDATE OF approval_authority, agency_id ON properties
      FOR EACH ROW EXECUTE FUNCTION properties_self_managed_authority()
    """,
    # owner_landlord exists only in the owner's own self-managed workspace (insert only:
    # memberships_immutable_keys already freezes agency_id, user_id and role_id). If the agency row
    # is not visible to the writer, the check fails (closed).
    """
    CREATE FUNCTION memberships_owner_landlord_rule() RETURNS trigger
      LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $fn$
    BEGIN
      IF NEW.role_id = (SELECT id FROM roles WHERE key = 'owner_landlord') AND NOT EXISTS (
        SELECT 1 FROM agencies a
        WHERE a.id = NEW.agency_id AND a.kind = 'self_managed' AND a.owner_user_id = NEW.user_id
      ) THEN
        RAISE EXCEPTION 'owner_landlord is only for the owner of a self-managed workspace'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER memberships_owner_landlord_rule BEFORE INSERT ON memberships
      FOR EACH ROW EXECUTE FUNCTION memberships_owner_landlord_rule()
    """,
    # Lets the owner (and so the SECURITY DEFINER function below) insert the first membership
    # of a new workspace before any agency scope exists. app_user never gets this policy.
    """
    CREATE POLICY memberships_owner_insert ON memberships FOR INSERT TO app_migrator
      WITH CHECK (true)
    """,
    # app_user cannot insert agencies. This creates the workspace and its active owner
    # membership in the caller's transaction, only for the user the transaction is scoped to.
    # A second workspace for the same owner raises P0001 'workspace_exists'.
    f"""
    CREATE FUNCTION create_self_managed_workspace(p_owner uuid, p_name text, p_label text)
      RETURNS TABLE (agency_id uuid, membership_id uuid)
      LANGUAGE plpgsql VOLATILE SECURITY DEFINER
      SET search_path = pg_catalog, public, pg_temp AS $fn$
    DECLARE
      v_slug text;
      v_agency uuid;
      v_membership uuid;
      v_constraint text;
    BEGIN
      IF p_owner IS NULL OR p_owner IS DISTINCT FROM {USER} THEN
        RAISE EXCEPTION 'a workspace can only be created for the scoped user'
          USING ERRCODE = 'insufficient_privilege';
      END IF;
      IF char_length(btrim(coalesce(p_name, ''))) NOT BETWEEN 1 AND 120 THEN
        RAISE EXCEPTION 'workspace name must be 1 to 120 characters'
          USING ERRCODE = 'check_violation';
      END IF;
      -- Random, so a public listing never shows a slug made from a person's name.
      LOOP
        v_slug := 'landlord-' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 12);
        EXIT WHEN NOT EXISTS (SELECT 1 FROM agencies a WHERE a.slug = v_slug);
      END LOOP;
      IF EXISTS (
        SELECT 1 FROM agencies a WHERE a.kind = 'self_managed' AND a.owner_user_id = p_owner
      ) THEN
        RAISE EXCEPTION 'workspace_exists' USING ERRCODE = 'P0001';
      END IF;
      BEGIN
        INSERT INTO agencies (name, slug, kind, owner_user_id, public_label)
          VALUES (btrim(p_name), v_slug, 'self_managed', p_owner, btrim(p_label))
          RETURNING id INTO v_agency;
      EXCEPTION WHEN unique_violation THEN
        -- Lost a race for the one-per-owner index; a slug clash is re-raised as it is.
        GET STACKED DIAGNOSTICS v_constraint = CONSTRAINT_NAME;
        IF v_constraint = 'agencies_one_self_managed_per_owner' THEN
          RAISE EXCEPTION 'workspace_exists' USING ERRCODE = 'P0001';
        END IF;
        RAISE;
      END;
      INSERT INTO memberships (agency_id, user_id, role_id, status)
        VALUES (v_agency, p_owner, (SELECT id FROM roles WHERE key = 'owner_landlord'), 'active')
        RETURNING id INTO v_membership;
      RETURN QUERY SELECT v_agency, v_membership;
    END
    $fn$
    """,  # noqa: S608 - constants only, no user input
    "REVOKE ALL ON FUNCTION create_self_managed_workspace(uuid, text, text) FROM PUBLIC",
    "GRANT EXECUTE ON FUNCTION create_self_managed_workspace(uuid, text, text) TO app_user",
    # The owner edits their workspace's name and public label; agency rows stay read-only.
    "GRANT UPDATE (name, public_label) ON agencies TO app_user",
    f"""
    CREATE POLICY agencies_self_managed_update ON agencies FOR UPDATE TO app_user
      USING (id = {AGENCY} AND kind = 'self_managed' AND owner_user_id = {USER})
      WITH CHECK (id = {AGENCY} AND kind = 'self_managed' AND owner_user_id = {USER})
    """,
]

DOWNGRADE = [
    "DROP POLICY agencies_self_managed_update ON agencies",
    "REVOKE UPDATE (name, public_label) ON agencies FROM app_user",
    "DROP FUNCTION create_self_managed_workspace(uuid, text, text)",
    "DROP POLICY memberships_owner_insert ON memberships",
    "DROP TRIGGER memberships_owner_landlord_rule ON memberships",
    "DROP FUNCTION memberships_owner_landlord_rule()",
    "DROP TRIGGER properties_self_managed_authority ON properties",
    "DROP FUNCTION properties_self_managed_authority()",
    # owner_landlord memberships cannot outlive their role. memberships has FORCE ROW LEVEL
    # SECURITY, which also binds the table owner (RDS), so lift it for this delete.
    "ALTER TABLE memberships NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM memberships WHERE role_id = (SELECT id FROM roles WHERE key = 'owner_landlord')",
    "ALTER TABLE memberships FORCE ROW LEVEL SECURITY",
    """
    DELETE FROM role_permissions
      WHERE role_id = (SELECT id FROM roles WHERE key = 'owner_landlord')
         OR permission_id = (SELECT id FROM permissions WHERE key = 'workspace.manage')
    """,
    "DELETE FROM permissions WHERE key = 'workspace.manage'",
    "DELETE FROM roles WHERE key = 'owner_landlord'",
    # Workspaces stay as ordinary agencies (their properties and people are kept).
    "DROP INDEX agencies_one_self_managed_per_owner",
    "ALTER TABLE agencies DROP CONSTRAINT agencies_owner_kind",
    "ALTER TABLE agencies DROP CONSTRAINT agencies_name_length",
    "ALTER TABLE agencies DROP CONSTRAINT agencies_public_label_length",
    "ALTER TABLE agencies DROP COLUMN public_label",
    "ALTER TABLE agencies DROP COLUMN owner_user_id",
    "ALTER TABLE agencies DROP COLUMN kind",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
