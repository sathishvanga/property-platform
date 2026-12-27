import type { components } from "@/api/schema";
import type { BadgeTone } from "@/ui";

type AgreementStatus = components["schemas"]["AgreementOut"]["status"];
export type Audience = "staff" | "tenant";

// The blueprint's status names (spec section 3), worded for the agency, landlords and owners.
const STAFF: Record<AgreementStatus, [string, BadgeTone]> = {
  awaiting_agency_upload: ["Awaiting agency upload", "amber"],
  agency_draft_uploaded: ["Agency draft uploaded", "blue"],
  awaiting_tenant_signature: ["Awaiting tenant signature", "amber"],
  signed_document_received: ["Signed document received", "blue"],
  under_agency_review: ["Under agency review", "blue"],
  correction_requested: ["Correction requested", "red"],
  awaiting_other_signature: ["Awaiting other signature", "amber"],
  completed: ["Completed", "green"],
  cancelled: ["Cancelled", "gray"],
};

// What a tenant sees (spec section 10): plain words about their part.
const TENANT: Partial<Record<AgreementStatus, [string, BadgeTone]>> = {
  awaiting_agency_upload: ["Being prepared", "gray"],
  agency_draft_uploaded: ["Being prepared", "gray"],
  awaiting_tenant_signature: ["Ready to sign", "amber"],
  signed_document_received: ["Received", "blue"],
  under_agency_review: ["Under review", "blue"],
  correction_requested: ["Correction needed", "red"],
  awaiting_other_signature: ["Waiting for other signatures", "blue"],
};

export function agreementStatus(status: AgreementStatus, audience: Audience, waitingForLandlord = false, fileRejected = false, readyToRelease = false): [string, BadgeTone] {
  if (audience === "staff" && fileRejected) return ["File rejected", "red"];
  if (audience === "staff" && waitingForLandlord) return ["Waiting for landlord approval", "amber"];
  // Approved, or no approval needed: it only waits for the agency to send it.
  if (audience === "staff" && readyToRelease) return ["Ready to send for signature", "blue"];
  return (audience === "tenant" ? TENANT[status] : undefined) ?? STAFF[status];
}

export const DOCUMENT_TYPE_LABELS: Record<string, string> = {
  tenancy_agreement: "Tenancy agreement",
  addendum: "Addendum",
  other: "Other document",
};

export const SIGNER_STATUS_LABELS: Record<string, [string, BadgeTone]> = {
  awaiting: ["Awaiting signed copy", "amber"],
  received: ["Received", "blue"],
  accepted: ["Accepted", "green"],
  correction_requested: ["Correction requested", "red"],
};

export const PARTY_LABELS: Record<string, string> = { tenant: "Tenant", landlord: "Landlord", other: "Other party" };

export const FILE_KIND_LABELS: Record<string, string> = {
  unsigned: "Agreement",
  signed: "Signed copy",
  executed: "Executed copy",
};

export const EVENT_LABELS: Record<string, string> = {
  upload_unsigned: "Agreement uploaded",
  landlord_approve: "Approved by the landlord",
  release: "Sent for signature",
  download: "Downloaded",
  upload_signed: "Signed copy uploaded",
  start_review: "Review started",
  accept: "Signed copy accepted",
  request_correction: "Correction requested",
  upload_other_signature: "Other signature uploaded",
  upload_executed: "Executed copy uploaded",
  complete: "Marked completed",
  cancel: "Cancelled",
};

/** Why a file cannot be downloaded, or null when it can (spec section 7). */
export function scanText(scan: string, purged: boolean): string | null {
  if (purged) return "Removed under the retention policy";
  if (scan === "pending") return "Checking the file...";
  if (scan === "infected" || scan === "failed") return "This file could not be accepted";
  return null;
}

export function fileSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
