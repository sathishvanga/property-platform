import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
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

// ---- The console of sub-project 12: workspaces, their actions, operators, activity, accounts ----

export type Overview = components["schemas"]["OverviewOut"];
export type OperatorWorkspace = components["schemas"]["OperatorWorkspaceOut"];
export type OperatorWorkspaceRow = components["schemas"]["OperatorWorkspaceRowOut"];
export type OperatorActionResult = components["schemas"]["OperatorActionOut"];
export type WorkspaceFilters = {
  q?: string;
  kind?: OperatorWorkspaceRow["kind"];
  status?: OperatorWorkspaceRow["status"];
  advertising?: OperatorWorkspaceRow["advertising_status"];
  created_days?: number;
  page: number;
};

/** What a screen does once the answer is in: `onSuccess` runs after the lists are read again. */
type Then<T> = { onSuccess?: (result: T) => void };

const workspaceKey = (workspace_id: string) => [OPERATOR_KEY, "workspace", workspace_id] as const;

export function useOverview(enabled = true) {
  return useQuery({
    queryKey: [OPERATOR_KEY, "overview"],
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/operator/overview")),
  });
}

/** The same list, narrowed or paged differently: not another tab, kind or age. */
const sameList = (a: WorkspaceFilters, b: WorkspaceFilters) =>
  a.status === b.status && a.advertising === b.advertising && a.kind === b.kind && a.created_days === b.created_days;

/** Only the filters that are set are sent, with the page always. The rows stay on the screen
 * while the next page or search loads, but never across tabs: "Suspended" must not show the
 * rows of "All", even dimmed, because each row is a link. */
export function useOperatorWorkspaces(filters: WorkspaceFilters, enabled = true) {
  return useQuery({
    queryKey: [OPERATOR_KEY, "workspaces", filters] as const,
    enabled,
    placeholderData: (previous, query) => (query && sameList(query.queryKey[2], filters) ? previous : undefined),
    queryFn: async () => unwrap(await api.GET("/api/v1/operator/workspaces", { params: { query: filters } })),
  });
}

export function useOperatorWorkspace(workspace_id: string, enabled = true) {
  return useQuery({
    queryKey: workspaceKey(workspace_id),
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/operator/workspaces/{workspace_id}", { params: { path: { workspace_id } } })),
  });
}

export type WorkspaceAction =
  | { kind: "advertising"; decision: "approve"; reason: string; public_label: string }
  | { kind: "advertising"; decision: "refuse"; reason: string }
  | { kind: "suspend" | "reinstate"; reason: string }
  | { kind: "admins"; reason: string; email: string; full_name: string };

/** Every operator write on one workspace (spec 8.3). The answer carries the workspace as it now
 * is, which replaces the cached one; the lists, the counts and the activity log are read again.
 * A refusal because the page is out of date reads the workspace again, so the operator sees
 * what changed. */
export function useWorkspaceAction(workspace_id: string, then: Then<OperatorActionResult> = {}) {
  const queryClient = useQueryClient();
  return useMutation({
    networkMode: "always",
    mutationFn: async (action: WorkspaceAction) => {
      const params = { path: { workspace_id } };
      const { reason } = action;
      if (action.kind === "advertising") {
        // An approval names the name on listings the operator was shown (spec D32); a refusal names none.
        const body = action.decision === "approve" ? { decision: action.decision, reason, public_label: action.public_label } : { decision: action.decision, reason };
        return unwrap(await api.POST("/api/v1/operator/workspaces/{workspace_id}/advertising", { params, body }));
      }
      if (action.kind === "admins") {
        const body = { email: action.email, full_name: action.full_name, reason };
        return unwrap(await api.POST("/api/v1/operator/workspaces/{workspace_id}/admins", { params, body }));
      }
      const body = { reason };
      if (action.kind === "suspend") return unwrap(await api.POST("/api/v1/operator/workspaces/{workspace_id}/suspend", { params, body }));
      return unwrap(await api.POST("/api/v1/operator/workspaces/{workspace_id}/reinstate", { params, body }));
    },
    onSuccess: async (result) => {
      queryClient.setQueryData(workspaceKey(workspace_id), result.workspace);
      // Its homes come and go from the public site with it, so what is said of them is read again.
      await Promise.all(["workspaces", "overview", "activity", "reports", "listing", "lookup"].map((part) => queryClient.invalidateQueries({ queryKey: [OPERATOR_KEY, part] })));
      then.onSuccess?.(result);
    },
    onError: () => void queryClient.invalidateQueries({ queryKey: workspaceKey(workspace_id) }),
  });
}

