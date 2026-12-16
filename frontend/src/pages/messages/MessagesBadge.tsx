import { useNotificationSummary } from "@/pages/notifications/queries";

/** Unread message notifications, on the Messages menu entry (spec 7a, section 8). */
export function MessagesBadge() {
  const summary = useNotificationSummary();
  const count = summary.data?.unread_messages ?? 0;
  if (count === 0) return null;
  return (
    <span className="ml-auto rounded-full bg-primary px-2 py-0.5 text-xs font-bold text-white" aria-label={`${count} unread`}>
      {count}
    </span>
  );
}
