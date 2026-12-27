import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { externalRedirect } from "@/auth/externalRedirect";
import { formatDateTime } from "@/lib/format";
import { Button, useToast } from "@/ui";
import { attachmentState, deliveryText, sizeText } from "./labels";
import type { Attachment, Message } from "./queries";

function AttachmentRow({ conversationId, attachment }: { conversationId: string; attachment: Attachment }) {
  const toast = useToast();
  const state = attachmentState(attachment);
  const download = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.GET("/api/v1/conversations/{conversation_id}/attachments/{attachment_id}/download", {
          params: { path: { conversation_id: conversationId, attachment_id: attachment.id } },
        }),
      ),
    onSuccess: (out) => externalRedirect.go(out.url),
    onError: (e) => toast.show(errorText(e, "Could not download the file"), "error"),
  });
  return (
    <li className="flex items-center justify-between gap-3 rounded-xl border border-line px-3 py-2 text-sm">
      <span className="min-w-0">
        <span className="block font-semibold text-navy [overflow-wrap:anywhere]">{attachment.display_filename || "Removed file"}</span>
        <span className="block text-xs text-body">{state ?? sizeText(attachment.size_bytes)}</span>
      </span>
      {state === null && (
        <Button variant="ghost" loading={download.isPending} onClick={() => download.mutate()} aria-label={`Download ${attachment.display_filename}`}>
          Download
        </Button>
      )}
    </li>
  );
}

function DeliveryLines({ conversationId, messageId }: { conversationId: string; messageId: string }) {
  const lines = useQuery({
    queryKey: ["conversation", conversationId, "deliveries", messageId],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/v1/conversations/{conversation_id}/messages/{message_id}/deliveries", {
          params: { path: { conversation_id: conversationId, message_id: messageId } },
        }),
      ),
  });
  if (lines.isPending) return <p className="text-xs text-body">Loading delivery…</p>;
  if (lines.error) return <p className="text-xs text-body">{errorText(lines.error, "Couldn't load the delivery details.")}</p>;
  if (lines.data.length === 0) return <p className="text-xs text-body">No one else to tell.</p>;
  return (
    <ul aria-label="Delivery" className="space-y-0.5 text-xs text-body">
      {lines.data.map((l) => (
        <li key={`${l.recipient_name}-${l.at}-${l.status}`}>{deliveryText(l)}</li>
      ))}
    </ul>
  );
}

/** One message: sender and role, time, text and attachments; the managing side can open the
 * per-recipient delivery lines (spec D11). */
export function MessageItem({ conversationId, message, showDelivery }: { conversationId: string; message: Message; showDelivery: boolean }) {
  const [delivery, setDelivery] = useState(false);
  const mine = message.sender.is_me;
  return (
    <li aria-label={`${message.sender.name}, ${message.sender.role_label}`} className={`flex ${mine ? "justify-end" : "justify-start"}`}>
      <div className={`max-w-[85%] space-y-2 rounded-card border p-3 ${mine ? "border-primary-soft bg-primary-soft" : "border-line bg-white"}`}>
        <p className="text-xs text-body">
          <span className="font-semibold text-navy">{mine ? "You" : message.sender.name}</span> · {message.sender.role_label} · {formatDateTime(message.created_at)}
        </p>
        {message.blanked ? (
          <p className="text-sm italic text-body">This message was removed under the retention policy.</p>
        ) : (
          <p className="whitespace-pre-wrap break-words text-sm text-navy">{message.body}</p>
        )}
        {message.attachments.length > 0 && (
          <ul className="space-y-1">
            {message.attachments.map((a) => (
              <AttachmentRow key={a.id} conversationId={conversationId} attachment={a} />
            ))}
          </ul>
        )}
        {showDelivery && (
          <div>
            <button type="button" className="inline-flex min-h-6 items-center text-xs font-semibold text-primary" aria-expanded={delivery} onClick={() => setDelivery((v) => !v)}>
              Delivery
            </button>
            {delivery && <DeliveryLines conversationId={conversationId} messageId={message.id} />}
          </div>
        )}
      </div>
    </li>
  );
}