export type NewAgency = components["schemas"]["OperatorAgencyIn"];

/** An agency made for someone (spec D34). The answer is the new workspace's page. */
export function useCreateAgency(then: Then<OperatorActionResult> = {}) {
  const queryClient = useQueryClient();
  return useMutation({
    networkMode: "always",
    mutationFn: async (body: NewAgency) => unwrap(await api.POST("/api/v1/operator/workspaces", { body })),
    onSuccess: async (result) => {
      queryClient.setQueryData(workspaceKey(result.workspace.id), result.workspace);
      await Promise.all(["workspaces", "overview", "activity"].map((part) => queryClient.invalidateQueries({ queryKey: [OPERATOR_KEY, part] })));
      then.onSuccess?.(result);
    },
  });
}

export type Operator = components["schemas"]["OperatorOut"];
export type Account = components["schemas"]["AccountOut"];
export type AccountMembership = components["schemas"]["AccountMembershipOut"];
export type ActivityItem = components["schemas"]["OperatorActivityItemOut"];
export type ActivityFilters = { action?: string; operator?: string; page: number };

const OPERATORS_KEY = [OPERATOR_KEY, "operators"] as const;

export function useOperators(enabled = true) {
  return useQuery({
    queryKey: OPERATORS_KEY,
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/operator/operators")),
  });
}

/** Adding and removing an operator both answer the new list, which replaces the cached one. */
function useOperatorsChange<V>(send: (variables: V) => Promise<Operator[]>, then: Then<Operator[]>) {
  const queryClient = useQueryClient();
  return useMutation({
    networkMode: "always",
    mutationFn: send,
    onSuccess: (list) => {
      queryClient.setQueryData(OPERATORS_KEY, list);
      void queryClient.invalidateQueries({ queryKey: [OPERATOR_KEY, "activity"] });
      then.onSuccess?.(list);
    },
  });
}

export function useAddOperator(then: Then<Operator[]> = {}) {
  return useOperatorsChange(async (body: components["schemas"]["OperatorAddIn"]) => unwrap(await api.POST("/api/v1/operator/operators", { body })), then);
}

export function useRemoveOperator(then: Then<Operator[]> = {}) {
  return useOperatorsChange(
    async ({ user_id, reason }: { user_id: string; reason: string }) =>
      unwrap(await api.POST("/api/v1/operator/operators/{user_id}/remove", { params: { path: { user_id } }, body: { reason } })),
    then,
  );
}

/** Only the filters that are set are sent, with the page always. */
export function useActivity(filters: ActivityFilters, enabled = true) {
  return useQuery({
    queryKey: [OPERATOR_KEY, "activity", filters],
    enabled,
    placeholderData: keepPreviousData,
    queryFn: async () => unwrap(await api.GET("/api/v1/operator/activity", { params: { query: filters } })),
  });
}

/** A lookup is a recorded action (spec D36), so it is a mutation: it runs only when the operator
 * asks, never again by itself, and the email travels in the body, never in an address. */
export function useAccountLookup() {
  const queryClient = useQueryClient();
  return useMutation({
    networkMode: "always",
    mutationFn: async (email: string) => unwrap(await api.POST("/api/v1/operator/accounts/lookup", { body: { email } })),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: [OPERATOR_KEY, "activity"] }),
  });
}

/** The one write of the account lookup. The answer says whether an email really went (spec D63). */
export function useOperatorResend(then: { onSuccess?: (result: { email_sent: boolean }, membership_id: string) => void } = {}) {
  const queryClient = useQueryClient();
  return useMutation({
    networkMode: "always",
    mutationFn: async (membership_id: string) =>
      unwrap(await api.POST("/api/v1/operator/memberships/{membership_id}/resend-invite", { params: { path: { membership_id } } })),
    onSuccess: (result, membership_id) => {
      void queryClient.invalidateQueries({ queryKey: [OPERATOR_KEY, "activity"] });
      then.onSuccess?.(result, membership_id);
    },
  });
}
