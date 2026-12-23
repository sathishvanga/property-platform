import type { BadgeTone } from "@/ui";

export const KIND_LABELS: Record<string, string> = { agency: "Agency", self_managed: "Private landlord" };
/** Colour only supports the words: every state is always shown with its label (spec 13). */
export const STATUS_LABELS: Record<string, [string, BadgeTone]> = { active: ["Active", "green"], suspended: ["Suspended", "red"] };
export const ADVERTISING_LABELS: Record<string, [string, BadgeTone]> = {
  waiting: ["Waiting", "amber"],
  approved: ["Can advertise", "green"],
  refused: ["Refused", "red"],
};

/** Operator activity (spec 9.10): the audit action to its words, in the order of the filter. */
export const ACTION_LABELS: Record<string, string> = {
  "operator.workspace_create": "Agency created",
  "operator.advertising_approve": "Advertising approved",
  "operator.advertising_refuse": "Advertising refused",
  "operator.workspace_suspend": "Workspace suspended",
  "operator.workspace_reinstate": "Workspace reinstated",
  "operator.admin_invite": "Admin invited",
  "marketplace.take_down": "Listing taken down",
  "marketplace.restore": "Listing restored",
  "marketplace.dismiss": "Report dismissed",
  "operator.grant": "Operator added",
  "operator.revoke": "Operator removed",
  "operator.account_lookup": "Account looked up",
  "operator.invite_resend": "Invite resent",
};
/** The workspace page's History rows use the short action names the API stores for a workspace. */
export const HISTORY_ACTION_LABELS: Record<string, string> = {
  "workspace.create": "Agency created",
  "advertising.approve": "Advertising approved",
  "advertising.refuse": "Advertising refused",
  "workspace.suspend": "Workspace suspended",
  "workspace.reinstate": "Workspace reinstated",
  "workspace.admin_invite": "Admin invited",
};

export const REASON_HINT = "At least 10 characters. Do not include personal details.";

/** The API's own rule and words for a reason (spec 8.4), so a slip is caught before sending. */
export function validateReason(reason: string): string | undefined {
  const length = reason.trim().length;
  if (length < 10) return "Give a reason of at least 10 characters";
  if (length > 500) return "Enter up to 500 characters";
  return undefined;
}

/** "Done. 2 emails sent." or "Done. 1 email sent, 1 could not be sent." (spec 9.10) */
export function actionResult(r: { emails_sent: number; emails_failed: number }): string {
  const sent = `${r.emails_sent} ${r.emails_sent === 1 ? "email" : "emails"} sent`;
  return r.emails_failed > 0 ? `Done. ${sent}, ${r.emails_failed} could not be sent.` : `Done. ${sent}.`;
}

export type Counts = { admins: number; staff: number; properties: number; active_tenancies: number; live_listings: number };

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** The five counts, worded for one and for many: `word` is for a sentence ("1 admin",
 * "2 admins"), `label` is the same word under a number on a tile ("1" over "Admin"). */
export const countParts = (w: Counts): { key: string; n: number; word: string; label: string }[] =>
  [
    { key: "admins", n: w.admins, word: w.admins === 1 ? "admin" : "admins" },
    { key: "staff", n: w.staff, word: "staff" },
    { key: "properties", n: w.properties, word: w.properties === 1 ? "property" : "properties" },
    { key: "active_tenancies", n: w.active_tenancies, word: w.active_tenancies === 1 ? "active tenancy" : "active tenancies" },
    { key: "live_listings", n: w.live_listings, word: w.live_listings === 1 ? "live listing" : "live listings" },
  ].map((c) => ({ ...c, label: capital(c.word) }));

/** "1 admin - 2 staff - 14 properties - 9 active tenancies - 0 live listings" (spec 9.10) */
export const countsLine = (w: Counts) => countParts(w).map((c) => `${c.n} ${c.word}`).join(" - ");

export const signInLine = (last: string | null | undefined, format: (iso: string) => string) =>
  last ? `Last team sign-in ${format(last)}` : "No team sign-in yet";
