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

/** One action on one membership. A first send and a resend are the same request; so are
 * cancelling an invite, removing a record and removing access. */
export async function memberAction(action: MemberAction, membership_id: string): Promise<void> {
  const path = { params: { path: { membership_id } } };
  switch (action) {
    case "send":
    case "resend":
      unwrap(await api.POST("/api/v1/members/{membership_id}/resend-invite", path));
      return;
    case "restore":
      unwrap(await api.POST("/api/v1/members/{membership_id}/restore", path));
      return;
    case "make_admin":
    case "make_staff":
      unwrap(await api.POST("/api/v1/members/{membership_id}/role", { ...path, body: { role: action === "make_admin" ? "agency_admin" : "agency_staff" } }));
      return;
    default:
      unwrap(await api.DELETE("/api/v1/members/{membership_id}", path));
  }
}

export type InviteBody = { full_name: string; email: string; role: InviteRole; send_invite: boolean };

type Invited = { full_name: string; email: string };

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
