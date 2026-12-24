import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";
import { useId, useRef } from "react";
import { api, type Me, type PendingInvite } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { ME_KEY, useAuth } from "@/auth/AuthProvider";
import { ROLE_LABELS } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { rescueFocus, useFocusMessage } from "@/lib/useFocusFallback";
import { useSendOnce } from "@/lib/useSendOnce";
import { Button, Notice, useToast } from "@/ui";

/** "{workspace} - {role}, invited {date}" (spec 9.1). The API names the workspace as that role sees it. */
export const inviteLine = (i: PendingInvite) => `${i.agency_name} - ${ROLE_LABELS[i.role] ?? i.role}, invited ${formatDate(i.invited_at)}`;

/** An invite into a suspended workspace waits until the workspace is reinstated (D45). */
export const canAccept = (i: PendingInvite) => i.agency_status !== "suspended";

/** The one caution the card always carries (spec D64): the person decides whom to join. */
export const INVITE_CAUTION = "Only accept an invite from an agent or landlord you know.";

/** The invite stopped waiting between the page being read and the press: it ran out or was cancelled. */
class InviteGone extends Error {}

export type AcceptInvite = UseMutationResult<PendingInvite, Error, PendingInvite>;

/** Accept one invite, the one the person pressed (spec D51, D64), then read again who the person
 * is. The API answers 404 when the invite is no longer waiting; that is also what it answers when
 * the invite was accepted a moment ago in another tab, so what `/auth/me` says afterwards decides:
 * the workspace is there (accepted) or it is not (the invite can no longer be used). */
export function useAcceptInvite(): AcceptInvite {
  const { refresh } = useAuth();
  const queryClient = useQueryClient();
  const toast = useToast();
  return useMutation({
    networkMode: "always",
    mutationFn: async (invite: PendingInvite) => {
      const result = await api.POST("/api/v1/auth/me/invites/accept", { body: { membership_id: invite.membership_id } });
      if (result.response.status !== 404) unwrap(result);
      await refresh();
      const joined = queryClient.getQueryData<Me | null>(ME_KEY)?.memberships.some((m) => m.id === invite.membership_id);
      if (!joined) throw new InviteGone(`The invite from ${invite.agency_name} can no longer be used. Ask the person who invited you to send it again.`);
      return invite;
    },
    // Runs even when the screen that asked has gone (accepting can open the workspace).
    onSuccess: () => {
      toast.show("Invite accepted");
      rescueFocus();
    },
  });
}

/** Why the last Accept did not work, in the API's own words when it gave any. */
const refusalText = (error: unknown) => (error instanceof InviteGone ? error.message : errorText(error, "Could not accept the invite. Please try again."));

/** "You have been invited" (spec 9.1, 9.3, 9.7, 9.9): shown wherever a signed-in person has
 * invites waiting. Each invite has its own Accept, and a refusal is shown beside the invite it is
 * about. Renders nothing when there is nothing to show. A screen that needs to know how an
 * Accept went (Join) passes its own `accept`. */
export function PendingInvites({ accept: given }: { accept?: AcceptInvite }) {
  const { me } = useAuth();
  const sendOnce = useSendOnce();
  const own = useAcceptInvite();
  const accept = given ?? own;
  const id = useId();
  const invites = me?.pending_invites ?? [];
  const refusedId = accept.isError ? accept.variables?.membership_id : undefined;
  const listed = invites.some((i) => i.membership_id === refusedId);
  // The button goes with an invite that can no longer be used: its message takes the focus.
  const message = useRef<HTMLParagraphElement>(null);
  useFocusMessage(accept.isError && !listed, message);
  if (invites.length === 0) {
    // The invite the person pressed is gone from the list: say why, where the list was.
    if (!accept.isError) return null;
    return (
      <Notice label="Invites" tone="attention" icon="alert">
        <p ref={message} tabIndex={-1} role="alert" className="font-semibold text-navy outline-none">{refusalText(accept.error)}</p>
      </Notice>
    );
  }
  return (
    <Notice label="Invites" icon="bell" title="You have been invited">
      <p>{INVITE_CAUTION}</p>
      <ul className="divide-y divide-primary/20">
        {invites.map((i) => {
          const lineId = `${id}-${i.membership_id}`;
          const refused = refusedId === i.membership_id;
          return (
            <li key={i.membership_id} className="flex flex-col gap-2 py-2.5 last:pb-0 md:flex-row md:items-center">
              <div className="min-w-0 flex-1">
                <p id={lineId} className="font-semibold text-navy">{inviteLine(i)}</p>
                {refused ? (
                  <p role="alert" className="mt-0.5 font-semibold text-red-700">{refusalText(accept.error)}</p>
                ) : (
                  !canAccept(i) && <p className="mt-0.5 text-xs">This workspace is suspended. The invite can be accepted once it is reinstated.</p>
                )}
              </div>
              {canAccept(i) && (
                <Button
                  className="w-full md:w-auto"
                  aria-describedby={lineId}
                  loading={accept.isPending && accept.variables?.membership_id === i.membership_id}
                  disabled={accept.isPending}
                  onClick={() => sendOnce(accept, i)}
                >
                  Accept
                </Button>
              )}
            </li>
          );
        })}
      </ul>
      {accept.isError && !listed && <p ref={message} tabIndex={-1} role="alert" className="font-semibold text-red-700 outline-none">{refusalText(accept.error)}</p>}
    </Notice>
  );
}
