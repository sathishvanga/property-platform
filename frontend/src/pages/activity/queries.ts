import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { useCursorList } from "@/lib/useCursorList";

export type ActivityItem = components["schemas"]["ActivityOut"];
export type ActivityCategory = ActivityItem["category"];

export type ActivityScope = {
  propertyId?: string;
  tenancyId?: string;
  category?: ActivityCategory;
  dateFrom?: string;
  dateTo?: string;
  limit?: number;
};

export const ACTIVITY_KEY = ["activity"] as const;

/** The activity feed (spec 7b, section 4): newest first, one plain line per event. */
export function useActivity(scope: ActivityScope) {
  return useCursorList<ActivityItem>([...ACTIVITY_KEY, scope], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/activity", {
        params: {
          query: {
            property_id: scope.propertyId,
            tenancy_id: scope.tenancyId,
            category: scope.category,
            date_from: scope.dateFrom || undefined,
            date_to: scope.dateTo || undefined,
            limit: scope.limit ?? 20,
            cursor: cursor ?? undefined,
          },
        },
      }),
    ),
  );
}
