import type { Areas, SitemapEntry } from "@/api/client";
import type { SiteConfig } from "@/config";
import { STATIC_PAGES } from "@/content/static-pages";
import { ASSET_ROOT } from "@/lib/assets";
import { escapeHtml } from "@/views/html";

// One sitemap file holds at most 50,000 URLs (sitemaps.org); the newest listings are kept.
const MAX_URLS = 50_000;

export function sitemapXml(cfg: SiteConfig, areas: Areas, listings: SitemapEntry[]): string {
  const entries: { path: string; lastmod?: string }[] = [{ path: "/to-rent" }, ...STATIC_PAGES.map(({ path }) => ({ path }))];
  for (const town of areas.towns) {
    entries.push({ path: `/to-rent/${town.slug}` });
    for (const d of town.districts) entries.push({ path: `/to-rent/${town.slug}/${d.slug}` });
  }
  for (const l of listings) entries.push({ path: `/property/${l.slug}`, lastmod: l.updated_at });
  const urls = entries
    .slice(0, MAX_URLS)
    .map((e) => {
      const lastmod = e.lastmod ? `<lastmod>${escapeHtml(e.lastmod)}</lastmod>` : "";
      return `<url><loc>${escapeHtml(cfg.siteUrl + e.path)}</loc>${lastmod}</url>`;
    })
    .join("\n");
  return `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls}\n</urlset>\n`;
}

/**
 * Open to search engines: search and area pages, listings, the pages with fixed text (for
 * letting agents, terms of use) and the site's own files. Everything else on the domain is not.
 */
export function robotsTxt(cfg: SiteConfig): string {
  return [
    "User-agent: *",
    "Allow: /to-rent",
    "Allow: /property/",
    ...STATIC_PAGES.map(({ path }) => `Allow: ${path}`),
    // The stylesheet, script and fonts: a search engine needs them to see a page as people do.
    `Allow: ${ASSET_ROOT}/`,
    "Disallow: /property/*/report",
    "Disallow: /",
    "",
    `Sitemap: ${cfg.siteUrl}/sitemap.xml`,
    "",
  ].join("\n");
}
