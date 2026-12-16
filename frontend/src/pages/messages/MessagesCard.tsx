import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { Button, Card, LinkRow } from "@/ui";
import { conversationLines, UnreadBadge } from "./MessagesList";
import { NewConversationDialog, type Preset } from "./NewConversationDialog";
import { CONVERSATIONS_KEY } from "./queries";

type Scope = { tenancyId: string } | { propertyId: string };

/** Recent conversations of a tenancy or a property, on its page (spec 7a, section 8). `start` opens the
 * new conversation dialog for this record, when the person may start one and it is still open;
 * `startLabel` is its button text. */
export function MessagesCard({ scope, start, startLabel = "Start a conversation" }: { scope: Scope; start?: Preset; startLabel?: string }) {
  const [starting, setStarting] = useState(false);
  const filter = "tenancyId" in scope ? { tenancy_id: scope.tenancyId } : { property_id: scope.propertyId };
  const query = useQuery({
    queryKey: [...CONVERSATIONS_KEY, filter],
    queryFn: async () => unwrap(await api.GET("/api/v1/conversations", { params: { query: { ...filter, limit: 5 } } })),
  });
  return (
    <Card title="Messages">
      {query.isPending ? (
        <p className="text-sm text-body">Loading messages</p>
      ) : query.isError ? (
        <p className="text-sm text-body">{errorText(query.error, "Couldn't load messages.")}</p>
      ) : query.data.items.length === 0 ? (
        <p className="text-sm text-body">No conversations yet.</p>
      ) : (
        <ul className="divide-y divide-surface">
          {query.data.items.map((c) => (
            <li key={c.id}>
              <LinkRow to={`/messages/${c.id}`} icon="msg" title={c.subject || "Conversation"} lines={conversationLines(c).slice(1)} badge={<UnreadBadge count={c.unread_count} />} />
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        {start && (
          <Button variant="secondary" onClick={() => setStarting(true)}>
            {startLabel}
          </Button>
        )}
        <Link to="/messages" className="inline-flex h-11 items-center text-sm font-semibold text-primary">View all messages</Link>
      </div>
      {starting && start && <NewConversationDialog preset={start} onClose={() => setStarting(false)} />}
    </Card>
  );
}
