import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Member } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { ROLE_LABELS } from "@/layout/nav";
import { Badge, Button, Card, Dialog, EmptyState, Spinner, useToast } from "@/ui";
import { Forbidden } from "./Forbidden";
import { InviteDialog } from "./InviteDialog";

const errorText = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

export function Team() {
  const { can, me } = useAuth();
  if (!can("staff.view")) return <Forbidden />;
  return <TeamList canInvite={can("staff.invite")} canRemove={can("staff.remove")} myUserId={me?.user.id ?? ""} />;
}

function TeamList({ canInvite, canRemove, myUserId }: { canInvite: boolean; canRemove: boolean; myUserId: string }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [inviteOpen, setInviteOpen] = useState(false);
  const [toRemove, setToRemove] = useState<Member | null>(null);

  const members = useInfiniteQuery({
    queryKey: ["members"],
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }) =>
      unwrap(await api.GET("/api/v1/members", { params: { query: { limit: 25, cursor: pageParam } } })),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });

  const resend = useMutation({
    mutationFn: async (id: string) =>
      unwrap(await api.POST("/api/v1/members/{membership_id}/resend-invite", { params: { path: { membership_id: id } } })),
    onSuccess: () => toast.show("Invitation resent"),
    onError: (e) => toast.show(errorText(e, "Could not resend the invitation"), "error"),
  });

  const remove = useMutation({
    mutationFn: async (id: string) =>
      unwrap(await api.DELETE("/api/v1/members/{membership_id}", { params: { path: { membership_id: id } } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["members"] });
      toast.show("Removed");
    },
    onError: (e) => toast.show(errorText(e, "Could not remove this person"), "error"),
    onSettled: () => setToRemove(null),
  });

  const rows = (members.data?.pages ?? []).flatMap((p) => p.items).filter((m) => m.status !== "removed");

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold text-navy">Team</h1>
        {canInvite && <Button onClick={() => setInviteOpen(true)}>Invite</Button>}
      </div>
      {members.isPending ? (
        <Spinner />
      ) : members.isError ? (
        <EmptyState title="Couldn't load the team" text={errorText(members.error, "Please try again.")} />
      ) : rows.length === 0 ? (
        <EmptyState title="No one here yet" text="Invite your colleagues, landlords and tenants." />
      ) : (
        <Card>
          <ul className="divide-y divide-surface">
            {rows.map((m) => (
              <li key={m.membership_id} className="flex flex-col gap-2 py-3 md:flex-row md:items-center md:gap-3">
                <div className="flex min-w-0 flex-1 items-center gap-3">
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-semibold text-navy md:truncate">{m.full_name || m.email}</p>
                    <p className="truncate text-xs text-body">{m.email} · {ROLE_LABELS[m.role] ?? m.role}</p>
                  </div>
                  <Badge tone={m.status === "active" ? "green" : "amber"}>{m.status === "active" ? "Active" : "Invited"}</Badge>
                </div>
                {((canInvite && m.status === "pending") || (canRemove && m.user_id !== myUserId)) && (
                  <div className="flex shrink-0 justify-end gap-2">
                    {canInvite && m.status === "pending" && (
                      <Button variant="ghost" aria-label={`Resend invite to ${m.full_name}`} loading={resend.isPending && resend.variables === m.membership_id} onClick={() => resend.mutate(m.membership_id)}>
                        Resend
                      </Button>
                    )}
                    {canRemove && m.user_id !== myUserId && (
                      <Button variant="destructive" aria-label={`Remove ${m.full_name}`} onClick={() => setToRemove(m)}>
                        Remove
                      </Button>
                    )}
                  </div>
                )}
              </li>
            ))}
          </ul>
          {members.hasNextPage && (
            <Button variant="secondary" className="mt-3 w-full" loading={members.isFetchingNextPage} onClick={() => members.fetchNextPage()}>
              Load more
            </Button>
          )}
        </Card>
      )}
      <InviteDialog open={inviteOpen} onClose={() => setInviteOpen(false)} />
      <Dialog
        open={toRemove !== null}
        title={`Remove ${toRemove?.full_name ?? ""}?`}
        onClose={() => setToRemove(null)}
        actions={
          <>
            <Button variant="secondary" onClick={() => setToRemove(null)}>Cancel</Button>
            <Button variant="destructive" loading={remove.isPending} onClick={() => toRemove && remove.mutate(toRemove.membership_id)}>Remove</Button>
          </>
        }
      >
        They will lose access to this agency straight away. Their history is kept.
      </Dialog>
    </div>
  );
}
