import { useInfiniteQuery } from "@tanstack/react-query";

export function useCursorList<T>(
  key: unknown[],
  fetchPage: (cursor: string | null) => Promise<{ items: T[]; next_cursor: string | null }>,
): { items: T[]; isLoading: boolean; error: unknown; hasMore: boolean; loadMore: () => void; isLoadingMore: boolean; refetch: () => void } {
  const query = useInfiniteQuery({
    queryKey: key,
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => fetchPage(pageParam),
    getNextPageParam: (last) => last.next_cursor ?? null,
  });
  return {
    items: (query.data?.pages ?? []).flatMap((p) => p.items),
    isLoading: query.isPending,
    error: query.error,
    hasMore: query.hasNextPage,
    loadMore: () => void query.fetchNextPage(),
    isLoadingMore: query.isFetchingNextPage,
    refetch: () => void query.refetch(),
  };
}
