import { useQueryClient } from "@tanstack/react-query";
import type { components } from "@/api/schema";
import { SUMMARY_KEY } from "@/pages/notifications/queries";

export type IssueItem = components["schemas"]["IssueListItem"];
export type Issue = components["schemas"]["IssueOut"];
export type IssueUpdate = components["schemas"]["IssueUpdateOut"];
export type IssueStatus = Issue["status"];

export const ISSUES_KEY = ["issues"] as const;

export function issueKey(id: string) {
  return ["issue", id] as const;
}

/** After a report or an update: the lists, the issue, its timeline and the bell change. */
export function useRefreshIssues() {
  const queryClient = useQueryClient();
  return async (id?: string) => {
    await queryClient.invalidateQueries({ queryKey: ISSUES_KEY });
    await queryClient.invalidateQueries({ queryKey: SUMMARY_KEY });
    if (id) await queryClient.invalidateQueries({ queryKey: issueKey(id) });
  };
}
