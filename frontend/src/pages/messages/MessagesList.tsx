import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDateTime } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Badge, Button, EmptyState, FilterBar, PageHeader, RecordList, SelectField } from "@/ui";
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
      >
        <FilterBar active={unread ? 1 : 0}>
        <SelectField
          label="Show"
          name="filter"
          value={unread ? "unread" : ""}
          onChange={(v) => setParams(v ? { filter: v } : {}, { replace: true })}
          options={FILTERS}
        />
        </FilterBar>
      </PageHeader>
      <RecordList
        list={list}
        things="messages"
        head={["Subject", "Home", "Last message", "Unread"]}
        row={(c) => ({ to: `/messages/${c.id}`, title: c.subject || "Conversation", cells: conversationLines(c), badge: c.unread_count > 0 ? <UnreadBadge count={c.unread_count} /> : undefined })}
        empty={<EmptyState title={unread ? "Nothing unread" : "No conversations yet"} text="Conversations about a tenancy or a property appear here." />}
      />
      {starting && <NewConversationDialog onClose={() => setStarting(false)} />}
    </div>
  );
}
