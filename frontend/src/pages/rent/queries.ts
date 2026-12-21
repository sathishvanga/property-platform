import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { useCursorList } from "@/lib/useCursorList";

export type RentAccount = components["schemas"]["RentAccountOut"];
export type RentEntry = components["schemas"]["RentEntryOut"];
export type RentRow = components["schemas"]["RentRowOut"];
export type RentFilter = "all" | "arrears" | "untracked";

/** Under the tenancy's key, so a tenancy change (ending it) refreshes its rent too. */
export const rentKey = (tenancyId: string) => ["tenancy", tenancyId, "rent"];
/** The managing-side list, the Home figures and the receipts. */
export const RENT_KEY = ["rent"];

export function useRentAccount(tenancyId: string) {
  return useQuery({
    queryKey: rentKey(tenancyId),
    enabled: tenancyId !== "",
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/tenancies/{tenancy_id}/rent", { params: { path: { tenancy_id: tenancyId } } })),
  });
}

/** The ledger, newest first, a page at a time; states come from the server over every entry. */
export function useRentEntries(tenancyId: string) {
  return useCursorList<RentEntry>([...rentKey(tenancyId), "entries"], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/tenancies/{tenancy_id}/rent/entries", {
        params: { path: { tenancy_id: tenancyId }, query: { limit: 25, cursor: cursor ?? undefined } },
      }),
    ),
  );
}

export function useRentList(filter: RentFilter, propertyId: string | null) {
  return useCursorList<RentRow>([...RENT_KEY, "list", filter, propertyId], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/rent", {
        params: { query: { filter, property_id: propertyId ?? undefined, limit: 25, cursor: cursor ?? undefined } },
      }),
    ),
  );
}

export function useRentSummary() {
  return useQuery({
    queryKey: [...RENT_KEY, "summary"],
    queryFn: async () => unwrap(await api.GET("/api/v1/rent/summary")),
  });
}

export function useRefreshRent(tenancyId: string) {
  const queryClient = useQueryClient();
  return async () => {
    await queryClient.invalidateQueries({ queryKey: rentKey(tenancyId) });
    await queryClient.invalidateQueries({ queryKey: RENT_KEY });
  };
}
