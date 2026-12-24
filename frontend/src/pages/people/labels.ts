import { formatDate } from "@/lib/format";
import type { BadgeTone } from "@/ui";

export type PeopleState = "not_invited" | "invited" | "invite_expired" | "active" | "removed";
export type PeopleGroup = "team" | "landlords" | "tenants";

export const GROUPS: { key: PeopleGroup; label: string }[] = [
  { key: "team", label: "Team" },
  { key: "landlords", label: "Landlords" },
  { key: "tenants", label: "Tenants" },
];

export const STATE_LABELS: Record<PeopleState, string> = {
  not_invited: "Not invited",
  invited: "Invited",
  invite_expired: "Invite expired",
  active: "Active",
  removed: "Access removed",
};

/** Colour only supports the words: every state is always shown with its label (spec 13). */
export const STATE_TONES: Record<PeopleState, BadgeTone> = {
  not_invited: "gray",
  invited: "amber",
  invite_expired: "red",
  active: "green",
  removed: "gray",
};

/** The State filter. "All" leaves out people whose access was removed (spec 9.4). */
export const STATE_FILTER = [{ value: "", label: "All" }, ...Object.entries(STATE_LABELS).map(([value, label]) => ({ value, label }))];

type Dated = { state: string; invited_at?: string | null; invite_expires_at?: string | null; since: string };

/** The one line of dates under a person's name (spec 9.4). */
export function dateLine(row: Dated): string {
  switch (row.state) {
    case "invited":
      return `Invited ${formatDate(row.invited_at ?? row.since)} - expires ${formatDate(row.invite_expires_at ?? row.since)}`;
    case "invite_expired":
      return `Invite expired ${formatDate(row.invite_expires_at ?? row.since)}`;
    case "not_invited":
      return `Added ${formatDate(row.since)} - not invited`;
    case "removed":
      return `Access removed ${formatDate(row.since)}`;
    default:
      return `Active since ${formatDate(row.since)}`;
  }
}

/** What a landlord or a tenant is linked to; nothing for the team. */
export function countLine(group: PeopleGroup, row: { properties: number; tenancies: number }): string | null {
  if (group === "landlords") {
    if (row.properties === 0) return "No properties yet";
    return `${row.properties} ${row.properties === 1 ? "property" : "properties"}`;
  }
  if (group === "tenants") return `${row.tenancies} ${row.tenancies === 1 ? "tenancy" : "tenancies"}`;
  return null;
}

/** The roles a person can be invited to from People, each with the words shown under it (spec 9.4). */
export const INVITE_ROLES = [
  {
    role: "agency_admin",
    title: "Admin",
    help: "Can do everything, including inviting and removing team members and changing agency settings.",
  },
  {
    role: "agency_staff",
    title: "Staff",
    help: "Manages properties, tenancies, listings, repairs and rent. Can add landlords. Cannot invite or remove team members or change agency settings.",
  },
  {
    role: "landlord",
    title: "Landlord",
    help: "Sees their own properties, tenancies, rent and reports, and decides applications when a property is set up that way.",
  },
] as const;
export type InviteRole = (typeof INVITE_ROLES)[number]["role"];
export const TENANT_INVITE_NOTE = "Tenants are invited when their tenancy is made active.";

const HISTORY_LABELS: Record<string, string> = {
  "member.add": "Added",
  "member.invite": "Invited",
  "member.resend_invite": "Invite resent",
  "membership.activate": "Joined",
  "member.remove": "Access removed",
  "member.restore": "Access restored",
  "member.leave": "Left",
};

/** Access history (spec 9.5): the audit action, and for a role change the new role, in words. */
export function historyLabel(action: string, role?: string | null): string {
  if (action === "member.role_change") return role === "agency_admin" ? "Made admin" : "Made staff";
  return HISTORY_LABELS[action] ?? action;
}
