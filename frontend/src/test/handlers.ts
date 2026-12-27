import { http, HttpResponse } from "msw";
import { moveOutFixture, workspaceFixture } from "./fixtures";

export const handlers = [
  http.get("*/api/v1/auth/me", () =>
    HttpResponse.json({ type: "session-expired", title: "Your session has expired", status: 401 }, { status: 401 }),
  ),
  http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: [], next_cursor: null })),
  http.get("*/api/v1/listings", () => HttpResponse.json({ items: [], next_cursor: null })),
  http.get("*/api/v1/applications", () => HttpResponse.json({ items: [], next_cursor: null })),
  // Viewings (5b): the agency sidebar badge and the property card ask on every agency screen.
  http.get("*/api/v1/viewings", () => HttpResponse.json({ items: [], next_cursor: null })),
  http.get("*/api/v1/viewings/summary", () => HttpResponse.json({ awaiting_time: 0, outcome_needed: 0 })),
  http.get("*/api/v1/apply/:slug", () => HttpResponse.json({ own_listing: false })),
  http.get("*/api/v1/home/tasks", () => HttpResponse.json({ items: [], more: 0 })),
  // Agreements (sub-project 4): Home asks for the action-needed list and, for managers, the counts;
  // a tenancy without an agreement answers 404, which hides the agreement card.
  http.get("*/api/v1/agreements", () => HttpResponse.json({ items: [], next_cursor: null })),
  http.get("*/api/v1/agreements/summary", () =>
    HttpResponse.json({
      awaiting_upload: 0,
      awaiting_approval: 0,
      ready_to_release: 0,
      awaiting_signature: 0,
      ready_for_review: 0,
      under_review: 0,
      awaiting_other_signature: 0,
    }),
  ),
  http.get("*/api/v1/tenancies/:tenancyId/agreement", () =>
    HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }),
  ),
  // Notifications (7a): the header bell asks on every signed-in screen, the profile page shows the settings.
  http.get("*/api/v1/notifications/summary", () => HttpResponse.json({ unread: 0, unread_messages: 0 })),
  http.get("*/api/v1/me/notification-preferences", () =>
    HttpResponse.json({
      categories: [
        { category: "agreements", email_enabled: true },
        { category: "messages", email_enabled: true },
        { category: "issues", email_enabled: true },
        { category: "complaints", email_enabled: true },
        { category: "inspections", email_enabled: true },
      ],
    }),
  ),
  http.get("*/api/v1/me/notification-deliveries", () => HttpResponse.json({ items: [], next_cursor: null })),
  // Messages (7a): tenancy, property and My tenancy pages show a Messages card.
  http.get("*/api/v1/conversations", () => HttpResponse.json({ items: [], next_cursor: null })),
  // Issues and complaints (8a): Home cards and the tenancy, property and My tenancy Issues cards.
  http.get("*/api/v1/issues", () => HttpResponse.json({ items: [], next_cursor: null })),
  http.get("*/api/v1/issues/summary", () => HttpResponse.json({ open_by_status: {}, open_by_priority: {}, unassigned: 0 })),
  http.get("*/api/v1/complaints", () => HttpResponse.json({ items: [], next_cursor: null })),
  http.get("*/api/v1/complaints/summary", () => HttpResponse.json({ open: 0, overdue: 0, escalated: 0 })),
  // Inspections (8b): the list, Home cards and the property, tenancy and My tenancy cards.
  http.get("*/api/v1/activity", () => HttpResponse.json({ items: [], next_cursor: null })),
  http.get("*/api/v1/inspections", () => HttpResponse.json({ items: [], next_cursor: null })),
  http.get("*/api/v1/inspections/summary", () =>
    HttpResponse.json({ upcoming: 0, overdue: 0, awaiting_report: 0, requests: 0, awaiting_acknowledgement: null, replies_outstanding: null }),
  ),
  http.get("*/api/v1/properties/:propertyId/inspection-plan", ({ params }) =>
    HttpResponse.json({ property_id: params.propertyId, interval_months: null, starts_on: null, next_due_on: null, overdue: false }),
  ),
  http.get("*/api/v1/inspections/due-properties", () => HttpResponse.json({ items: [], next_cursor: null })),
  http.get("*/api/v1/inspections/last-message", () => HttpResponse.json({ notice_message: "" })),
  http.get("*/api/v1/inspections/:inspectionId/reports", () => HttpResponse.json([])),
  http.get("*/api/v1/inspections/:inspectionId/follow-ups", () => HttpResponse.json([])),
  http.get("*/api/v1/inspection-follow-ups", () => HttpResponse.json({ items: [], next_cursor: null })),
  // Rent (6a): Home, the tenancy and My tenancy cards, the rent page and the /rent list.
  http.get("*/api/v1/tenancies/:tenancyId/rent", ({ params }) =>
    HttpResponse.json({
      tenancy_id: params.tenancyId, tenancy_status: "active", tracked: false, purged: false, rent_pence: 185000,
      rent_frequency: "monthly", first_due_on: null, opening: null, balance_pence: null, arrears_pence: null,
      next_due_on: null, next_due_pence: null, today: "2027-03-10", can_set_up: false, can_change_setup: false, can_record: false,
      reminders_paused: null, reminders_pause_note: null, can_pause: false,
    }),
  ),
  http.get("*/api/v1/tenancies/:tenancyId/rent/entries", () => HttpResponse.json({ items: [], next_cursor: null })),
  // Deposits (6c): not recorded and read-only unless a test says otherwise.
  http.get("*/api/v1/tenancies/:tenancyId/deposit", ({ params }) =>
    HttpResponse.json({
      tenancy_id: params.tenancyId, tenancy_status: "active", recorded: false, purged: false, amount_pence: null,
      received_on: null, held_by: null, scheme_name: "", reference: "", protected_on: null, information_given_on: null, note: "",
      unprotected_notice: false, updated_by: null, updated_at: null, today: "2027-03-10",
      earliest_received_on: "2026-01-01", files: [], can_record: false, can_edit: false, can_add_files: false,
    }),
  ),
  // Renewals and move-out (9): no last day, nothing recorded; reminders on at 60 days.
  http.get("*/api/v1/tenancies/:tenancyId/move-out", ({ params }) =>
    HttpResponse.json(moveOutFixture({ tenancy_id: String(params.tenancyId), can_record_notice: false })),
  ),
  http.get("*/api/v1/renewal-settings", () => HttpResponse.json({ enabled: true, lead_days: 60, updated_at: null })),
  http.get("*/api/v1/rent", () => HttpResponse.json({ items: [], next_cursor: null })),
  // Rent reminders (6b): off with the default timings.
  http.get("*/api/v1/rent/reminder-settings", () =>
    HttpResponse.json({ enabled: false, before_days: 3, after_days: 3, final_days: 14, enabled_on: null }),
  ),
  http.get("*/api/v1/rent/summary", () =>
    HttpResponse.json({ month_start: "2027-03-01", expected_pence: 0, received_pence: 0, outstanding_pence: 0, tracked: 0, untracked: 0 }),
  ),
  // Onboarding (sub-project 12): the Home card is hidden once dismissed, so pages that do not
  // care about it need no handler of their own. A test that cares overrides these.
  http.get("*/api/v1/workspaces/current/getting-started", () => HttpResponse.json({ dismissed: true, steps: [] })),
  http.get("*/api/v1/workspaces/current", () => HttpResponse.json(workspaceFixture())),
  // S-F3: landlords' property pages ask who can access the property; 404 means the card stays hidden.
  http.get("*/api/v1/properties/:propertyId/access", () =>
    HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }),
  ),
];
