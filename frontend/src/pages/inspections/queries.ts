import { useQueryClient } from "@tanstack/react-query";
import type { components } from "@/api/schema";
import { SUMMARY_KEY } from "@/pages/notifications/queries";

export type InspectionItem = components["schemas"]["InspectionListItem"];
export type Inspection = components["schemas"]["InspectionOut"];
export type InspectionUpdate = components["schemas"]["InspectionUpdateOut"];
export type InspectionBucket = components["schemas"]["InspectionListItem"]["bucket_flags"][number];

export const INSPECTIONS_KEY = ["inspections"] as const;

export function inspectionKey(id: string) {
  return ["inspection", id] as const;
}

/** After any change: the lists and cards, the inspection with its timeline, reports and
 * follow-ups, and the bell. */
export function useRefreshInspections() {
  const queryClient = useQueryClient();
  return async (id?: string) => {
    await queryClient.invalidateQueries({ queryKey: INSPECTIONS_KEY });
    await queryClient.invalidateQueries({ queryKey: SUMMARY_KEY });
    if (id) await queryClient.invalidateQueries({ queryKey: inspectionKey(id) });
  };
}
