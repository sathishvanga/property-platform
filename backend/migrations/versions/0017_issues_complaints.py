"""issues and complaints: per-workspace reference counters, issues and their updates,
complaints and their updates, evidence files, the widened notification categories and targets,
and the seven issue and complaint permissions

Revision ID: 0017
Revises: 0016
"""

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
# Agency-owned tables (Foundation rules): row-level security enabled and forced.
AGENCY_TABLES = (
    "record_counters",
    "issues",
    "issue_updates",
    "complaints",
    "complaint_updates",
    "evidence_files",
)
CASE_PERMISSIONS = (
    "issues.view",
    "issues.report",
    "issues.update",
    "issues.manage",
    "complaints.view",
    "complaints.raise",
    "complaints.manage",
)
# Spec section 5.8. owner_landlord is listed explicitly: migration 0011 copied the agency admin's
# permissions once and does not follow later additions. Applicants get none (spec D1).
ROLE_GRANTS = {
    "issues.view": ("agency_admin", "agency_staff", "owner_landlord", "landlord", "tenant"),
    "issues.report": ("tenant",),
    "issues.update": ("agency_admin", "agency_staff", "owner_landlord", "landlord"),
    "issues.manage": ("agency_admin", "agency_staff", "owner_landlord"),
    "complaints.view": ("agency_admin", "agency_staff", "owner_landlord", "landlord", "tenant"),
    "complaints.raise": ("tenant",),
    "complaints.manage": ("agency_admin", "agency_staff", "owner_landlord"),
}
PERMISSION_ROWS = (
    (33, "issues.view", "See issues on your tenancy or your properties"),
    (34, "issues.report", "Report an issue on your own active tenancy"),
    (35, "issues.update", "Add updates, change status and priority on issues you can see"),
    (
        36,
        "issues.manage",
        "Act as the managing side for every issue in the workspace: record issues, "
        "assign handlers",
    ),
    (
        37,
        "complaints.view",
        "See complaints you raised, or summaries of complaints about your properties",
    ),
    (38, "complaints.raise", "Raise a complaint on your own active tenancy"),
    (
        39,
        "complaints.manage",
        "Handle every complaint in the workspace: record, respond, internal notes, assign, "
        "escalate, close",
    ),
)
ISSUE_STATUSES = (
    "'submitted', 'under_review', 'action_being_arranged', 'in_progress', "
    "'awaiting_completion', 'resolved', 'reopened'"
)
ISSUE_CATEGORIES = (
    "'plumbing', 'heating', 'electrical', 'gas', 'appliances', 'damp_mould', "
    "'doors_windows_locks', 'roof_structure', 'pests', 'outside', 'other'"
)
PRIORITIES = "'low', 'normal', 'high', 'urgent'"
COMPLAINT_STATUSES = "'submitted', 'acknowledged', 'under_investigation', 'escalated', 'closed'"
COMPLAINT_CATEGORIES = (
    "'service', 'repairs_handling', 'communication', 'staff_conduct', 'fees_charges', "
    "'deposit', 'other'"
)
OUTCOMES = "'upheld', 'partly_upheld', 'not_upheld', 'withdrawn'"
# Spec 5.7: the 0016 checks widened.
OLD_CATEGORIES = "'agreements', 'messages'"
NEW_CATEGORIES = "'agreements', 'messages', 'issues', 'complaints'"
OLD_TARGETS = "'agreement', 'conversation'"
NEW_TARGETS = "'agreement', 'conversation', 'issue', 'complaint'"


def _text_purge(table: str) -> str:
    return f"""
      CONSTRAINT {table}_text_purge CHECK (
        (purged_at IS NULL AND char_length(title) BETWEEN 1 AND 120
          AND char_length(description) BETWEEN 1 AND 5000)
        OR (purged_at IS NOT NULL AND title = '' AND description = '')
      )"""


