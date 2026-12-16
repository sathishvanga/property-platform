import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";

export const SUMMARY_KEY = ["viewings", "summary"] as const;

/** Requests awaiting a time plus booked viewings that need an outcome (spec 2026-12-16 viewings, 8). */
export function ViewingsBadge() {
  const { can } = useAuth();
  const summary = useQuery({
    queryKey: SUMMARY_KEY,
    enabled: can("viewings.manage"),
    queryFn: async () => unwrap(await api.GET("/api/v1/viewings/summary")),
  });
  const count = summary.data ? summary.data.awaiting_time + summary.data.outcome_needed : 0;
  if (count === 0) return null;
  return (
    <span className="ml-auto rounded-full bg-primary px-2 py-0.5 text-xs font-bold text-white" aria-label={`${count} need attention`}>
      {count}
    </span>
  );
}
