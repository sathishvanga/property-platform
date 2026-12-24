import { useEffect } from "react";

const MAX_PAGE = 10_000; // the largest page number the API's lists accept

/** The page a list's address asks for. One larger than the API accepts (typed by hand) is asked
 * for as the largest it does, so it is past the end like any other and goes to the last page. */
export const pageFrom = (params: URLSearchParams) => Math.min(MAX_PAGE, Math.max(1, Math.floor(Number(params.get("page"))) || 1));

type Page = { items: unknown[]; page: number; total: number; total_pages: number };

/** A page number past the end: the last row of the last page was removed a moment ago, or the
 * address is an old one. The API answers no rows with the real total, which would read as "there
 * is nothing here" over a list that has rows. This goes to the last page instead, and answers
 * true for as long as that empty answer is what the screen holds (also while the last page is
 * on its way and the empty answer is kept as a placeholder), so the screen shows that it is
 * loading and never an empty list. `current` is false while the rows held are those of the page
 * before: the move is made only on an answer for the page that was asked for. */
export function useLastPage(data: Page | undefined, current: boolean, goTo: (page: number) => void): boolean {
  const past = Boolean(data && data.items.length === 0 && data.total > 0 && data.page > 1);
  // Never forward and never to the same page, whatever the API says, so this cannot loop.
  const last = data ? Math.max(1, Math.min(data.total_pages, data.page - 1)) : 1;
  const move = past && current;
  useEffect(() => {
    if (move) goTo(last);
    // `goTo` is made anew on every render of the page that calls this; `move` and `last` decide.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [move, last]);
  return past;
}
