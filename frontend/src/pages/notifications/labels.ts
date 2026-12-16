import type { Delivery } from "./queries";

/** Notification categories a person can switch email off for (spec D9), in display order. */
export const CATEGORIES = [
  { key: "agreements", label: "Agreements", hint: "Approvals, documents to sign, corrections and completed agreements" },
  { key: "messages", label: "Messages", hint: "New messages about your properties and tenancies" },
] as const;

const TYPE_LABELS: Record<string, string> = {
  "agreement.approval_needed": "Agreement approval",
  "agreement.released": "Agreement ready to sign",
  "agreement.signed_received": "Signed copies to review",
  "agreement.correction_requested": "Agreement correction",
  "agreement.completed": "Agreement complete",
  "message.received": "New message",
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
