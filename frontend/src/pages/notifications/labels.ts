import type { Delivery } from "./queries";

/** Notification categories a person can switch email off for (spec D9), in display order. */
export const CATEGORIES = [
  { key: "lettings", label: "Applications and viewings", hint: "New applications and viewing requests, viewing times, decisions and a tenancy starting" },
  { key: "agreements", label: "Agreements", hint: "Approvals, documents to sign, corrections and completed agreements" },
  { key: "messages", label: "Messages", hint: "New messages about your properties and tenancies" },
  { key: "issues", label: "Issues", hint: "New issues, updates, status changes and issues assigned to you" },
  { key: "complaints", label: "Complaints", hint: "New complaints, responses, outcomes and complaints assigned to you" },
  { key: "inspections", label: "Inspections", hint: "Proposed visits, replies, reports and comments on inspections" },
  { key: "rent", label: "Rent", hint: "Reminders before and after rent is due" },
  { key: "tenancy", label: "Tenancy renewals and move-out", hint: "Fixed terms ending soon, notices and deposit returns" },
] as const;

const TYPE_LABELS: Record<string, string> = {
  "application.received": "New application",
  "application.ready": "Application ready to decide",
  "application.approved": "Application approved",
  "application.unsuccessful": "Application decided",
  "viewing.requested": "Viewing requested",
  "viewing.scheduled": "Viewing booked",
  "viewing.cancelled": "Viewing cancelled",
  "agreement.approval_needed": "Agreement approval",
  "agreement.released": "Agreement ready to sign",
  "agreement.signed_received": "Signed copies to review",
  "agreement.correction_requested": "Agreement correction",
  "agreement.completed": "Agreement complete",
  "message.received": "New message",
  "issue.reported": "New issue",
  "issue.status_changed": "Issue status changed",
  "issue.updated": "Issue update",
  "issue.assigned": "Issue assigned to you",
  "complaint.submitted": "New complaint",
  "complaint.updated": "Complaint update",
  "complaint.comment": "Tenant added to a complaint",
  "complaint.assigned": "Complaint assigned to you",
  "complaint.internal_note": "Internal note on a complaint",
  "complaint.closed": "Complaint closed",
  "inspection.requested": "Inspection requested",
  "inspection.proposed": "Inspection visit proposed",
  "inspection.rescheduled": "Inspection visit moved",
  "inspection.cancelled": "Inspection cancelled",
  "inspection.reply": "Reply about an inspection",
  "inspection.missed": "Inspection did not go ahead",
  "inspection.report_published": "Inspection report published",
  "inspection.report_shared": "Inspection report shared",
  "inspection.comment": "Comment on an inspection",
  "inspection.acknowledged": "Inspection report acknowledged",
  "rent.due_soon": "Rent due soon",
  "rent.unpaid": "Rent payment not recorded",
  "rent.arrears": "Late rent",
  "tenancy.started": "Tenancy started",
  "tenancy.last_day_changed": "Last day changed",
  "tenancy.renewal_due": "Fixed term ending soon",
  "tenancy.renewal_due_tenant": "Your fixed term ends soon",
  "tenancy.notice_recorded": "Notice recorded",
  "tenancy.notice_withdrawn": "Notice withdrawn",
  "tenancy.deposit_returned": "Deposit return recorded",
};

export function typeLabel(type: string): string {
  return TYPE_LABELS[type] ?? "Notification";
}

const STATUS_LABELS: Record<Delivery["status"], string> = {
  sent: "Emailed",
  failed: "Email failed",
  skipped: "Not emailed",
  suppressed: "Email off",
};

export function deliveryLabel(status: Delivery["status"]): string {
  return STATUS_LABELS[status];
}
