import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";

export type AgreementOut = components["schemas"]["AgreementOut"];
export type AgreementFileOut = components["schemas"]["AgreementFileOut"];
export type AgreementSignerOut = components["schemas"]["AgreementSignerOut"];

const pending = (a: AgreementOut | undefined) => a?.files.some((f) => f.scan_status === "pending") ?? false;

/** The tenancy's agreement. While a file is being scanned it is fetched again every few
 * seconds (the API records GuardDuty's result when asked). */
export function useTenancyAgreement(tenancyId: string, enabled = true) {
  return useQuery({
    queryKey: ["agreement", "tenancy", tenancyId],
    enabled: enabled && tenancyId !== "",
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/tenancies/{tenancy_id}/agreement", { params: { path: { tenancy_id: tenancyId } } })),
    refetchInterval: (q) => (pending(q.state.data) ? 4000 : false),
  });
}

export function useAgreementEvents(agreementId: string, enabled: boolean) {
  return useQuery({
    queryKey: ["agreement", "events", agreementId],
    enabled,
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/agreements/{agreement_id}/events", { params: { path: { agreement_id: agreementId } } })),
  });
}

/** After any agreement change: the agreement itself, its events, lists and the tenancy. */
export function useAgreementSaved(tenancyId: string) {
  const queryClient = useQueryClient();
  return async (updated?: AgreementOut) => {
    if (updated) queryClient.setQueryData(["agreement", "tenancy", tenancyId], updated);
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["agreement"] }),
      queryClient.invalidateQueries({ queryKey: ["agreements"] }),
      queryClient.invalidateQueries({ queryKey: ["tenancy", tenancyId] }),
      queryClient.invalidateQueries({ queryKey: ["tenancies"] }),
    ]);
  };
}

export async function downloadFile(agreementId: string, fileId: string): Promise<void> {
  const out = unwrap(
    await api.GET("/api/v1/agreements/{agreement_id}/files/{file_id}/download", {
      params: { path: { agreement_id: agreementId, file_id: fileId } },
    }),
  );
  window.location.assign(out.url);
}
