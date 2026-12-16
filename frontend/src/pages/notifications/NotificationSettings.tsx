import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { formatDateTime } from "@/lib/format";
import { Card, CheckboxField, Spinner, useToast } from "@/ui";
import { CATEGORIES, deliveryLabel, typeLabel } from "./labels";
import { DELIVERIES_KEY, PREFERENCES_KEY } from "./queries";

/** Email preferences per category and the person's recent emails (spec D9 to D11). One setting applies
 * in every workspace the person belongs to. In-app notifications are always on. */
export function NotificationSettings() {
  const toast = useToast();
  const queryClient = useQueryClient();
  const prefs = useQuery({
    queryKey: PREFERENCES_KEY,
    queryFn: async () => unwrap(await api.GET("/api/v1/me/notification-preferences")),
  });
  const deliveries = useQuery({
    queryKey: DELIVERIES_KEY,
    queryFn: async () => unwrap(await api.GET("/api/v1/me/notification-deliveries", { params: { query: { limit: 10 } } })),
  });
  const save = useMutation({
    mutationFn: async (change: { category: string; email_enabled: boolean }) =>
      unwrap(await api.PUT("/api/v1/me/notification-preferences", { body: { categories: [change] } })),
    onSuccess: (data) => {
      queryClient.setQueryData(PREFERENCES_KEY, data);
      toast.show("Notification settings saved");
    },
    onError: (e) => toast.show(errorText(e, "Could not save your notification settings"), "error"),
  });
  const enabled = (key: string) => prefs.data?.categories.find((c) => c.category === key)?.email_enabled ?? true;

  return (
    <>
      <Card title="Notifications">
        <p className="mb-2 text-sm text-body">You always see notifications in the app. Choose which ones also come by email.</p>
        {prefs.isPending ? (
          <Spinner />
        ) : prefs.error ? (
          <p className="text-sm text-body">{errorText(prefs.error, "Couldn't load your notification settings.")}</p>
        ) : (
          CATEGORIES.map((c) => (
            <CheckboxField
              key={c.key}
              name={`email-${c.key}`}
              label={`Email me about ${c.label.toLowerCase()}`}
              hint={c.hint}
              checked={enabled(c.key)}
              onChange={(value) => save.mutate({ category: c.key, email_enabled: value })}
            />
          ))
        )}
      </Card>
      <Card title="Recent emails">
        {deliveries.isPending ? (
          <Spinner />
        ) : deliveries.error ? (
          <p className="text-sm text-body">{errorText(deliveries.error, "Couldn't load your recent emails.")}</p>
        ) : deliveries.data.items.length === 0 ? (
          <p className="text-sm text-body">No emails in the last 90 days.</p>
        ) : (
          <ul className="divide-y divide-surface">
            {deliveries.data.items.map((d) => (
              <li key={d.id} className="flex items-center justify-between gap-3 py-2 text-sm">
                <span className="min-w-0">
                  <span className="block font-semibold text-navy">{typeLabel(d.type)}</span>
                  <span className="block text-xs text-body">{formatDateTime(d.created_at)}</span>
                </span>
                <span className="shrink-0 text-xs font-semibold text-body">{deliveryLabel(d.status)}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}
