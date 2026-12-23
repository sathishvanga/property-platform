import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, type Me, type PendingInvite } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { ME_KEY, useAuth } from "@/auth/AuthProvider";
import { ROLE_LABELS } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { useSendOnce } from "@/lib/useSendOnce";
import { Button, Notice, useToast } from "@/ui";

/** "{workspace} - {role}, invited {date}" (spec 9.1). The API names the workspace as that role sees it. */
export const inviteLine = (i: PendingInvite) => `${i.agency_name} - ${ROLE_LABELS[i.role] ?? i.role}, invited ${formatDate(i.invited_at)}`;

/** An invite into a suspended workspace waits until the workspace is reinstated (D45). */
export const canAccept = (i: PendingInvite) => i.agency_status !== "suspended";

/** Accept every invite that is waiting (D21), then read again who the person is. Resolves to how
 * many workspaces were joined: none when the invites ran out or were cancelled a moment ago.
 * The callbacks run even when the screen that asked has gone (accepting opens the workspace). */
export function useAcceptInvites(options: { onSuccess?: (joined: number) => void; onError?: (error: Error) => void } = {}) {
  const { me, refresh } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    networkMode: "always",
    mutationFn: async () => {
      const before = me?.memberships.length ?? 0;
      unwrap(await api.POST("/api/v1/auth/me/invites/accept"));
      await refresh();
      return (queryClient.getQueryData<Me | null>(ME_KEY)?.memberships.length ?? before) - before;
    },
    ...options,
  });
}

/** "You have been invited" (spec 9.1, 9.7). Renders nothing when there are no invites. */
export function PendingInvites() {
  const { me } = useAuth();
  const toast = useToast();
  const sendOnce = useSendOnce();
  const accept = useAcceptInvites({
    onSuccess: (joined) => {
      if (joined > 0) toast.show(joined === 1 ? "Invite accepted" : `${joined} invites accepted`);
      else toast.show("That invite can no longer be used. Ask the person who invited you to send it again.", "error");
    },
    onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not accept the invite. Please try again.", "error"),
  });
  const invites = me?.pending_invites ?? [];
  if (invites.length === 0) return null;
  return (
    <Notice
      label="Invites"
      icon="bell"
      title="You have been invited"
      actions={
        invites.some(canAccept) && (
          <Button loading={accept.isPending} onClick={() => sendOnce(accept)}>
            Accept
          </Button>
        )
      }
    >
      <ul className="space-y-1">
        {invites.map((i) => (
          <li key={i.membership_id}>
            {inviteLine(i)}
            {!canAccept(i) && <span className="block text-xs">This workspace is suspended. The invite can be accepted once it is reinstated.</span>}
          </li>
        ))}
      </ul>
    </Notice>
  );
}
