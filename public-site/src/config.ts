/** Server-side settings. The site holds no secrets: only addresses. */
export type SiteConfig = {
  /** The marketplace API, reached over the internal network (compose or Cloud Map). */
  apiUrl: string;
  /** This site's public origin, for canonical URLs, the sitemap and structured data. */
  siteUrl: string;
  /** Where the existing app serves `/apply/{slug}` (the same origin in AWS). */
  appUrl: string;
  /** Year of the ONS Postcode Directory release, for the attribution in the footer. */
  postcodeDataYear: string;
};

function trimSlash(value: string): string {
  return value.replace(/\/+$/, "");
}

export function config(env: NodeJS.ProcessEnv = process.env): SiteConfig {
  const siteUrl = trimSlash(env.SITE_URL ?? "http://localhost:3000");
  return {
    apiUrl: trimSlash(env.MARKETPLACE_API_URL ?? "http://localhost:8000"),
    siteUrl,
    appUrl: trimSlash(env.APP_URL ?? siteUrl),
    postcodeDataYear: env.POSTCODE_DATA_YEAR ?? String(new Date().getFullYear()),
  };
}
