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

/** My tenancy (spec 9, D12 and D22): active tenancies first, then ended ones not yet archived; earliest first. */
export function useMyTenancies(enabled = true) {
  return useQuery({
    queryKey: ["tenancies", { mine: true, archived: false }],
    enabled,
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/tenancies", { params: { query: { archived: false, limit: 25 } } }));
      const shown = page.items.filter((t) => t.status === "active" || t.status === "ended");
      const rank = (status: string) => (status === "active" ? 0 : 1);
      return shown.sort((a, b) => rank(a.status) - rank(b.status) || a.start_date.localeCompare(b.start_date));
    },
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

/** "1 Dec 2026 to 30 Nov 2027". A periodic tenancy whose end is scheduled (or recorded) runs to that
 * day, so it is never called periodic beside "Ends on" (O2). */
export function termText(
  t: { start_date: string; end_date?: string | null; ended_on?: string | null },
  formatDate: (iso: string) => string,
): string {
  const last = t.end_date ?? t.ended_on;
  return `${formatDate(t.start_date)} to ${last ? formatDate(last) : "periodic"}`;
}

/** The "End" row of tenancy details: the fixed end, or "Periodic (no fixed end)"; none when a periodic
 * tenancy has a scheduled or recorded end, which its own row shows (O2). */
export function endRows(t: { end_date?: string | null; ended_on?: string | null }, formatDate: (iso: string) => string): { label: string; value: string }[] {
  if (t.end_date) return [{ label: "End", value: formatDate(t.end_date) }];
  return t.ended_on ? [] : [{ label: "End", value: "Periodic (no fixed end)" }];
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
