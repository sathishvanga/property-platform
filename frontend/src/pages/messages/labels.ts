import type { Attachment, DeliveryLine } from "./queries";

export const ACCEPTED_TYPES = ["application/pdf", "image/jpeg", "image/png"];
export const MAX_FILE_BYTES = 10 * 1024 * 1024;
export const MAX_FILES = 5;
export const MAX_SUBJECT = 120;
export const MAX_BODY = 5000;

const DELIVERY: Record<DeliveryLine["status"], string> = {
  in_app_only: "in the app only",
  sent: "emailed",
  failed: "email failed",
  skipped: "not emailed",
  suppressed: "email off",
};

/** "Tenant, Sarah Williams: emailed" (spec D11): role, name and outcome, never an address. */
export function deliveryText(line: DeliveryLine): string {
  return `${line.recipient_role}, ${line.recipient_name}: ${DELIVERY[line.status]}`;
}

/** What people see instead of a download while a file is not clean (spec section 11). */
export function attachmentState(a: Attachment): string | null {
  if (a.display_filename === "") return "File removed under the retention policy";
  if (a.scan_status === "pending") return "Checking file";
  if (a.scan_status !== "clean") return "This file could not be accepted";
  return null;
}

/** Client-side checks before an upload; the server checks again from the bytes. */
export function fileProblem(file: File): string | null {
  if (!ACCEPTED_TYPES.includes(file.type)) return `${file.name}: Attach a PDF, JPEG or PNG file`;
  if (file.size > MAX_FILE_BYTES) return `${file.name}: Each file must be 10 MB or smaller`;
  return null;
}

export function sizeText(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
