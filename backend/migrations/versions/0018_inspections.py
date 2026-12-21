"""inspections: per-property plans, inspections and their timeline, report drafts, immutable
report versions, acknowledgements, follow-up actions and monthly summary runs; inspection
evidence (the subject type, its record column and the photo capture time); the widened counter
and notification checks; the four inspection permissions

The downgrade is for development only: it deletes inspection evidence rows, whose objects stay
in storage until the bucket lifecycle or a manual clean.

Revision ID: 0018
Revises: 0017
"""

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
# Agency-owned tables (Foundation rules): row-level security enabled and forced.
AGENCY_TABLES = (
    "inspection_plans",
    "inspections",
    "inspection_drafts",
    "inspection_reports",
    "inspection_acknowledgements",
    "inspection_follow_ups",
    "inspection_updates",
    "inspection_summary_runs",
)
INSPECTION_PERMISSIONS = (
    "inspections.view",
    "inspections.manage",
    "inspections.request",
    "inspections.respond",
)
# Spec section 5.11. owner_landlord is listed explicitly: migration 0011 copied the agency
# admin's permissions once and does not follow later additions. Applicants get none.
ROLE_GRANTS = {
    "inspections.view": ("agency_admin", "agency_staff", "owner_landlord", "landlord", "tenant"),
    "inspections.manage": ("agency_admin", "agency_staff", "owner_landlord"),
    "inspections.request": ("landlord",),
    "inspections.respond": ("landlord", "tenant"),
}
PERMISSION_ROWS = (
    (
        40,
        "inspections.view",
        "See inspections of your properties, or of your tenancy and the reports shared with you",
    ),
    (
        41,
        "inspections.manage",
        "Act as the managing side for inspections: plans, scheduling, reports, sharing, "
        "follow-ups",
    ),
    (42, "inspections.request", "Request an inspection of a property you are a landlord of"),
    (
        43,
        "inspections.respond",
        "Reply to proposed visits, acknowledge and comment on reports shared with you",
    ),
)
PURPOSES = "'routine', 'check_in', 'check_out', 'other'"
STATUSES = "'requested', 'scheduled', 'completed', 'cancelled', 'missed'"
UPDATE_KINDS = (
    "'requested', 'scheduled', 'rescheduled', 'response', 'declined', 'cancelled', 'missed', "
    "'published', 'shared', 'comment', 'comments_setting', 'follow_up_done', 'issue_created'"
)
EMPTY_CONTENT = """'{"rooms": [], "meters": []}'::jsonb"""
# Spec 5.10: the 0016 and 0017 checks widened.
OLD_KINDS = "'issue', 'complaint'"
NEW_KINDS = "'issue', 'complaint', 'inspection'"
OLD_SUBJECTS = "'issue', 'complaint'"
NEW_SUBJECTS = "'issue', 'complaint', 'inspection'"
OLD_CATEGORIES = "'agreements', 'messages', 'issues', 'complaints'"
NEW_CATEGORIES = "'agreements', 'messages', 'issues', 'complaints', 'inspections'"
OLD_TARGETS = "'agreement', 'conversation', 'issue', 'complaint'"
NEW_TARGETS = (
    "'agreement', 'conversation', 'issue', 'complaint', 'inspection', 'inspection_summary'"
)

