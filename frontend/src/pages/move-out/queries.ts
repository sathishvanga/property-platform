import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { RENT_KEY } from "../rent/queries";

export type MoveOut = components["schemas"]["MoveOutOut"];
export type DepositReturn = components["schemas"]["DepositReturnOut"];
export type DepositDeduction = components["schemas"]["DepositDeductionOut"];
export type RenewalSettings = components["schemas"]["RenewalSettingsOut"];

/** Under the tenancy's key, so a tenancy change refreshes its move-out too. */
export const moveOutKey = (tenancyId: string) => ["tenancy", tenancyId, "move-out"];
export const RENEWAL_SETTINGS_KEY = ["renewal-settings"];

export function useMoveOut(tenancyId: string, enabled = true) {
  return useQuery({
    queryKey: moveOutKey(tenancyId),
    enabled: enabled && tenancyId !== "",
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/tenancies/{tenancy_id}/move-out", { params: { path: { tenancy_id: tenancyId } } })),
  });
}

/** A notice, a renewal or an archive changes the tenancy, its lists, its move-out and its rent charges. */
export function useRefreshTenancy(tenancyId: string) {
  const queryClient = useQueryClient();
  return async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["tenancy", tenancyId] }),
      queryClient.invalidateQueries({ queryKey: ["tenancies"] }),
      queryClient.invalidateQueries({ queryKey: RENT_KEY }),
    ]);
  };
}

export function useRenewalSettings(enabled = true) {
  return useQuery({
    queryKey: RENEWAL_SETTINGS_KEY,
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/renewal-settings")),
  });
}

// The hook began here; it is shared now, and the move-out screens keep importing it from this file.
export { useSendOnce } from "@/lib/useSendOnce";
