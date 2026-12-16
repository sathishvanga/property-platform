import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDateTime } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Badge, Button, Card, EmptyState, LinkRow, PageHeader, SelectField, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { NewConversationDialog, canStartConversations } from "./NewConversationDialog";
import { CONVERSATIONS_KEY, type ConversationItem } from "./queries";

const FILTERS = [
  { value: "", label: "All conversations" },
  { value: "unread", label: "Unread only" },
];

export function conversationLines(c: ConversationItem): string[] {
  const last = c.last_sender_role ? `${c.last_sender_role} · ` : "";
  return [c.address, `${last}${formatDateTime(c.last_message_at)}${c.writable ? "" : " · Closed"}`];
}

export function UnreadBadge({ count }: { count: number }) {
  if (count === 0) return null;
  return <Badge tone="blue">{count === 1 ? "1 unread" : `${count} unread`}</Badge>;
}

/** All conversations the person can see, most recent first (spec 7a, section 8). */
export function MessagesList() {
  const { can } = useAuth();
  if (!can("messages.use")) return <Forbidden />;
  return <MessagesListBody />;
}

function MessagesListBody() {
  const { can, role } = useAuth();
  const [params, setParams] = useSearchParams();
  const unread = params.get("filter") === "unread";
  const [starting, setStarting] = useState(false);
  const list = useCursorList<ConversationItem>([...CONVERSATIONS_KEY, { unread }], async (cursor) =>
    unwrap(await api.GET("/api/v1/conversations", { params: { query: { unread, cursor: cursor ?? undefined, limit: 25 } } })),
  );
  const canStart = canStartConversations(role, can);
  return (
    <div className="space-y-4">
      <PageHeader
        title="Messages"
        subtitle="Conversations about your properties and tenancies."
        actions={canStart && <Button onClick={() => setStarting(true)}>New conversation</Button>}
      />
      <div className="md:w-1/2">
        <SelectField
          label="Show"
          name="filter"
          value={unread ? "unread" : ""}
          onChange={(v) => setParams(v ? { filter: v } : {}, { replace: true })}
          options={FILTERS}
        />
      </div>
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <EmptyState title="Couldn't load messages" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState
          title={unread ? "Nothing unread" : "No conversations yet"}
          text="Conversations about a tenancy or a property appear here."
        />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((c) => (
              <li key={c.id}>
                <LinkRow to={`/messages/${c.id}`} icon="msg" title={c.subject || "Conversation"} lines={conversationLines(c)} badge={<UnreadBadge count={c.unread_count} />} />
              </li>
            ))}
          </ul>
          {list.hasMore && (
            <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>
              Load more
            </Button>
          )}
        </Card>
      )}
      {starting && <NewConversationDialog onClose={() => setStarting(false)} />}
    </div>
  );
}
