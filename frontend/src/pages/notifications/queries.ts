import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import type { components } from "@/api/schema";

export type NotificationItem = components["schemas"]["NotificationOut"];
export type Delivery = components["schemas"]["DeliveryOut"];

export const NOTIFICATIONS_KEY = ["notifications"] as const;
export const SUMMARY_KEY = ["notifications", "summary"] as const;
export const PREFERENCES_KEY = ["me", "notification-preferences"] as const;
export const DELIVERIES_KEY = ["me", "notification-deliveries"] as const;

/** Unread counts for the header bell and the Messages menu badge (spec 7a, section 8). Refreshed every
 * minute while the app is open; there is no push in 7a. */
export function useNotificationSummary() {
  return useQuery({
    queryKey: SUMMARY_KEY,
    queryFn: async () => unwrap(await api.GET("/api/v1/notifications/summary")),
    refetchInterval: 60_000,
  });
}
