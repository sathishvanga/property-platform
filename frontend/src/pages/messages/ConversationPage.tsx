import { useInfiniteQuery, useMutation } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useParams } from "react-router-dom";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { Button, LoadError, PageHeader, Spinner } from "@/ui";
import { Composer } from "./Composer";
import { MessageItem } from "./MessageItem";
import { messagesKey, useConversation, useRefreshMessages } from "./queries";

/** One conversation (spec 7a, section 8): oldest to newest with "Load earlier messages", marked read
 * when shown, the composer while it is open. */
export function ConversationPage() {
  const { conversationId = "" } = useParams();
  const { can } = useAuth();
  const conversation = useConversation(conversationId);
  const refresh = useRefreshMessages();
  const messages = useInfiniteQuery({
    queryKey: messagesKey(conversationId),
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET("/api/v1/conversations/{conversation_id}/messages", {
          params: { path: { conversation_id: conversationId }, query: { before: pageParam ?? undefined, limit: 25 } },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? null,
  });
  const markRead = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/conversations/{conversation_id}/read", { params: { path: { conversation_id: conversationId } } })),
    onSuccess: () => refresh(),
  });
  const readFor = useRef<string | null>(null);
  const loaded = conversation.isSuccess && messages.isSuccess;
  useEffect(() => {
    if (loaded && readFor.current !== conversationId) {
      readFor.current = conversationId;
      markRead.mutate();
    }
  }, [loaded, conversationId, markRead]);

  if (conversation.isPending) return <Spinner />;
  if (conversation.error) return <LoadError error={conversation.error} thing="conversation" onRetry={() => void conversation.refetch()} />;
  const c = conversation.data;
  // Pages come newest first; the thread reads oldest to newest.
  const ordered = (messages.data?.pages ?? []).flatMap((p) => p.items).reverse();

  return (
    <div className="space-y-4">
      <PageHeader title={c.subject || "Conversation"} subtitle={`${c.address} · ${c.participants_summary}`} back="/messages" />
      {messages.hasNextPage && (
        <Button variant="secondary" className="w-full" loading={messages.isFetchingNextPage} onClick={() => void messages.fetchNextPage()}>
          Load earlier messages
        </Button>
      )}
      {messages.isPending ? (
        <Spinner />
      ) : messages.error ? (
        <LoadError error={messages.error} thing="conversation" onRetry={() => void messages.refetch()} />
      ) : (
        <ol aria-label="Messages" className="space-y-3">
          {ordered.map((m) => (
            <MessageItem key={m.id} conversationId={c.id} message={m} showDelivery={can("messages.manage")} />
          ))}
        </ol>
      )}
      {c.can_send ? (
        <Composer
          conversationId={c.id}
          onSent={async () => {
            await messages.refetch();
            await refresh(c.id);
          }}
        />
      ) : (
        <div role="note" className="rounded-card border border-line bg-surface p-4 text-sm text-body">
          <p className="font-semibold text-navy">This conversation is closed</p>
          {c.closed_reason && <p>{c.closed_reason}.</p>}
        </div>
      )}
    </div>
  );
}
