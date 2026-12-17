import { useQueryClient } from "@tanstack/react-query";
import type { components } from "@/api/schema";
import { SUMMARY_KEY } from "@/pages/notifications/queries";

export type ComplaintItem = components["schemas"]["ComplaintListItem"];
export type Complaint = components["schemas"]["ComplaintOut"];
export type ComplaintSummary = components["schemas"]["ComplaintSummaryOut"];
export type ComplaintUpdate = components["schemas"]["ComplaintUpdateOut"];

export const COMPLAINTS_KEY = ["complaints"] as const;

export function complaintKey(id: string) {
  return ["complaint", id] as const;
}

/** The full shape carries a description; the landlord's summary does not. */
export function isFull(c: Complaint | ComplaintSummary): c is Complaint {
  return "description" in c;
}

export function useRefreshComplaints() {
  const queryClient = useQueryClient();
  return async (id?: string) => {
    await queryClient.invalidateQueries({ queryKey: COMPLAINTS_KEY });
    await queryClient.invalidateQueries({ queryKey: SUMMARY_KEY });
    if (id) await queryClient.invalidateQueries({ queryKey: complaintKey(id) });
  };
}
