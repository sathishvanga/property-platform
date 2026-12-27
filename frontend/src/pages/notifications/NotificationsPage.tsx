import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { formatDateTime } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, EmptyState, PageHeader, SelectField, Spinner, useToast } from "@/ui";
import { typeLabel } from "./labels";
import { NOTIFICATIONS_KEY, type NotificationItem } from "./queries";

const FILTERS = [
  { value: "", label: "All notifications" },
  { value: "unread", label: "Unread only" },
];

/** The notification centre (spec 7a, section 8): newest first, opening one marks it read. */
export function NotificationsPage() {
  const [params, setParams] = useSearchParams();
  const unread = params.get("filter") === "unread";
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();
  const list = useCursorList<NotificationItem>([...NOTIFICATIONS_KEY, { unread }], async (cursor) =>
    unwrap(await api.GET("/api/v1/notifications", { params: { query: { unread, cursor: cursor ?? undefined, limit: 25 } } })),
  );
  const refresh = () => queryClient.invalidateQueries({ queryKey: NOTIFICATIONS_KEY });
  const markOne = useMutation({
    mutationFn: async (id: string) =>
      unwrap(await api.POST("/api/v1/notifications/{notification_id}/read", { params: { path: { notification_id: id } } })),
    onSettled: refresh,
  });
  const markAll = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/notifications/read-all")),
    onSuccess: () => toast.show("All notifications marked as read"),
    onError: (e) => toast.show(errorText(e, "Could not mark notifications as read"), "error"),
    onSettled: refresh,
  });
  const open = (n: NotificationItem) => {
    if (!n.read_at) markOne.mutate(n.id);
    if (n.link) navigate(n.link);
  };
  const setFilter = (value: string) => setParams(value ? { filter: value } : {}, { replace: true });

  return (
    <div className="space-y-4">
      <PageHeader
        title="Notifications"
        actions={
          <Button variant="secondary" loading={markAll.isPending} onClick={() => markAll.mutate()}>
            Mark all as read
          </Button>
        }
      />
      <div className="md:w-1/2">
        <SelectField label="Show" name="filter" value={unread ? "unread" : ""} onChange={setFilter} options={FILTERS} />
      </div>
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <EmptyState title="Couldn't load notifications" text={errorText(list.error, "Please try again.")} action={<Button onClick={list.refetch}>Retry</Button>} />
      ) : list.items.length === 0 ? (
        <EmptyState title={unread ? "Nothing unread" : "No notifications yet"} text="Updates about agreements, rent, messages, issues, complaints and inspections appear here." />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((n) => (
              <li key={n.id}>
                <button
                  type="button"
                  onClick={() => open(n)}
                  disabled={!n.link && Boolean(n.read_at)}
                  className="flex w-full items-start gap-3 px-1 py-3 text-left hover:bg-surface disabled:hover:bg-transparent"
                >
                  <span aria-hidden className={`mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full ${n.read_at ? "bg-transparent" : "bg-primary"}`} />
                  <span className="min-w-0 flex-1">
                    <span className={`block text-sm text-navy ${n.read_at ? "" : "font-semibold"}`}>{n.title}</span>
                    <span className="block text-xs text-body">
                      {typeLabel(n.type)} · {formatDateTime(n.created_at)}
                      {n.read_at ? "" : " · Unread"}
                    </span>
                  </span>
                </button>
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
    </div>
  );
}
