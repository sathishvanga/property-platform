import type { Areas } from "@/api/client";
import type { SiteConfig } from "@/config";
import { escapeHtml } from "@/views/html";

export function sitemapXml(cfg: SiteConfig, areas: Areas, slugs: string[]): string {
  const paths = ["/to-rent"];
  for (const town of areas.towns) {
    paths.push(`/to-rent/${town.slug}`);
    for (const d of town.districts) paths.push(`/to-rent/${town.slug}/${d.slug}`);
  }
  for (const slug of slugs) paths.push(`/property/${slug}`);
  const urls = paths.map((p) => `<url><loc>${escapeHtml(cfg.siteUrl + p)}</loc></url>`).join("\n");
  return `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls}\n</urlset>\n`;
}

/** Public pages are open to search engines; everything else on the domain is not. */
export function robotsTxt(cfg: SiteConfig): string {
  return [
    "User-agent: *",
    "Allow: /to-rent",
    "Allow: /property/",
    "Disallow: /property/*/report",
    "Disallow: /",
    "",
    `Sitemap: ${cfg.siteUrl}/sitemap.xml`,
    "",
  ].join("\n");
}