# The 0017 evidence guard, restored by the downgrade.
EVIDENCE_GUARD_0017 = """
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
"""
# 0018 adds: the inspection link is set once and the capture time never changes.
EVIDENCE_GUARD_0018 = EVIDENCE_GUARD_0017.replace(
    """         OR (NEW.complaint_update_id IS DISTINCT FROM OLD.complaint_update_id
             AND OLD.complaint_update_id IS NOT NULL) THEN""",
    """         OR (NEW.complaint_update_id IS DISTINCT FROM OLD.complaint_update_id
             AND OLD.complaint_update_id IS NOT NULL)
         OR (NEW.inspection_id IS DISTINCT FROM OLD.inspection_id
             AND OLD.inspection_id IS NOT NULL) THEN""",
).replace(
    """      IF OLD.purged_at IS NOT NULL AND NEW.purged_at""",
    """      IF NEW.captured_at IS DISTINCT FROM OLD.captured_at THEN
        RAISE EXCEPTION 'evidence capture time never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.purged_at IS NOT NULL AND NEW.purged_at""",
)
EVIDENCE_SUBJECT_0017 = """
    ALTER TABLE evidence_files ADD CONSTRAINT evidence_subject CHECK (
      (subject_type = 'issue' OR (issue_id IS NULL AND issue_update_id IS NULL))
      AND (subject_type = 'complaint' OR (complaint_id IS NULL AND complaint_update_id IS NULL))
      AND (issue_update_id IS NULL OR issue_id IS NOT NULL)
      AND (complaint_update_id IS NULL OR complaint_id IS NOT NULL)
    )
"""
EVIDENCE_SUBJECT_0018 = """
    ALTER TABLE evidence_files ADD CONSTRAINT evidence_subject CHECK (
      (subject_type = 'issue' OR (issue_id IS NULL AND issue_update_id IS NULL))
      AND (subject_type = 'complaint' OR (complaint_id IS NULL AND complaint_update_id IS NULL))
      AND (subject_type = 'inspection' OR (inspection_id IS NULL AND captured_at IS NULL))
      AND (issue_update_id IS NULL OR issue_id IS NOT NULL)
      AND (complaint_update_id IS NULL OR complaint_id IS NOT NULL)
    )
"""


def _check(table: str, column: str, values: str) -> list[str]:
    return [
        f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_check",
        f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_check CHECK ({column} IN ({values}))",
    ]


