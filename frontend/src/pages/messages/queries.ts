import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { SUMMARY_KEY } from "@/pages/notifications/queries";

export type ConversationItem = components["schemas"]["ConversationListItem"];
export type Conversation = components["schemas"]["ConversationOut"];
export type Message = components["schemas"]["MessageOut"];
export type Attachment = components["schemas"]["AttachmentOut"];
export type DeliveryLine = components["schemas"]["DeliveryLineOut"];
export type ConversationKind = Conversation["kind"];

export const CONVERSATIONS_KEY = ["conversations"] as const;

export function conversationKey(id: string) {
  return ["conversation", id] as const;
}

export function messagesKey(id: string) {
  return ["conversation", id, "messages"] as const;
}

export function useConversation(id: string) {
  return useQuery({
    queryKey: conversationKey(id),
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/conversations/{conversation_id}", { params: { path: { conversation_id: id } } })),
  });
}

/** After a send or a read: the lists, the thread and the unread counts change. */
export function useRefreshMessages() {
  const queryClient = useQueryClient();
  return async (id?: string) => {
    await queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEY });
    await queryClient.invalidateQueries({ queryKey: SUMMARY_KEY });
    if (id) await queryClient.invalidateQueries({ queryKey: conversationKey(id) });
  };
}
