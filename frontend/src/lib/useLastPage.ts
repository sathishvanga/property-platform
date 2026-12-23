import { useEffect } from "react";

type Page = { items: unknown[]; page: number; total: number; total_pages: number };

/** A page number past the end: the last row of the last page was removed a moment ago, or the
 * address is an old one. The API answers no rows with the real total, which would read as "there
 * is nothing here" over a list that has rows. This goes to the last page instead, and answers
 * true while it does, so the screen shows that it is loading and not an empty list. `current` is
 * false while the rows on the screen are still those of the page before. */
export function useLastPage(data: Page | undefined, current: boolean, goTo: (page: number) => void): boolean {
  const past = Boolean(data && current && data.items.length === 0 && data.total > 0 && data.page > 1);
  // Never forward and never to the same page, whatever the API says, so this cannot loop.
  const last = data ? Math.max(1, Math.min(data.total_pages, data.page - 1)) : 1;
  useEffect(() => {
    if (past) goTo(last);
    // `goTo` is made anew on every render of the page that calls this; `past` and `last` decide.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [past, last]);
  return past;
}
