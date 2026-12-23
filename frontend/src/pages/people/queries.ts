import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { GETTING_STARTED_KEY } from "@/pages/agency/queries";
import type { InviteRole, PeopleGroup, PeopleState } from "./labels";

export const PEOPLE_KEY = "people";
/** The person page's query is `[PERSON_KEY, userId]`. */
export const PERSON_KEY = "person";

export function usePeople(group: PeopleGroup, q: string, state: PeopleState | "", page: number, enabled = true) {
  return useQuery({
    queryKey: [PEOPLE_KEY, group, q, state, page],
    enabled,
    // The rows stay on the screen while the next page or search loads, but never across tabs.
    placeholderData: (previous, query) => (query?.queryKey[1] === group ? previous : undefined),
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/people", { params: { query: { group, page, ...(q ? { q } : {}), ...(state ? { state } : {}) } } })),
  });
}

/** After any change to who has access: the lists, the person pages and the Get started list. */
export function useReloadPeople() {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: [PEOPLE_KEY] }),
      queryClient.invalidateQueries({ queryKey: [PERSON_KEY] }),
      queryClient.invalidateQueries({ queryKey: GETTING_STARTED_KEY }),
    ]);
}

export type MemberAction = "send" | "resend" | "cancel" | "remove_record" | "remove" | "restore" | "make_admin" | "make_staff";

/** What an action came to. `email_sent` is whether an invite email really went, for the actions
 * that send one (send, resend, restore); null for the rest (spec D63). */
export type ActionResult = { email_sent: boolean | null };

/** One action on one membership. A first send and a resend are the same request. Cancelling an
 * invite and removing a record are a removal that says what this screen saw (`expect=pending`):
 * when the person has accepted since, the API refuses and nobody loses access they were not
 * shown to have (spec D62). Removing access is the same removal without that. */
export async function memberAction(action: MemberAction, membership_id: string): Promise<ActionResult> {
  const path = { path: { membership_id } };
  switch (action) {
    case "send":
    case "resend":
      return unwrap(await api.POST("/api/v1/members/{membership_id}/resend-invite", { params: path }));
    case "restore":
      return { email_sent: unwrap(await api.POST("/api/v1/members/{membership_id}/restore", { params: path })).email_sent };
    case "make_admin":
    case "make_staff":
      unwrap(await api.POST("/api/v1/members/{membership_id}/role", { params: path, body: { role: action === "make_admin" ? "agency_admin" : "agency_staff" } }));
      return { email_sent: null };
    case "cancel":
    case "remove_record":
      unwrap(await api.DELETE("/api/v1/members/{membership_id}", { params: { ...path, query: { expect: "pending" } } }));
      return { email_sent: null };
    default:
      unwrap(await api.DELETE("/api/v1/members/{membership_id}", { params: path }));
      return { email_sent: null };
  }
}

export type InviteBody = { full_name: string; email: string; role: InviteRole; send_invite: boolean };

type Invited = { full_name: string; email: string; email_sent: boolean };

/** `onDone` runs once the lists have been read again. */
export function useInvite(onDone: (member: Invited, body: InviteBody) => void) {
  const reload = useReloadPeople();
  return useMutation({
    networkMode: "always",
    mutationFn: async (body: InviteBody) => unwrap(await api.POST("/api/v1/members/invite", { body })),
    onSuccess: async (member, body) => {
      await reload();
      onDone(member, body);
    },
  });
}

export type ResendPendingResult = { sent: number; skipped: number; failed: number };

/** `onDone` runs once the lists have been read again. */
export function useResendPending(onDone: (result: ResendPendingResult) => void) {
  const reload = useReloadPeople();
  return useMutation({
    networkMode: "always",
    mutationFn: async (group: PeopleGroup) => unwrap(await api.POST("/api/v1/members/resend-pending", { body: { group } })),
    onSuccess: async (result) => {
      await reload();
      onDone(result);
    },
  });
}
