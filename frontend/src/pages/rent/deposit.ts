import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import type { components } from "@/api/schema";

export type Deposit = components["schemas"]["DepositOut"];

/** Under the tenancy's key, so a tenancy change refreshes its deposit too. */
export const depositKey = (tenancyId: string) => ["tenancy", tenancyId, "deposit"];

export function useDeposit(tenancyId: string) {
  return useQuery({
    queryKey: depositKey(tenancyId),
    enabled: tenancyId !== "",
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/tenancies/{tenancy_id}/deposit", { params: { path: { tenancy_id: tenancyId } } })),
  });
}

export function useRefreshDeposit(tenancyId: string) {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: depositKey(tenancyId) });
}

export const HELD_BY_LABELS: Record<string, string> = {
  scheme: "A deposit protection scheme",
  landlord: "The landlord",
  agency: "The agency",
};

/** A self-managed workspace has no agency to hold the money (D2). */
export function heldByOptions(selfManaged: boolean) {
  return [
    { value: "", label: "Choose who holds the deposit" },
    ...Object.entries(HELD_BY_LABELS)
      .filter(([value]) => !(selfManaged && value === "agency"))
      .map(([value, label]) => ({ value, label })),
  ];
}

export const MAX_SCHEME_NAME = 100;
export const DEPOSIT_FILES_PER_BATCH = 5;
export const MAX_DEPOSIT_FILES = 10;
export const RECORD_ONLY = "A deposit is a record only: it does not change the rent balance.";
