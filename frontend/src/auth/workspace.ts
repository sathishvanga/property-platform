import type { Me, Membership } from "@/api/client";
import { ROLE_LABELS } from "@/layout/nav";
import { useAuth } from "./AuthProvider";

/** True when the active membership is in a workspace the landlord runs themselves. */
export function isSelfManaged(me: Me): boolean {
  return me.memberships.find((m) => m.id === me.active_membership_id)?.agency_kind === "self_managed";
}

/** isSelfManaged for components: false while signed out. */
export function useSelfManaged(): boolean {
  const { me } = useAuth();
  return me ? isSelfManaged(me) : false;
}

export type WorkspaceWords = { withUs: string; here: string };

/** Wording that names the organisation: owners never see "agency" (overview global constraints). */
export function useWorkspaceWords(): WorkspaceWords {
  return useSelfManaged()
    ? { withUs: "at your properties", here: "your properties" }
    : { withUs: "with your agency", here: "this agency" };
}

/** The user's own workspace membership, if they have started one. */
export function ownWorkspaceMembership(me: Me | null): Membership | null {
  return me?.memberships.find((m) => m.agency_kind === "self_managed" && m.role === "owner_landlord") ?? null;
}

/** The agencies the person runs as an admin: what "you already have an agency" is about. */
export const adminAgencies = (me: Me | null): Membership[] => me?.memberships.filter((m) => m.agency_kind === "agency" && m.role === "agency_admin") ?? [];

/** The address of a page of the public site: on the app's own host unless the API says it is
 * somewhere else, as it is when both run on one computer. */
export const publicPage = (me: Me | null, path: string) => `${me?.public_site_url ?? ""}${path}`;

/** True for the user's own workspace: they own it (not a tenant, applicant or co-owner there). */
export function isOwnWorkspace(m: Membership): boolean {
  return m.agency_kind === "self_managed" && m.role === "owner_landlord";
}

/** Switcher row text: "Your properties" for the user's own workspace, otherwise role and name. */
export function membershipTitle(m: Membership): string {
  return isOwnWorkspace(m) ? "Your properties" : `${ROLE_LABELS[m.role] ?? m.role} · ${m.agency_name}`;
}
