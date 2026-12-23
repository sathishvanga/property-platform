import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";

export const WORKSPACE_KEY = ["workspace", "current"] as const;

/** The active workspace. `details` is filled only for people who hold `workspace.manage`. */
export function useWorkspace(enabled = true) {
  return useQuery({
    queryKey: WORKSPACE_KEY,
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/workspaces/current")),
  });
}
