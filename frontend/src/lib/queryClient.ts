import { MutationCache, QueryClient, type DefaultOptions } from "@tanstack/react-query";
import { ACTIVITY_KEY } from "@/pages/activity/queries";

/** The app's query client. Any successful change (a payment, a status, an archive, a notice)
 * can add an activity line, so every mutation marks the activity timelines stale (spec 7b,
 * review ruling R7): the open timeline refetches, cached ones refetch when next shown. */
export function createQueryClient(defaultOptions: DefaultOptions): QueryClient {
  const client: QueryClient = new QueryClient({
    defaultOptions,
    mutationCache: new MutationCache({
      onSuccess: () => {
        void client.invalidateQueries({ queryKey: ACTIVITY_KEY });
      },
    }),
  });
  return client;
}
