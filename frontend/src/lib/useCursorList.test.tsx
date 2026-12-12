import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useCursorList } from "./useCursorList";

function Harness({ fetchPage }: { fetchPage: (cursor: string | null) => Promise<{ items: string[]; next_cursor: string | null }> }) {
  const list = useCursorList<string>(["harness"], fetchPage);
  if (list.isLoading) return <p>loading</p>;
  return (
    <div>
      <ul>{list.items.map((i) => <li key={i}>{i}</li>)}</ul>
      {list.hasMore && <button onClick={list.loadMore}>Load more</button>}
    </div>
  );
}

test("loads pages by cursor and stops when next_cursor is null", async () => {
  const seen: (string | null)[] = [];
  const fetchPage = async (cursor: string | null) => {
    seen.push(cursor);
    return cursor === null ? { items: ["a", "b"], next_cursor: "c2" } : { items: ["c"], next_cursor: null };
  };
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Harness fetchPage={fetchPage} />
    </QueryClientProvider>,
  );
  expect(await screen.findByText("a")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Load more" }));
  expect(await screen.findByText("c")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
  expect(seen).toEqual([null, "c2"]);
});
