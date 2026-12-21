import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";

export function useTenancyQuery(tenancyId: string, enabled = true) {
  return useQuery({
    queryKey: ["tenancy", tenancyId],
    enabled: enabled && tenancyId !== "",
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/tenancies/{tenancy_id}", { params: { path: { tenancy_id: tenancyId } } })),
  });
}

/** GET /members needs staff.view; owners do not hold it and pass enabled=false. */
export function useMembers(enabled = true) {
  return useQuery({
    queryKey: ["members", "first100"],
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/members", { params: { query: { limit: 100 } } })).items,
  });
}

export function termText(t: { start_date: string; end_date?: string | null }, formatDate: (iso: string) => string): string {
  return `${formatDate(t.start_date)} to ${t.end_date ? formatDate(t.end_date) : "periodic"}`;
}

/** "Ends on ..." for an active tenancy whose end is scheduled; null otherwise. */
export function endsOnText(t: { status: string; ended_on?: string | null }, formatDate: (iso: string) => string): string | null {
  return t.status === "active" && t.ended_on ? `Ends on ${formatDate(t.ended_on)}` : null;
}

export function useRefresh(tenancy: { id: string; property_id: string }) {
  const queryClient = useQueryClient();
  return async () => {
    await queryClient.invalidateQueries({ queryKey: ["tenancy", tenancy.id] });
    await queryClient.invalidateQueries({ queryKey: ["tenancies"] });
    await queryClient.invalidateQueries({ queryKey: ["property", tenancy.property_id] });
  };
}
