import { AGENTS_PAGE } from "./agents";
import { FRAME } from "./site";
import { isDraft, TERMS_PAGE, TERMS_VERSION } from "./terms";

/**
 * The pages with fixed text. One list feeds the footer of every page, the sitemap and
 * robots.txt, so a new page of this kind is added here and nowhere else in the site. (The
 * infrastructure routes each path to the site by its own list, `SITE_PATHS`.)
 */
export const STATIC_PAGES: readonly { path: string; label: string; footer: string }[] = [
  { path: AGENTS_PAGE.path, label: AGENTS_PAGE.title, footer: FRAME.footer.agentsHow },
  { path: TERMS_PAGE.path, label: TERMS_PAGE.title, footer: TERMS_PAGE.title },
];

/**
 * The pages with fixed text that search engines are asked to index, which is what the sitemap
 * lists. The terms are not one while they are a draft: a draft is not for search results. The
 * footer still links to them, since an agency reads them before it signs up.
 */
export function indexedPages(termsVersion: string = TERMS_VERSION): typeof STATIC_PAGES {
  return STATIC_PAGES.filter((p) => p.path !== TERMS_PAGE.path || !isDraft(termsVersion));
}
