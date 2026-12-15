import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";

export type OperatorListingDetail = components["schemas"]["OperatorListingDetailOut"];
export type ReportGroup = components["schemas"]["ReportGroupOut"];
export const OPERATOR_KEY = "operator";

export function useReportGroups(page: number) {
  return useQuery({
    queryKey: [OPERATOR_KEY, "reports", page],
    queryFn: async () => unwrap(await api.GET("/api/v1/operator/reports", { params: { query: { page } } })),
  });
}

export function useOperatorListing(slug: string) {
  return useQuery({
    queryKey: [OPERATOR_KEY, "listing", slug],
    queryFn: async () => unwrap(await api.GET("/api/v1/operator/listings/{slug}", { params: { path: { slug } } })),
  });
}

export function useListingLookup(q: string) {
  return useQuery({
    queryKey: [OPERATOR_KEY, "lookup", q],
    enabled: q.length >= 2,
    queryFn: async () => unwrap(await api.GET("/api/v1/operator/listings", { params: { query: { q } } })),
  });
}
