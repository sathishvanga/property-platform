import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Workspace } from "@/api/client";
import { unwrap } from "@/api/errors";
import { ME_KEY } from "@/auth/AuthProvider";
import type { WorkspaceChanges } from "./agencyForm";

export const WORKSPACE_KEY = ["workspace", "current"] as const;

/** The active workspace. `details` is filled only for people who hold `workspace.manage`. */
export function useWorkspace(enabled = true) {
  return useQuery({
    queryKey: WORKSPACE_KEY,
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/workspaces/current")),
  });
}

export const GETTING_STARTED_KEY = ["getting-started"] as const;

/** What the screen does once the change is in and the lists are read again, or when it is refused. */
type Then = { onSuccess?: () => void; onError?: (error: Error) => void };

/** The Get started list. Each step is worked out by the API from the workspace's own records,
 * so it is read again whenever a screen that shows it opens. */
export function useGettingStarted(enabled = true) {
  return useQuery({
    queryKey: GETTING_STARTED_KEY,
    enabled,
    staleTime: 0,
    queryFn: async () => unwrap(await api.GET("/api/v1/workspaces/current/getting-started")),
  });
}

/** Hides the card on Home for everyone who manages the workspace; the page stays. */
export function useDismissGettingStarted(then: Then = {}) {
  const queryClient = useQueryClient();
  return useMutation({
    networkMode: "always",
    mutationFn: async () => unwrap(await api.POST("/api/v1/workspaces/current/getting-started/dismiss")),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: GETTING_STARTED_KEY });
      then.onSuccess?.();
    },
    onError: then.onError,
  });
}

/** Accept the terms for the agency (spec D88). Nothing is sent: the API records its own version. */
export function useAcceptTerms(then: Then = {}) {
  const queryClient = useQueryClient();
  return useMutation({
    networkMode: "always",
    mutationFn: async () => unwrap(await api.POST("/api/v1/workspaces/current/terms")),
    onSuccess: (workspace) => {
      queryClient.setQueryData(WORKSPACE_KEY, workspace);
      then.onSuccess?.();
    },
    onError: then.onError,
  });
}

/** Ask for another look after a refusal. The state lives on the membership in /me, so that is read again too. */
export function useAskForReview(then: Then = {}) {
  const queryClient = useQueryClient();
  return useMutation({
    networkMode: "always",
    mutationFn: async () => unwrap(await api.POST("/api/v1/workspaces/current/advertising-review")),
    onSuccess: async (workspace) => {
      queryClient.setQueryData(WORKSPACE_KEY, workspace);
      await queryClient.invalidateQueries({ queryKey: ME_KEY });
      then.onSuccess?.();
    },
    onError: then.onError,
  });
}

/** Saves the workspace's settings. The answer is the workspace as it now is: a new name on
 * listings may have sent it back to waiting. The names and the advertising state are also on
 * the membership in /me, and a Get started step may now be done, so both are read again. */
export function useSaveWorkspace(then: { onSuccess?: (workspace: Workspace) => void } = {}) {
  const queryClient = useQueryClient();
  return useMutation({
    networkMode: "always",
    mutationFn: async (body: WorkspaceChanges) => unwrap(await api.PATCH("/api/v1/workspaces/current", { body })),
    onSuccess: async (workspace) => {
      queryClient.setQueryData(WORKSPACE_KEY, workspace);
      await Promise.all([queryClient.invalidateQueries({ queryKey: ME_KEY }), queryClient.invalidateQueries({ queryKey: GETTING_STARTED_KEY })]);
      then.onSuccess?.(workspace);
    },
  });
}
