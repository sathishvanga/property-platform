import createClient from "openapi-fetch";
import type { SiteConfig } from "@/config";
import type { components, paths } from "./schema";

type Schemas = components["schemas"];
export type SearchOut = Schemas["SearchOut"];
export type Card = Schemas["MarketplaceCardOut"];
export type Listing = Schemas["MarketplaceListingOut"];
export type Areas = Schemas["AreasOut"];
export type Location = Schemas["LocationOut"];
export type SitemapEntry = Schemas["SitemapEntryOut"];
export type ReportIn = Schemas["ReportIn"];
export type SearchQuery = NonNullable<paths["/api/v1/public/marketplace/search"]["get"]["parameters"]["query"]>;

export type FieldError = { loc: (string | number)[]; msg: string };
export type Problem = { status: number; title?: string; detail?: string | null; errors?: FieldError[] };
export type Result<T> = { ok: true; data: T } | { ok: false; problem: Problem };

/** The API could not be reached, timed out or failed (5xx): the site answers 503. */
export class ApiUnavailable extends Error {}

/** The API refused the visitor's address for now (429): the site answers 429, not 503. */
export class ApiRateLimited extends Error {}

/** The error for an API answer a page cannot use. */
export function apiFailure(what: string, problem: Problem): Error {
  return problem.status === 429 ? new ApiRateLimited(`${what} answered 429`) : new ApiUnavailable(`${what} answered ${problem.status}`);
}

const TIMEOUT_MS = 5000;
const PREFIX = "/api/v1/public/marketplace";

export type MarketplaceApi = ReturnType<typeof marketplaceApi>;

/**
 * Typed calls to the public marketplace API. `forwardedFor` is the X-Forwarded-For header the
 * site received (CloudFront and the load balancer append to it), passed on unchanged so the
 * API's per-IP limits and report hashes see the visitor, not the site.
 */
export function marketplaceApi(cfg: SiteConfig, forwardedFor: string | null) {
  // fetch is looked up per call so tests can replace it.
  const client = createClient<paths>({ baseUrl: cfg.apiUrl, fetch: (req) => globalThis.fetch(req) });
  const headers: Record<string, string> = forwardedFor ? { "X-Forwarded-For": forwardedFor } : {};

  async function call<T>(run: () => Promise<{ data?: T; error?: unknown; response: Response }>): Promise<Result<T>> {
    let result: { data?: T; error?: unknown; response: Response };
    try {
      result = await run();
    } catch (cause) {
      throw new ApiUnavailable("marketplace API unreachable", { cause });
    }
    if (result.response.status >= 500) throw new ApiUnavailable(`marketplace API answered ${result.response.status}`);
    if (result.response.ok && result.data !== undefined) return { ok: true, data: result.data };
    const body = (result.error ?? {}) as Partial<Problem>;
    return { ok: false, problem: { ...body, status: result.response.status } };
  }

  const signal = (ms: number = TIMEOUT_MS) => AbortSignal.timeout(ms);

  return {
    /** `timeoutMs`: a shorter limit for a search a page can do without. */
    search: (query: SearchQuery, timeoutMs?: number) =>
      call(() => client.GET(`${PREFIX}/search`, { params: { query }, headers, signal: signal(timeoutMs) })),
    listing: (slug: string) =>
      call(() => client.GET(`${PREFIX}/listings/{slug}`, { params: { path: { slug } }, headers, signal: signal() })),
    locations: (q: string) =>
      call(() => client.GET(`${PREFIX}/locations`, { params: { query: { q } }, headers, signal: signal() })),
    /** `timeoutMs`: a shorter limit for a page that can do without the areas. */
    areas: (timeoutMs?: number) => call(() => client.GET(`${PREFIX}/areas`, { headers, signal: signal(timeoutMs) })),
    sitemap: () => call(() => client.GET(`${PREFIX}/sitemap`, { headers, signal: signal() })),
    report: (body: ReportIn) =>
      call(() => client.POST(`${PREFIX}/reports`, { body, headers, signal: signal() })),
  };
}
