import { MutationCache, QueryClient, type DefaultOptions } from "@tanstack/react-query";
import { ApiError } from "@/api/errors";
import { ME_KEY } from "@/auth/AuthProvider";
import { ACTIVITY_KEY } from "@/pages/activity/queries";
import { WORKSPACE_KEY } from "@/pages/agency/queries";

/** What the app gives every query unless the query says otherwise. Lists are not read again each
 * time the window is looked at; `/auth/me` alone asks for that (see AuthProvider). */
export const APP_QUERIES: DefaultOptions["queries"] = { retry: 1, refetchOnWindowFocus: false };

/** A write refused because the workspace was suspended a moment ago (spec D41, 8.4). */
const refusedAsSuspended = (error: unknown) => error instanceof ApiError && error.problem.status === 409 && error.problem.type === "workspace-suspended";

/** The app's query client. Any successful change (a payment, a status, an archive, a notice)
 * can add an activity line, so every mutation marks the activity timelines stale (spec 7b,
 * review ruling R7): the open timeline refetches, cached ones refetch when next shown.
 * A write that is refused because the workspace is suspended means what the screen says about
 * the workspace is out of date, so who the person is and the workspace are read again: the
 * banner and its reason then show with the refusal, without a reload (spec D66). */
export function createQueryClient(defaultOptions: DefaultOptions): QueryClient {
  const client: QueryClient = new QueryClient({
    defaultOptions,
    mutationCache: new MutationCache({
      onSuccess: () => {
        void client.invalidateQueries({ queryKey: ACTIVITY_KEY });
      },
      onError: (error) => {
        if (!refusedAsSuspended(error)) return;
        void client.invalidateQueries({ queryKey: ME_KEY });
        void client.invalidateQueries({ queryKey: WORKSPACE_KEY });
      },
    }),
  });
  return client;
}
