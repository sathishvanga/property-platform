import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import type { components } from "@/api/schema";

export type Statement = components["schemas"]["StatementOut"];
export type StatementProperty = components["schemas"]["StatementPropertyOut"];
export type Deduction = components["schemas"]["DeductionOut"];
export type Landlord = components["schemas"]["StatementLandlordOut"];

export const LANDLORDS_KEY = ["rent", "landlords"];
export const statementKey = (landlord: string, from: string, to: string) => ["rent", "statement", landlord, from, to];

export const CATEGORY_LABELS: Record<string, string> = {
  management_fee: "Management fee",
  repair: "Repair",
  other: "Other",
};
export const CATEGORY_OPTIONS = [
  { value: "", label: "Choose what the deduction is for" },
  ...Object.entries(CATEGORY_LABELS).map(([value, label]) => ({ value, label })),
];
export const MAX_DESCRIPTION = 200;
export const RECORD_NOTICE = "This statement is a record. It does not mean money has been sent.";

export function useLandlords(enabled: boolean) {
  return useQuery({
    queryKey: LANDLORDS_KEY,
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/rent/landlords")),
  });
}

export function useStatement(landlord: string, from: string, to: string, enabled: boolean) {
  return useQuery({
    queryKey: statementKey(landlord, from, to),
    enabled: enabled && landlord !== "",
    queryFn: async () =>
      unwrap(
        await api.GET("/api/v1/rent/statements/{landlord_id}", {
          params: { path: { landlord_id: landlord }, query: { from, to } },
        }),
      ),
  });
}

export function useRefreshStatements() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: ["rent", "statement"] });
}

export function monthStart(iso: string): string {
  return `${iso.slice(0, 8)}01`;
}

/** The same month arithmetic as the server's rent schedule: the same day `months` later, or the
 * last day of a shorter month. */
export function addMonths(iso: string, months: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const index = m - 1 + months;
  const year = y + Math.floor(index / 12);
  const month = ((index % 12) + 12) % 12;
  const last = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
  return `${year}-${String(month + 1).padStart(2, "0")}-${String(Math.min(d, last)).padStart(2, "0")}`;
}

/** D11, checked before asking: ISO dates compare as text. */
export function periodProblems(from: string, to: string, today: string): { from?: string; to?: string } {
  if (!to || to > today) return { to: "Choose an end date on or before today" };
  if (!from || from > to) return { from: "The start date must be on or before the end date" };
  if (to >= addMonths(from, 24)) return { to: "Choose a period of up to 24 months" };
  return {};
}