def _body_rules(table: str, required: str) -> str:
    """Body length, blanking, and the kinds whose body is required (when not blanked)."""
    return f"""
      CONSTRAINT {table}_body_length CHECK (char_length(body) <= 5000),
      CONSTRAINT {table}_blanked CHECK (blanked_at IS NULL OR body = ''),
      CONSTRAINT {table}_body_required CHECK (
        blanked_at IS NOT NULL OR NOT ({required}) OR char_length(body) >= 1
      )"""


# A comment, a resolution and a reopening need a note (spec 5.3).
ISSUE_UPDATE_BODY = _body_rules(
    "issue_updates",
    "kind = 'comment' OR (kind = 'status_change' AND to_status IN ('resolved', 'reopened'))",
)
# Responses, comments, internal notes, the final response and an escalation reason (spec 5.5).
COMPLAINT_UPDATE_BODY = _body_rules(
    "complaint_updates",
    "kind IN ('response', 'comment', 'internal_note', 'closed') "
    "OR (kind = 'status_change' AND to_status = 'escalated')",
)

UPGRADE = [
    # --- Reference counters (spec 5.1) -----------------------------------------------------------
    """
    CREATE TABLE record_counters (
      agency_id uuid NOT NULL REFERENCES agencies (id),
      kind text NOT NULL CHECK (kind IN ('issue', 'complaint')),
      last_value integer NOT NULL CHECK (last_value >= 1),
      PRIMARY KEY (agency_id, kind)
    )
    """,
    # --- Issues (spec 5.2) ---------------------------------------------------------------------
    f"""
    CREATE TABLE issues (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      reference_no integer NOT NULL CHECK (reference_no >= 1),
      property_id uuid NOT NULL,
      tenancy_id uuid,
      category text NOT NULL CHECK (category IN ({ISSUE_CATEGORIES})),
      title text NOT NULL,
      description text NOT NULL,
      status text NOT NULL DEFAULT 'submitted' CHECK (status IN ({ISSUE_STATUSES})),
      priority text NOT NULL DEFAULT 'normal' CHECK (priority IN ({PRIORITIES})),
      handler_user_id uuid REFERENCES users (id),
      reported_by uuid NOT NULL REFERENCES users (id),
      first_response_at timestamptz,
      resolved_at timestamptz,
      last_activity_at timestamptz NOT NULL,
      purged_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      UNIQUE (agency_id, reference_no),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      {_text_purge("issues")},
      CONSTRAINT issues_resolved_at CHECK ((status = 'resolved') = (resolved_at IS NOT NULL))
    )
    """,
    "CREATE INDEX issues_agency_status_idx ON issues (agency_id, status, priority)",
    "CREATE INDEX issues_property_idx ON issues (property_id, created_at DESC)",
    "CREATE INDEX issues_tenancy_idx ON issues (tenancy_id)",
    """
    CREATE INDEX issues_open_handler_idx ON issues (handler_user_id)
      WHERE status <> 'resolved'
    """,
    f"""
    CREATE TABLE issue_updates (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      issue_id uuid NOT NULL,
      author_user_id uuid NOT NULL REFERENCES users (id),
      kind text NOT NULL CHECK (
        kind IN ('reported', 'comment', 'status_change', 'priority_change', 'handler_change')
      ),
      from_status text CHECK (from_status IN ({ISSUE_STATUSES})),
      to_status text CHECK (to_status IN ({ISSUE_STATUSES})),
      priority text CHECK (priority IN ({PRIORITIES})),
      handler_user_id uuid REFERENCES users (id),
      body text NOT NULL DEFAULT '',
      blanked_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, issue_id) REFERENCES issues (agency_id, id),
      CONSTRAINT issue_updates_status_fields CHECK (
        CASE kind
          WHEN 'reported' THEN from_status IS NULL AND to_status = 'submitted'
          WHEN 'status_change' THEN from_status IS NOT NULL AND to_status IS NOT NULL
          ELSE from_status IS NULL AND to_status IS NULL
        END
      ),
      CONSTRAINT issue_updates_priority_fields CHECK (
        (kind = 'priority_change') = (priority IS NOT NULL)
      ),
      CONSTRAINT issue_updates_handler_fields CHECK (
        kind = 'handler_change' OR handler_user_id IS NULL
      ),
      CONSTRAINT issue_updates_reported_body CHECK (kind <> 'reported' OR body = ''),
      {ISSUE_UPDATE_BODY}
    )
    """,
    "CREATE INDEX issue_updates_issue_idx ON issue_updates (issue_id, created_at)",
    # --- Complaints (spec 5.4) -----------------------------------------------------------------
    f"""
    CREATE TABLE complaints (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      reference_no integer NOT NULL CHECK (reference_no >= 1),
      property_id uuid NOT NULL,
      tenancy_id uuid NOT NULL,
      complainant_user_id uuid NOT NULL REFERENCES users (id),
      recorded_by uuid NOT NULL REFERENCES users (id),
      received_on date NOT NULL,
      category text NOT NULL CHECK (category IN ({COMPLAINT_CATEGORIES})),
      title text NOT NULL,
      description text NOT NULL,
      status text NOT NULL DEFAULT 'submitted' CHECK (status IN ({COMPLAINT_STATUSES})),
      handler_user_id uuid REFERENCES users (id),
      response_due_on date,
      escalated_at timestamptz,
      outcome text CHECK (outcome IN ({OUTCOMES})),
      closed_at timestamptz,
      last_activity_at timestamptz NOT NULL,
      purged_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      UNIQUE (agency_id, reference_no),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      {_text_purge("complaints")},
      CONSTRAINT complaints_closed CHECK (
        (status = 'closed') = (closed_at IS NOT NULL)
        AND (status = 'closed') = (outcome IS NOT NULL)
      ),
      CONSTRAINT complaints_escalated CHECK (status <> 'escalated' OR escalated_at IS NOT NULL)
    )
    """,
    "CREATE INDEX complaints_agency_status_idx ON complaints (agency_id, status)",
    "CREATE INDEX complaints_property_idx ON complaints (property_id)",
    "CREATE INDEX complaints_complainant_idx ON complaints (complainant_user_id)",
    """
    CREATE INDEX complaints_open_due_idx ON complaints (response_due_on)
      WHERE status <> 'closed'
    """,
    f"""
    CREATE TABLE complaint_updates (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      complaint_id uuid NOT NULL,
      author_user_id uuid NOT NULL REFERENCES users (id),
      kind text NOT NULL CHECK (
        kind IN ('submitted', 'response', 'comment', 'internal_note', 'status_change',
                 'handler_change', 'deadline_change', 'closed')
      ),
      visibility text NOT NULL CHECK (visibility IN ('shared', 'internal')),
      from_status text CHECK (from_status IN ({COMPLAINT_STATUSES})),
      to_status text CHECK (to_status IN ({COMPLAINT_STATUSES})),
      response_due_on date,
      outcome text CHECK (outcome IN ({OUTCOMES})),
      handler_user_id uuid REFERENCES users (id),
      body text NOT NULL DEFAULT '',
      blanked_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, complaint_id) REFERENCES complaints (agency_id, id),
      CONSTRAINT complaint_updates_visibility_by_kind CHECK (
        (visibility = 'internal') = (kind IN ('internal_note', 'handler_change'))
      ),
      CONSTRAINT complaint_updates_status_fields CHECK (
        CASE kind
          WHEN 'submitted' THEN from_status IS NULL AND to_status = 'submitted'
          WHEN 'status_change' THEN from_status IS NOT NULL AND to_status IS NOT NULL
          WHEN 'closed' THEN from_status IS NOT NULL AND to_status = 'closed'
          ELSE from_status IS NULL AND to_status IS NULL
        END
      ),
      CONSTRAINT complaint_updates_outcome_fields CHECK ((kind = 'closed') = (outcome IS NOT NULL)),
      CONSTRAINT complaint_updates_deadline_fields CHECK (
        kind = 'deadline_change' OR response_due_on IS NULL
      ),
      CONSTRAINT complaint_updates_handler_fields CHECK (
        kind = 'handler_change' OR handler_user_id IS NULL
      ),
      CONSTRAINT complaint_updates_submitted_body CHECK (kind <> 'submitted' OR body = ''),
      {COMPLAINT_UPDATE_BODY}
    )
    """,
    "CREATE INDEX complaint_updates_complaint_idx ON complaint_updates (complaint_id, created_at)",
    # --- Evidence files (spec 5.6) -------------------------------------------------------------
    """
    CREATE TABLE evidence_files (
      id uuid PRIMARY KEY,
      agency_id uuid NOT NULL,
      subject_type text NOT NULL CHECK (subject_type IN ('issue', 'complaint')),
      property_id uuid NOT NULL,
      tenancy_id uuid,
      issue_id uuid,
      complaint_id uuid,
      issue_update_id uuid,
      complaint_update_id uuid,
      uploaded_by uuid NOT NULL REFERENCES users (id),
      object_key text NOT NULL UNIQUE,
      thumb_key text UNIQUE,
      display_filename text NOT NULL CHECK (char_length(display_filename) <= 200),
      content_type text NOT NULL
        CHECK (content_type IN ('application/pdf', 'image/jpeg', 'image/png')),
      size_bytes bigint NOT NULL CHECK (size_bytes BETWEEN 1 AND 10485760),
      width integer CHECK (width >= 1),
      height integer CHECK (height >= 1),
      sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
      scan_status text NOT NULL DEFAULT 'pending'
        CHECK (scan_status IN ('pending', 'clean', 'infected', 'failed')),
      purged_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      FOREIGN KEY (agency_id, issue_id) REFERENCES issues (agency_id, id),
      FOREIGN KEY (agency_id, complaint_id) REFERENCES complaints (agency_id, id),
      FOREIGN KEY (agency_id, issue_update_id) REFERENCES issue_updates (agency_id, id),
      FOREIGN KEY (agency_id, complaint_update_id) REFERENCES complaint_updates (agency_id, id),
      CONSTRAINT evidence_subject CHECK (
        (subject_type = 'issue' OR (issue_id IS NULL AND issue_update_id IS NULL))
        AND (subject_type = 'complaint' OR (complaint_id IS NULL AND complaint_update_id IS NULL))
        AND (issue_update_id IS NULL OR issue_id IS NOT NULL)
        AND (complaint_update_id IS NULL OR complaint_id IS NOT NULL)
      )
    )
    """,
    "CREATE INDEX evidence_files_issue_idx ON evidence_files (issue_id)",
    "CREATE INDEX evidence_files_complaint_idx ON evidence_files (complaint_id)",
    """
    CREATE INDEX evidence_files_staged_idx ON evidence_files (created_at)
      WHERE issue_id IS NULL AND complaint_id IS NULL
    """,
    # --- Guards --------------------------------------------------------------------------------
    # Issues (spec 5.2): text only blanked at purge, the purge final, never back to submitted,
    # reopened only from resolved, and the identity columns never change.
    """
    CREATE FUNCTION issues_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL AND NEW.purged_at IS DISTINCT FROM OLD.purged_at THEN
        RAISE EXCEPTION 'issue purge is final' USING ERRCODE = 'check_violation';
      END IF;
      IF (NEW.title IS DISTINCT FROM OLD.title OR NEW.description IS DISTINCT FROM OLD.description)
         AND (NEW.title <> '' OR NEW.description <> '' OR NEW.purged_at IS NULL) THEN
        RAISE EXCEPTION 'issue text changes only to blank at purge'
          USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.status IS DISTINCT FROM OLD.status AND NEW.status = 'submitted' THEN
        RAISE EXCEPTION 'an issue never returns to submitted' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.status IS DISTINCT FROM OLD.status AND NEW.status = 'reopened'
         AND OLD.status <> 'resolved' THEN
        RAISE EXCEPTION 'only a resolved issue can be reopened' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.reference_no IS DISTINCT FROM OLD.reference_no
         OR NEW.property_id IS DISTINCT FROM OLD.property_id
         OR NEW.tenancy_id IS DISTINCT FROM OLD.tenancy_id
         OR NEW.reported_by IS DISTINCT FROM OLD.reported_by
         OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'issue identity is fixed' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER issues_guard BEFORE UPDATE ON issues
      FOR EACH ROW EXECUTE FUNCTION issues_guard()
    """,
    # Complaints (spec 5.4): text only blanked at purge, the purge final, a closed complaint
    # frozen, and the escalation time set once.
    """
    CREATE FUNCTION complaints_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL AND NEW.purged_at IS DISTINCT FROM OLD.purged_at THEN
        RAISE EXCEPTION 'complaint purge is final' USING ERRCODE = 'check_violation';
      END IF;
      IF (NEW.title IS DISTINCT FROM OLD.title OR NEW.description IS DISTINCT FROM OLD.description)
         AND (NEW.title <> '' OR NEW.description <> '' OR NEW.purged_at IS NULL) THEN
        RAISE EXCEPTION 'complaint text changes only to blank at purge'
          USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.status = 'closed' AND (
           NEW.status IS DISTINCT FROM OLD.status
           OR NEW.outcome IS DISTINCT FROM OLD.outcome
           OR NEW.closed_at IS DISTINCT FROM OLD.closed_at
           OR NEW.handler_user_id IS DISTINCT FROM OLD.handler_user_id
           OR NEW.response_due_on IS DISTINCT FROM OLD.response_due_on) THEN
        RAISE EXCEPTION 'a closed complaint cannot change' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.escalated_at IS NOT NULL AND NEW.escalated_at IS DISTINCT FROM OLD.escalated_at THEN
        RAISE EXCEPTION 'complaint escalation is set once' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER complaints_guard BEFORE UPDATE ON complaints
      FOR EACH ROW EXECUTE FUNCTION complaints_guard()
    """,
    # Updates are a record (spec D21): the only change is blanking by retention.
    """
    CREATE FUNCTION case_updates_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NEW.blanked_at IS NULL OR NEW.body <> ''
         OR (OLD.blanked_at IS NOT NULL AND NEW.blanked_at IS DISTINCT FROM OLD.blanked_at) THEN
        RAISE EXCEPTION 'updates can only be blanked' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER issue_updates_guard BEFORE UPDATE ON issue_updates
      FOR EACH ROW EXECUTE FUNCTION case_updates_guard()
    """,
    """
    CREATE TRIGGER complaint_updates_guard BEFORE UPDATE ON complaint_updates
      FOR EACH ROW EXECUTE FUNCTION case_updates_guard()
    """,
    # Evidence (spec 5.6): the scan result final once it leaves pending, each link set once, and
    # the display name changes only to '' with the purge, which is final.
    """
    CREATE FUNCTION evidence_files_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NEW.scan_status IS DISTINCT FROM OLD.scan_status AND OLD.scan_status <> 'pending' THEN
        RAISE EXCEPTION 'evidence scan result is final' USING ERRCODE = 'check_violation';
      END IF;
      IF (NEW.issue_id IS DISTINCT FROM OLD.issue_id AND OLD.issue_id IS NOT NULL)
         OR (NEW.complaint_id IS DISTINCT FROM OLD.complaint_id AND OLD.complaint_id IS NOT NULL)
         OR (NEW.issue_update_id IS DISTINCT FROM OLD.issue_update_id
             AND OLD.issue_update_id IS NOT NULL)
         OR (NEW.complaint_update_id IS DISTINCT FROM OLD.complaint_update_id
             AND OLD.complaint_update_id IS NOT NULL) THEN
        RAISE EXCEPTION 'evidence links are set once' USING ERRCODE = 'check_violation';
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
    """,
    """
    CREATE TRIGGER evidence_files_guard BEFORE UPDATE ON evidence_files
      FOR EACH ROW EXECUTE FUNCTION evidence_files_guard()
    """,
    # --- Notifications (spec 5.7): the new categories and target types ---------------------------
    "ALTER TABLE notifications DROP CONSTRAINT notifications_category_check",
    f"""
    ALTER TABLE notifications ADD CONSTRAINT notifications_category_check
      CHECK (category IN ({NEW_CATEGORIES}))
    """,
    "ALTER TABLE notifications DROP CONSTRAINT notifications_target_type_check",
    f"""
    ALTER TABLE notifications ADD CONSTRAINT notifications_target_type_check
      CHECK (target_type IN ({NEW_TARGETS}))
    """,
    "ALTER TABLE notification_preferences DROP CONSTRAINT notification_preferences_category_check",
    f"""
    ALTER TABLE notification_preferences ADD CONSTRAINT notification_preferences_category_check
      CHECK (category IN ({NEW_CATEGORIES}))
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
    "GRANT SELECT, INSERT ON record_counters TO app_user",
    "GRANT UPDATE (last_value) ON record_counters TO app_user",
    "GRANT SELECT, INSERT ON issues TO app_user",
    """
    GRANT UPDATE (status, priority, handler_user_id, first_response_at, resolved_at,
                  last_activity_at, title, description, purged_at, updated_at)
      ON issues TO app_user
    """,
    "GRANT SELECT, INSERT ON issue_updates TO app_user",
    "GRANT UPDATE (body, blanked_at) ON issue_updates TO app_user",
    "GRANT SELECT, INSERT ON complaints TO app_user",
    """
    GRANT UPDATE (status, handler_user_id, response_due_on, escalated_at, outcome, closed_at,
                  last_activity_at, title, description, purged_at, updated_at)
      ON complaints TO app_user
    """,
    "GRANT SELECT, INSERT ON complaint_updates TO app_user",
    "GRANT UPDATE (body, blanked_at) ON complaint_updates TO app_user",
    "GRANT SELECT, INSERT ON evidence_files TO app_user",
    """
    GRANT UPDATE (issue_id, complaint_id, issue_update_id, complaint_update_id, scan_status,
                  display_filename, purged_at)
      ON evidence_files TO app_user
    """,
    # --- Permissions ---------------------------------------------------------------------------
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

# Rows using the new categories or targets cannot satisfy the 0016 checks, so they are deleted
# first (row-level security is lifted for that step, as 0016 did: the owner is not a superuser).
DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {CASE_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {CASE_PERMISSIONS!r}",  # noqa: S608 - constants
    "ALTER TABLE notifications NO FORCE ROW LEVEL SECURITY",
    f"""
    DELETE FROM notifications
      WHERE category NOT IN ({OLD_CATEGORIES}) OR target_type NOT IN ({OLD_TARGETS})
    """,  # noqa: S608 - constants only, no user input
    "ALTER TABLE notifications FORCE ROW LEVEL SECURITY",
    f"DELETE FROM notification_preferences WHERE category NOT IN ({OLD_CATEGORIES})",  # noqa: S608
    "ALTER TABLE notification_preferences DROP CONSTRAINT notification_preferences_category_check",
    f"""
    ALTER TABLE notification_preferences ADD CONSTRAINT notification_preferences_category_check
      CHECK (category IN ({OLD_CATEGORIES}))
    """,
    "ALTER TABLE notifications DROP CONSTRAINT notifications_target_type_check",
    f"""
    ALTER TABLE notifications ADD CONSTRAINT notifications_target_type_check
      CHECK (target_type IN ({OLD_TARGETS}))
    """,
    "ALTER TABLE notifications DROP CONSTRAINT notifications_category_check",
    f"""
    ALTER TABLE notifications ADD CONSTRAINT notifications_category_check
      CHECK (category IN ({OLD_CATEGORIES}))
    """,
    *(f"REVOKE ALL ON {t} FROM app_user" for t in AGENCY_TABLES),
    "DROP TABLE evidence_files",
    "DROP TABLE complaint_updates",
    "DROP TABLE complaints",
    "DROP TABLE issue_updates",
    "DROP TABLE issues",
    "DROP TABLE record_counters",
    "DROP FUNCTION evidence_files_guard()",
    "DROP FUNCTION case_updates_guard()",
    "DROP FUNCTION complaints_guard()",
    "DROP FUNCTION issues_guard()",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