UPGRADE = [
    # --- Plans (spec 5.1): a setting, not a record, so no guard; every change is audited -------
    """
    CREATE TABLE inspection_plans (
      agency_id uuid NOT NULL REFERENCES agencies (id),
      property_id uuid NOT NULL,
      interval_months integer CHECK (interval_months IN (1, 2, 3, 4, 6, 12)),
      starts_on date,
      next_due_on date,
      updated_by uuid NOT NULL REFERENCES users (id),
      updated_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (agency_id, property_id),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      CONSTRAINT inspection_plans_start CHECK ((interval_months IS NULL) = (starts_on IS NULL)),
      CONSTRAINT inspection_plans_due CHECK (interval_months IS NOT NULL OR next_due_on IS NULL)
    )
    """,
    """
    CREATE INDEX inspection_plans_due_idx ON inspection_plans (agency_id, next_due_on)
      WHERE next_due_on IS NOT NULL
    """,
    # --- Inspections (spec 5.2) --------------------------------------------------------------
    f"""
    CREATE TABLE inspections (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      reference_no integer NOT NULL CHECK (reference_no >= 1),
      property_id uuid NOT NULL,
      tenancy_id uuid,
      purpose text NOT NULL CHECK (purpose IN ({PURPOSES})),
      purpose_label text NOT NULL DEFAULT '',
      status text NOT NULL CHECK (status IN ({STATUSES})),
      requested_by uuid REFERENCES users (id),
      preferred_on date,
      request_note text NOT NULL DEFAULT '' CHECK (char_length(request_note) <= 1000),
      planned_on date,
      time_from time,
      time_to time,
      notice_message text NOT NULL DEFAULT '' CHECK (char_length(notice_message) <= 2000),
      scheduled_by uuid REFERENCES users (id),
      tenant_comments_enabled boolean NOT NULL DEFAULT false,
      completed_at timestamptz,
      closed_reason text NOT NULL DEFAULT '' CHECK (char_length(closed_reason) <= 1000),
      last_activity_at timestamptz NOT NULL,
      purged_at timestamptz,
      created_by uuid NOT NULL REFERENCES users (id),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      UNIQUE (agency_id, reference_no),
      FOREIGN KEY (agency_id, property_id) REFERENCES properties (agency_id, id),
      FOREIGN KEY (agency_id, tenancy_id) REFERENCES tenancies (agency_id, id),
      CONSTRAINT inspections_tenancy_purpose CHECK (
        purpose NOT IN ('check_in', 'check_out') OR tenancy_id IS NOT NULL
      ),
      CONSTRAINT inspections_completed CHECK ((status = 'completed') = (completed_at IS NOT NULL)),
      CONSTRAINT inspections_planned CHECK (
        status IN ('requested', 'cancelled') OR planned_on IS NOT NULL
      ),
      CONSTRAINT inspections_window CHECK (
        (time_from IS NULL) = (time_to IS NULL) AND (time_from IS NULL OR time_to > time_from)
      ),
      CONSTRAINT inspections_purpose_label CHECK (
        (purged_at IS NULL AND purpose = 'other' AND char_length(purpose_label) BETWEEN 1 AND 80)
        OR ((purged_at IS NOT NULL OR purpose <> 'other') AND purpose_label = '')
      ),
      CONSTRAINT inspections_text_purge CHECK (
        purged_at IS NULL
        OR (notice_message = '' AND request_note = '' AND closed_reason = ''
            AND purpose_label = '')
      )
    )
    """,
    """
    CREATE UNIQUE INDEX inspections_one_open_move ON inspections (tenancy_id, purpose)
      WHERE purpose IN ('check_in', 'check_out') AND status IN ('requested', 'scheduled')
    """,
    "CREATE INDEX inspections_agency_status_idx ON inspections (agency_id, status, planned_on)",
    "CREATE INDEX inspections_property_idx ON inspections (property_id, planned_on DESC)",
    "CREATE INDEX inspections_tenancy_idx ON inspections (tenancy_id)",
    # The lists and the dashboard, newest activity first, paged by (last_activity_at, id).
    """
    CREATE INDEX inspections_activity_idx
      ON inspections (agency_id, last_activity_at DESC, id DESC)
    """,
    """
    CREATE INDEX inspections_completed_idx ON inspections (completed_at)
      WHERE completed_at IS NOT NULL
    """,
    # --- Drafts (spec 5.4): the managing side's working copy ---------------------------------
    f"""
    CREATE TABLE inspection_drafts (
      agency_id uuid NOT NULL,
      inspection_id uuid NOT NULL,
      revision integer NOT NULL DEFAULT 1 CHECK (revision >= 1),
      conducted_on date,
      attendees text NOT NULL DEFAULT '' CHECK (char_length(attendees) <= 500),
      tenant_present text NOT NULL DEFAULT 'not_recorded'
        CHECK (tenant_present IN ('yes', 'no', 'not_recorded')),
      summary text NOT NULL DEFAULT '' CHECK (char_length(summary) <= 5000),
      content jsonb NOT NULL DEFAULT {EMPTY_CONTENT},
      file_ids uuid[] NOT NULL DEFAULT '{{}}',
      updated_by uuid NOT NULL REFERENCES users (id),
      updated_at timestamptz NOT NULL DEFAULT now(),
      purged_at timestamptz,
      PRIMARY KEY (agency_id, inspection_id),
      FOREIGN KEY (agency_id, inspection_id) REFERENCES inspections (agency_id, id),
      CONSTRAINT inspection_drafts_text_purge CHECK (
        purged_at IS NULL
        OR (attendees = '' AND summary = '' AND content = {EMPTY_CONTENT}
            AND file_ids = '{{}}')
      )
    )
    """,
    "CREATE INDEX inspection_drafts_files_idx ON inspection_drafts USING gin (file_ids)",
    # --- Report versions (spec 5.6): immutable once published --------------------------------
    f"""
    CREATE TABLE inspection_reports (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      inspection_id uuid NOT NULL,
      version_no integer NOT NULL CHECK (version_no >= 1),
      conducted_on date NOT NULL,
      attendees text NOT NULL DEFAULT '' CHECK (char_length(attendees) <= 500),
      tenant_present text NOT NULL CHECK (tenant_present IN ('yes', 'no', 'not_recorded')),
      summary text NOT NULL DEFAULT '' CHECK (char_length(summary) <= 5000),
      content jsonb NOT NULL,
      file_ids uuid[] NOT NULL DEFAULT '{{}}',
      observations_total integer NOT NULL CHECK (observations_total >= 0),
      observations_new integer NOT NULL,
      change_note text NOT NULL DEFAULT '' CHECK (char_length(change_note) <= 1000),
      published_by uuid NOT NULL REFERENCES users (id),
      published_at timestamptz NOT NULL DEFAULT now(),
      shared_with_tenants_at timestamptz,
      shared_by uuid REFERENCES users (id),
      purged_at timestamptz,
      UNIQUE (agency_id, id),
      UNIQUE (inspection_id, version_no),
      UNIQUE (agency_id, inspection_id, version_no),
      FOREIGN KEY (agency_id, inspection_id) REFERENCES inspections (agency_id, id),
      CONSTRAINT inspection_reports_observations CHECK (
        observations_new BETWEEN 0 AND observations_total
      ),
      CONSTRAINT inspection_reports_shared CHECK (
        (shared_with_tenants_at IS NULL) = (shared_by IS NULL)
      ),
      CONSTRAINT inspection_reports_change_note CHECK (
        purged_at IS NOT NULL
        OR (version_no = 1 AND change_note = '')
        OR (version_no >= 2 AND char_length(change_note) >= 1)
      ),
      CONSTRAINT inspection_reports_text_purge CHECK (
        purged_at IS NULL
        OR (attendees = '' AND summary = '' AND change_note = '' AND content = {EMPTY_CONTENT}
            AND file_ids = '{{}}')
      )
    )
    """,
    "CREATE INDEX inspection_reports_files_idx ON inspection_reports USING gin (file_ids)",
    "CREATE INDEX inspection_reports_published_idx ON inspection_reports (published_at)",
    # --- Acknowledgements (spec 5.7): insert only ---------------------------------------------
    """
    CREATE TABLE inspection_acknowledgements (
      agency_id uuid NOT NULL,
      report_id uuid NOT NULL,
      user_id uuid NOT NULL REFERENCES users (id),
      acknowledged_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (agency_id, report_id, user_id),
      FOREIGN KEY (agency_id, report_id) REFERENCES inspection_reports (agency_id, id)
    )
    """,
    # --- Follow-up actions (spec 5.8) ---------------------------------------------------------
    """
    CREATE TABLE inspection_follow_ups (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      inspection_id uuid NOT NULL,
      report_id uuid NOT NULL,
      observation_id uuid NOT NULL,
      status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done')),
      done_note text NOT NULL DEFAULT '' CHECK (char_length(done_note) <= 1000),
      done_by uuid REFERENCES users (id),
      done_at timestamptz,
      issue_id uuid,
      created_at timestamptz NOT NULL DEFAULT now(),
      purged_at timestamptz,
      UNIQUE (agency_id, id),
      UNIQUE (inspection_id, observation_id),
      FOREIGN KEY (agency_id, inspection_id) REFERENCES inspections (agency_id, id),
      FOREIGN KEY (agency_id, report_id) REFERENCES inspection_reports (agency_id, id),
      FOREIGN KEY (agency_id, issue_id) REFERENCES issues (agency_id, id),
      CONSTRAINT inspection_follow_ups_done CHECK (
        (status = 'done') = (done_at IS NOT NULL) AND (status = 'done') = (done_by IS NOT NULL)
      ),
      CONSTRAINT inspection_follow_ups_note CHECK (status = 'done' OR done_note = ''),
      CONSTRAINT inspection_follow_ups_purge CHECK (purged_at IS NULL OR done_note = '')
    )
    """,
    "CREATE INDEX inspection_follow_ups_status_idx ON inspection_follow_ups (agency_id, status)",
    "CREATE INDEX inspection_follow_ups_report_idx ON inspection_follow_ups (report_id)",
    "CREATE INDEX inspection_follow_ups_issue_idx ON inspection_follow_ups (issue_id)",
    # --- The timeline (spec 5.3) --------------------------------------------------------------
    f"""
    CREATE TABLE inspection_updates (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL,
      inspection_id uuid NOT NULL,
      author_user_id uuid NOT NULL REFERENCES users (id),
      kind text NOT NULL CHECK (kind IN ({UPDATE_KINDS})),
      visibility text NOT NULL CHECK (visibility IN ('everyone', 'landlords')),
      planned_on date,
      time_from time,
      time_to time,
      response text CHECK (response IN ('suits', 'another_time')),
      report_version integer CHECK (report_version >= 1),
      comments_enabled boolean,
      follow_up_id uuid,
      issue_id uuid,
      body text NOT NULL DEFAULT '',
      blanked_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, id),
      FOREIGN KEY (agency_id, inspection_id) REFERENCES inspections (agency_id, id),
      FOREIGN KEY (agency_id, follow_up_id) REFERENCES inspection_follow_ups (agency_id, id),
      FOREIGN KEY (agency_id, issue_id) REFERENCES issues (agency_id, id),
      CONSTRAINT inspection_updates_visibility_by_kind CHECK (
        CASE
          WHEN kind IN ('requested', 'declined', 'missed', 'published', 'follow_up_done',
                        'issue_created') THEN visibility = 'landlords'
          WHEN kind IN ('scheduled', 'rescheduled', 'response', 'cancelled', 'shared',
                        'comments_setting') THEN visibility = 'everyone'
          ELSE true
        END
      ),
      CONSTRAINT inspection_updates_visit_fields CHECK (
        (kind IN ('scheduled', 'rescheduled')) = (planned_on IS NOT NULL)
        AND (time_from IS NULL) = (time_to IS NULL)
        AND (time_from IS NULL OR (planned_on IS NOT NULL AND time_to > time_from))
      ),
      CONSTRAINT inspection_updates_response_fields CHECK (
        (kind = 'response') = (response IS NOT NULL)
      ),
      CONSTRAINT inspection_updates_version_fields CHECK (
        CASE
          WHEN kind IN ('published', 'shared') THEN report_version IS NOT NULL
          WHEN kind = 'comment' THEN true
          ELSE report_version IS NULL
        END
      ),
      CONSTRAINT inspection_updates_setting_fields CHECK (
        (kind = 'comments_setting') = (comments_enabled IS NOT NULL)
      ),
      CONSTRAINT inspection_updates_follow_up_fields CHECK (
        (kind IN ('follow_up_done', 'issue_created')) = (follow_up_id IS NOT NULL)
        AND (kind = 'issue_created') = (issue_id IS NOT NULL)
      ),
      CONSTRAINT inspection_updates_body_length CHECK (char_length(body) <= 2000),
      CONSTRAINT inspection_updates_blanked CHECK (blanked_at IS NULL OR body = ''),
      CONSTRAINT inspection_updates_body_required CHECK (
        blanked_at IS NOT NULL
        OR NOT (kind IN ('comment', 'declined', 'missed')
                OR (kind = 'response' AND response = 'another_time'))
        OR char_length(body) >= 1
      ),
      CONSTRAINT inspection_updates_body_allowed CHECK (
        body = ''
        OR kind IN ('comment', 'declined', 'missed', 'cancelled', 'follow_up_done')
        OR (kind = 'response' AND response = 'another_time')
      )
    )
    """,
    """
    CREATE INDEX inspection_updates_inspection_idx
      ON inspection_updates (inspection_id, created_at)
    """,
    "CREATE INDEX inspection_updates_follow_up_idx ON inspection_updates (follow_up_id)",
    # --- Monthly summary runs (spec 5.9; sent by sub-project 8b-2) -----------------------------
    """
    CREATE TABLE inspection_summary_runs (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      period date NOT NULL CHECK (extract(day FROM period) = 1),
      recipients integer NOT NULL CHECK (recipients >= 0),
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, period),
      UNIQUE (agency_id, id)
    )
    """,
    # --- Guards -------------------------------------------------------------------------------
    # Inspections (spec 5.2): purged rows frozen; the status moves only as D3; the visit date,
    # window and message change only while scheduled (or when a request is scheduled), never in
    # a purge update; the cancel or missed reason is written once with that move; the identity
    # never changes.
    """
    CREATE FUNCTION inspections_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    DECLARE
      visit_change boolean := NEW.purged_at IS NULL AND (
        (OLD.status = 'scheduled' AND NEW.status = 'scheduled')
        OR (OLD.status = 'requested' AND NEW.status = 'scheduled'));
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged inspection never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
           (OLD.status = 'requested' AND NEW.status IN ('scheduled', 'cancelled'))
           OR (OLD.status = 'scheduled' AND NEW.status IN ('completed', 'cancelled', 'missed'))
         ) THEN
        RAISE EXCEPTION 'inspection status cannot move from % to %', OLD.status, NEW.status
          USING ERRCODE = 'check_violation';
      END IF;
      IF (NEW.planned_on IS DISTINCT FROM OLD.planned_on
          OR NEW.time_from IS DISTINCT FROM OLD.time_from
          OR NEW.time_to IS DISTINCT FROM OLD.time_to) AND NOT visit_change THEN
        RAISE EXCEPTION 'the visit date changes only while scheduled'
          USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.completed_at IS NOT NULL AND NEW.completed_at IS DISTINCT FROM OLD.completed_at THEN
        RAISE EXCEPTION 'inspection completion is set once' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.reference_no IS DISTINCT FROM OLD.reference_no
         OR NEW.property_id IS DISTINCT FROM OLD.property_id
         OR NEW.tenancy_id IS DISTINCT FROM OLD.tenancy_id
         OR NEW.purpose IS DISTINCT FROM OLD.purpose
         OR NEW.requested_by IS DISTINCT FROM OLD.requested_by
         OR NEW.preferred_on IS DISTINCT FROM OLD.preferred_on
         OR NEW.created_by IS DISTINCT FROM OLD.created_by
         OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'inspection identity is fixed' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.purged_at IS NULL THEN
        IF NEW.request_note IS DISTINCT FROM OLD.request_note
           OR NEW.purpose_label IS DISTINCT FROM OLD.purpose_label THEN
          RAISE EXCEPTION 'inspection text changes only to blank at purge'
            USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.notice_message IS DISTINCT FROM OLD.notice_message AND NOT visit_change THEN
          RAISE EXCEPTION 'the message changes only while scheduled'
            USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.closed_reason IS DISTINCT FROM OLD.closed_reason AND NOT (
             NEW.status IN ('cancelled', 'missed') AND OLD.status IN ('requested', 'scheduled')
           ) THEN
          RAISE EXCEPTION 'the reason is written once, with the cancellation'
            USING ERRCODE = 'check_violation';
        END IF;
      ELSIF NEW.status IS DISTINCT FROM OLD.status
            OR NEW.tenant_comments_enabled IS DISTINCT FROM OLD.tenant_comments_enabled
            OR NEW.scheduled_by IS DISTINCT FROM OLD.scheduled_by THEN
        RAISE EXCEPTION 'a purge changes only the text' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER inspections_guard BEFORE UPDATE ON inspections
      FOR EACH ROW EXECUTE FUNCTION inspections_guard()
    """,
    # Drafts (spec 5.4): frozen once purged.
    """
    CREATE FUNCTION inspection_drafts_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged draft never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.inspection_id IS DISTINCT FROM OLD.inspection_id THEN
        RAISE EXCEPTION 'draft identity is fixed' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER inspection_drafts_guard BEFORE UPDATE ON inspection_drafts
      FOR EACH ROW EXECUTE FUNCTION inspection_drafts_guard()
    """,
    # Report versions (spec 5.6): frozen after insert, except sharing with the tenants (once)
    # and the purge, which blanks the text and content together and is final.
    """
    CREATE FUNCTION inspection_reports_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged report never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.id IS DISTINCT FROM OLD.id
         OR NEW.agency_id IS DISTINCT FROM OLD.agency_id
         OR NEW.inspection_id IS DISTINCT FROM OLD.inspection_id
         OR NEW.version_no IS DISTINCT FROM OLD.version_no
         OR NEW.conducted_on IS DISTINCT FROM OLD.conducted_on
         OR NEW.tenant_present IS DISTINCT FROM OLD.tenant_present
         OR NEW.observations_total IS DISTINCT FROM OLD.observations_total
         OR NEW.observations_new IS DISTINCT FROM OLD.observations_new
         OR NEW.published_by IS DISTINCT FROM OLD.published_by
         OR NEW.published_at IS DISTINCT FROM OLD.published_at THEN
        RAISE EXCEPTION 'a published report version never changes'
          USING ERRCODE = 'check_violation';
      END IF;
      IF (NEW.shared_with_tenants_at IS DISTINCT FROM OLD.shared_with_tenants_at
          OR NEW.shared_by IS DISTINCT FROM OLD.shared_by)
         AND OLD.shared_with_tenants_at IS NOT NULL THEN
        RAISE EXCEPTION 'a report version is shared once' USING ERRCODE = 'check_violation';
      END IF;
      IF (NEW.attendees IS DISTINCT FROM OLD.attendees
          OR NEW.summary IS DISTINCT FROM OLD.summary
          OR NEW.content IS DISTINCT FROM OLD.content
          OR NEW.file_ids IS DISTINCT FROM OLD.file_ids
          OR NEW.change_note IS DISTINCT FROM OLD.change_note) AND NEW.purged_at IS NULL THEN
        RAISE EXCEPTION 'a published report version never changes'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER inspection_reports_guard BEFORE UPDATE ON inspection_reports
      FOR EACH ROW EXECUTE FUNCTION inspection_reports_guard()
    """,
    # Follow-ups (spec 5.8): done is final; who and when, and the issue, are set once; the
    # note is written with the move to done and only blanked by the purge; frozen once purged.
    """
    CREATE FUNCTION inspection_follow_ups_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
    BEGIN
      IF OLD.purged_at IS NOT NULL THEN
        RAISE EXCEPTION 'a purged follow-up never changes' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.status = 'done' AND (NEW.status IS DISTINCT FROM OLD.status
           OR NEW.done_at IS DISTINCT FROM OLD.done_at
           OR NEW.done_by IS DISTINCT FROM OLD.done_by) THEN
        RAISE EXCEPTION 'a done follow-up stays done' USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.issue_id IS NOT NULL AND NEW.issue_id IS DISTINCT FROM OLD.issue_id THEN
        RAISE EXCEPTION 'the follow-up issue is set once' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.done_note IS DISTINCT FROM OLD.done_note
         AND NOT (OLD.status = 'open' AND NEW.status = 'done')
         AND NOT (NEW.purged_at IS NOT NULL AND NEW.done_note = '') THEN
        RAISE EXCEPTION 'the follow-up note is written once' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER inspection_follow_ups_guard BEFORE UPDATE ON inspection_follow_ups
      FOR EACH ROW EXECUTE FUNCTION inspection_follow_ups_guard()
    """,
    # The timeline is a record: the shared 0017 guard (only blanking by retention).
    """
    CREATE TRIGGER inspection_updates_guard BEFORE UPDATE ON inspection_updates
      FOR EACH ROW EXECUTE FUNCTION case_updates_guard()
    """,
    # --- The 0017 tables widened (spec 5.10) ---------------------------------------------------
    *_check("record_counters", "kind", NEW_KINDS),
    *_check("evidence_files", "subject_type", NEW_SUBJECTS),
    "ALTER TABLE evidence_files ADD COLUMN inspection_id uuid",
    "ALTER TABLE evidence_files ADD COLUMN captured_at timestamptz",
    """
    ALTER TABLE evidence_files ADD CONSTRAINT evidence_files_agency_id_inspection_id_fkey
      FOREIGN KEY (agency_id, inspection_id) REFERENCES inspections (agency_id, id)
    """,
    "ALTER TABLE evidence_files DROP CONSTRAINT evidence_subject",
    EVIDENCE_SUBJECT_0018,
    EVIDENCE_GUARD_0018,
    "CREATE INDEX evidence_files_inspection_idx ON evidence_files (inspection_id)",
    "DROP INDEX evidence_files_staged_idx",
    """
    CREATE INDEX evidence_files_staged_idx ON evidence_files (created_at)
      WHERE issue_id IS NULL AND complaint_id IS NULL AND inspection_id IS NULL
    """,
    *_check("notifications", "category", NEW_CATEGORIES),
    *_check("notifications", "target_type", NEW_TARGETS),
    *_check("notification_preferences", "category", NEW_CATEGORIES),
    # --- Security -----------------------------------------------------------------------------
    *(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY" for t in AGENCY_TABLES),
    *(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY" for t in AGENCY_TABLES),
    *(
        f"""
        CREATE POLICY agency_isolation ON {t}
          USING (agency_id = {AGENCY}) WITH CHECK (agency_id = {AGENCY})
        """
        for t in AGENCY_TABLES
    ),
    "GRANT SELECT, INSERT ON inspection_plans TO app_user",
    """
    GRANT UPDATE (interval_months, starts_on, next_due_on, updated_by, updated_at)
      ON inspection_plans TO app_user
    """,
    "GRANT SELECT, INSERT ON inspections TO app_user",
    """
    GRANT UPDATE (status, planned_on, time_from, time_to, notice_message, scheduled_by,
                  tenant_comments_enabled, completed_at, closed_reason, last_activity_at,
                  purpose_label, request_note, purged_at, updated_at)
      ON inspections TO app_user
    """,
    "GRANT SELECT, INSERT ON inspection_drafts TO app_user",
    """
    GRANT UPDATE (revision, conducted_on, attendees, tenant_present, summary, content, file_ids,
                  updated_by, updated_at, purged_at)
      ON inspection_drafts TO app_user
    """,
    "GRANT SELECT, INSERT ON inspection_reports TO app_user",
    """
    GRANT UPDATE (shared_with_tenants_at, shared_by, attendees, summary, content, file_ids,
                  change_note, purged_at)
      ON inspection_reports TO app_user
    """,
    "GRANT SELECT, INSERT ON inspection_acknowledgements TO app_user",
    "GRANT SELECT, INSERT ON inspection_follow_ups TO app_user",
    """
    GRANT UPDATE (status, done_note, done_by, done_at, issue_id, purged_at)
      ON inspection_follow_ups TO app_user
    """,
    "GRANT SELECT, INSERT ON inspection_updates TO app_user",
    "GRANT UPDATE (body, blanked_at) ON inspection_updates TO app_user",
    "GRANT SELECT, INSERT ON inspection_summary_runs TO app_user",
    "GRANT UPDATE (inspection_id) ON evidence_files TO app_user",
    # --- Permissions --------------------------------------------------------------------------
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

# Rows using the new values cannot satisfy the 0017 checks, so they are deleted first
# (row-level security is lifted for that step, as 0017 did: the owner is not a superuser).
DOWNGRADE = [
    f"""
    DELETE FROM role_permissions
      WHERE permission_id IN (SELECT id FROM permissions WHERE key IN {INSPECTION_PERMISSIONS!r})
    """,  # noqa: S608 - constants only, no user input
    f"DELETE FROM permissions WHERE key IN {INSPECTION_PERMISSIONS!r}",  # noqa: S608 - constants
    "ALTER TABLE notifications NO FORCE ROW LEVEL SECURITY",
    f"""
    DELETE FROM notifications
      WHERE category NOT IN ({OLD_CATEGORIES}) OR target_type NOT IN ({OLD_TARGETS})
    """,  # noqa: S608 - constants only, no user input
    "ALTER TABLE notifications FORCE ROW LEVEL SECURITY",
    f"DELETE FROM notification_preferences WHERE category NOT IN ({OLD_CATEGORIES})",  # noqa: S608
    *_check("notification_preferences", "category", OLD_CATEGORIES),
    *_check("notifications", "target_type", OLD_TARGETS),
    *_check("notifications", "category", OLD_CATEGORIES),
    "ALTER TABLE evidence_files NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM evidence_files WHERE subject_type = 'inspection'",
    "ALTER TABLE evidence_files FORCE ROW LEVEL SECURITY",
    "ALTER TABLE record_counters NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM record_counters WHERE kind = 'inspection'",
    "ALTER TABLE record_counters FORCE ROW LEVEL SECURITY",
    "REVOKE UPDATE (inspection_id) ON evidence_files FROM app_user",
    "DROP INDEX evidence_files_staged_idx",
    """
    CREATE INDEX evidence_files_staged_idx ON evidence_files (created_at)
      WHERE issue_id IS NULL AND complaint_id IS NULL
    """,
    "DROP INDEX evidence_files_inspection_idx",
    EVIDENCE_GUARD_0017,
    "ALTER TABLE evidence_files DROP CONSTRAINT evidence_subject",
    EVIDENCE_SUBJECT_0017,
    "ALTER TABLE evidence_files DROP CONSTRAINT evidence_files_agency_id_inspection_id_fkey",
    "ALTER TABLE evidence_files DROP COLUMN captured_at",
    "ALTER TABLE evidence_files DROP COLUMN inspection_id",
    *_check("evidence_files", "subject_type", OLD_SUBJECTS),
    *_check("record_counters", "kind", OLD_KINDS),
    *(f"REVOKE ALL ON {t} FROM app_user" for t in AGENCY_TABLES),
    "DROP TABLE inspection_summary_runs",
    "DROP TABLE inspection_updates",
    "DROP TABLE inspection_follow_ups",
    "DROP TABLE inspection_acknowledgements",
    "DROP TABLE inspection_reports",
    "DROP TABLE inspection_drafts",
    "DROP TABLE inspections",
    "DROP TABLE inspection_plans",
    "DROP FUNCTION inspection_follow_ups_guard()",
    "DROP FUNCTION inspection_reports_guard()",
    "DROP FUNCTION inspection_drafts_guard()",
    "DROP FUNCTION inspections_guard()",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
