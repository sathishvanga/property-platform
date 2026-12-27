import {
  apiFailure,
  ApiRateLimited,
  ApiUnavailable,
  marketplaceApi,
  type Areas,
  type Card,
  type Listing,
  type Location,
  type MarketplaceApi,
  type SearchOut,
  type SearchQuery,
} from "@/api/client";
import { config, type SiteConfig } from "@/config";
import { AGENTS_PAGE } from "@/content/agents";
import { ERROR_PAGES } from "@/content/errors";
import { HOME_PAGE } from "@/content/home";
import { REPORT_PAGE } from "@/content/report";
import { SEARCH_PAGE } from "@/content/search";
import { isDraft, TERMS_PAGE, TERMS_VERSION } from "@/content/terms";
import { agentsBody } from "@/views/agents";
import { goneBody, notFoundBody, rateLimitedBody, unavailableBody } from "@/views/errors";
import { today } from "@/views/format";
import { byCount, homeBody } from "@/views/home";
import { page, type PageOptions } from "@/views/layout";
import { listingBody } from "@/views/listing";
import type { TownLink } from "@/views/parts";
import { reportForm, reportSent, type ReportValues } from "@/views/report";
import { headingText, searchBody, type SearchView } from "@/views/search";
import { termsBody } from "@/views/terms";
import { apiFieldErrors, DEFAULT_RADIUS, hasFilters, isFullPostcode, isSearch, linkQuery, readState, toQuery, type FieldErrors } from "./query";
import { htmlResponse, NO_STORE, textResponse } from "./respond";
import { robotsTxt, sitemapXml } from "./sitemap";
import { listingJsonLd } from "./structured-data";

const SLUG = /^[A-Za-z0-9]{12}$/;
// The API rate-limit window: when to try again after a 429.
const RETRY_AFTER_SECONDS = "60";
// The API refuses higher page numbers; anything past the last page is redirected to it anyway.
const MAX_PAGE = 1000;
// Homes shown under "More homes in {town}" on a property page.
const MORE_HOMES = 3;
// How long a property page waits for those homes before it is sent without them.
export const MORE_HOMES_TIMEOUT_MS = 1500;
export const TOO_MANY_REPORTS = REPORT_PAGE.tooMany;
export const REPORT_SENT = REPORT_PAGE.sent.lede;

type Ctx = { cfg: SiteConfig; api: MarketplaceApi };

function context(request: Request): Ctx {
  const cfg = config();
  return { cfg, api: marketplaceApi(cfg, request.headers.get("x-forwarded-for")) };
}

function errorPage(cfg: SiteConfig, title: string, body: ReturnType<typeof goneBody>, extra: Partial<PageOptions> = {}) {
  return page(cfg, { title, description: title, canonicalPath: null, noindex: true, ...extra }, body);
}

/** The API is down or failing: a 503 that nothing may cache. */
function unavailable(cfg: SiteConfig): Response {
  return htmlResponse(errorPage(cfg, ERROR_PAGES.unavailable.title, unavailableBody()), 503, NO_STORE);
}

/** The API limited this visitor's address: a 429 that nothing may cache. */
function rateLimited(cfg: SiteConfig): Response {
  const r = htmlResponse(errorPage(cfg, ERROR_PAGES.rateLimited.title, rateLimitedBody()), 429, NO_STORE);
  r.headers.set("retry-after", RETRY_AFTER_SECONDS);
  return r;
}

async function guarded(request: Request, run: (ctx: Ctx) => Promise<Response>): Promise<Response> {
  const ctx = context(request);
  try {
    return await run(ctx);
  } catch (error) {
    if (error instanceof ApiRateLimited) return rateLimited(ctx.cfg);
    if (error instanceof ApiUnavailable) return unavailable(ctx.cfg);
    throw error;
  }
}

/** Towns for the footer and the quick links: the ones with the most homes first. */
function townLinks(areas: Areas): TownLink[] {
  return byCount(areas.towns).map(({ name, slug, count }) => ({ name, slug, count }));
}

export function notFound(cfg: SiteConfig = config(), towns: readonly TownLink[] = []): Response {
  return htmlResponse(errorPage(cfg, ERROR_PAGES.notFound.title, notFoundBody(towns), { towns }), 404);
}

function gone(cfg: SiteConfig): Response {
  return htmlResponse(errorPage(cfg, ERROR_PAGES.gone.title, goneBody(), { current: "rent" }), 410);
}

async function areas(api: MarketplaceApi): Promise<Areas> {
  const result = await api.areas();
  if (!result.ok) throw apiFailure("areas", result.problem);
  return result.data;
}

export type Area = { town?: string; district?: string };

/**
 * `/to-rent`: the home page when the address carries no search, the results when it does.
 * (`/to-rent?sort=newest` is every home, newest first.)
 */
export function toRentPage(request: Request): Promise<Response> {
  return isSearch(new URL(request.url).searchParams) ? searchPage(request) : homePage(request);
}

/**
 * The home page: the areas with homes and the newest homes, from two API calls. Neither needs
 * the other's answer, so they are made at the same time.
 */
function homePage(request: Request): Promise<Response> {
  return guarded(request, async ({ cfg, api }) => {
    const [all, found] = await Promise.all([areas(api), api.search({ sort: "newest" })]);
    if (!found.ok) throw apiFailure("search", found.problem);
    const { title, description } = HOME_PAGE;
    const doc = page(
      cfg,
      { title, description, canonicalPath: "/to-rent", towns: townLinks(all) },
      homeBody({ areas: all, newest: found.data.items, total: found.data.total, day: today() }),
    );
    return htmlResponse(doc);
  });
}

function sameName(a: string, b: string): boolean {
  return a.trim().replace(/\s+/g, " ").toLowerCase() === b.trim().replace(/\s+/g, " ").toLowerCase();
}

/** The results: `/to-rent` with a search, `/to-rent/{town}` and `/to-rent/{town}/{district}`. */
export function searchPage(request: Request, area: Area = {}): Promise<Response> {
  return guarded(request, async ({ cfg, api }) => {
    const all = await areas(api);
    const towns = townLinks(all);
    const params = new URL(request.url).searchParams;
    const state = readState(params);
    let path = "/to-rent";
    let town: SearchView["town"] = null;
    let district: SearchView["district"] = null;
    const areaPage = Boolean(area.town);
    if (!areaPage && !state.near && isFullPostcode(state.location)) {
      params.set("near", state.location);
      params.delete("location");
      return new Response(null, { status: 302, headers: { location: `/to-rent?${params}`, "cache-control": NO_STORE } });
    }
    // Exact town (and district): `location` would also match other towns' area labels.
    const areaQuery: Pick<SearchQuery, "town" | "district"> = {};
    if (area.town) {
      town = all.towns.find((t) => t.slug === area.town) ?? null;
      district = area.district ? (town?.districts.find((d) => d.slug === area.district) ?? null) : null;
      if (!town || (area.district && !district)) return notFound(cfg, towns);
      path = district ? `/to-rent/${town.slug}/${district.slug}` : `/to-rent/${town.slug}`;
      areaQuery.town = town.name;
      if (district) areaQuery.district = district.district;
    }
    // On an area page the area is the place searched; the form shows the other filters only.
    // A distance means something only beside a place to search near (the form always sends its
    // select), and the usual distance is the same as none.
    const radius = !areaPage && state.near && state.radius_miles !== DEFAULT_RADIUS ? state.radius_miles : "";
    const formState = areaPage ? { ...state, location: "", near: "", radius_miles: "" } : { ...state, radius_miles: radius };
    // A typed place that names a town we have gets that town's districts.
    if (!areaPage && formState.location) town = all.towns.find((t) => sameName(t.name, formState.location)) ?? null;
    const { query: filters, errors } = toQuery(formState);
    const query: SearchQuery = { ...filters, ...areaQuery };
    if (query.page) query.page = Math.min(query.page, MAX_PAGE);
    let out: SearchOut | null = null;
    let status = 200;
    let fieldErrors: FieldErrors = errors;
    let suggestions: Location[] = [];
    if (Object.keys(errors).length) {
      status = 422;
    } else {
      const found = await api.search(query);
      if (found.ok) {
        const { page: asked, total_pages } = found.data;
        if (asked > total_pages) {
          const last = total_pages > 1 ? String(total_pages) : "";
          const back = linkQuery(formState, { page: last }) || (areaPage ? "" : "?sort=newest");
          return new Response(null, { status: 302, headers: { location: `${path}${back}`, "cache-control": NO_STORE } });
        }
        if (found.data.total === 0 && !areaPage && !town && state.location.length >= 2) {
          const near = await api.locations(state.location.slice(0, 60));
          suggestions = near.ok ? near.data : [];
        }
        out = found.data;
      } else if (found.problem.status === 422) {
        status = 422;
        fieldErrors = apiFieldErrors(found.problem.errors);
      } else {
        throw apiFailure("search", found.problem);
      }
    }
    const view: SearchView = {
      path,
      state: formState,
      errors: fieldErrors,
      areas: all,
      town,
      district,
      areaPage,
      nearAsked: params.has("near"),
      out,
      suggestions,
      day: today(),
    };
    const title = headingText(view);
    // Only an area page with no filter is indexed. Results on `/to-rent` never are (the plain
    // address is the home page), nor a filtered area page, nor a search that could not be run.
    const noindex = status !== 200 || !areaPage || hasFilters(formState);
    const doc = page(
      cfg,
      {
        title,
        description: SEARCH_PAGE.description(title),
        // A page that asks not to be indexed names no canonical page: "this is a copy of that
        // page" and "do not index this" contradict each other, and on `/to-rent` the other
        // page would be the home page, the one page that must stay indexed. An indexed area
        // page names the plain area page (itself, or itself without `page` and `sort`).
        canonicalPath: noindex ? null : path,
        noindex,
        current: "rent",
        towns,
      },
      searchBody(view),
    );
    return htmlResponse(doc, status, status === 200 ? undefined : NO_STORE);
  });
}

async function listingOr410(api: MarketplaceApi, slug: string): Promise<Listing | null> {
  const found = await api.listing(slug);
  if (found.ok) return found.data;
  if (found.problem.status === 410 || found.problem.status === 404) return null;
  throw apiFailure("listing", found.problem);
}

/**
 * Other homes in the same town, newest first. A decoration: when the call fails, is limited or
 * takes longer than `MORE_HOMES_TIMEOUT_MS` the property page is shown without it. (The call
 * needs the listing's town, so it cannot start before the listing has arrived.)
 */
async function moreHomes(api: MarketplaceApi, listing: Listing): Promise<Card[]> {
  try {
    const found = await api.search({ town: listing.town, sort: "newest" }, MORE_HOMES_TIMEOUT_MS);
    if (!found.ok) return [];
    return found.data.items.filter((c) => c.slug !== listing.slug).slice(0, MORE_HOMES);
  } catch {
    return [];
  }
}

/**
 * The places with an area page, for a property page's links and footer. A decoration like
 * "more homes", with the same short limit: when the call fails, is limited or is too slow the
 * page is shown with links that search instead (`placeHrefs`).
 */
async function areasOrNone(api: MarketplaceApi): Promise<Areas | null> {
  try {
    const result = await api.areas(MORE_HOMES_TIMEOUT_MS);
    return result.ok ? result.data : null;
  } catch {
    return null;
  }
}

/** /property/{slug}: the listing, or 410 when it is closed, taken down or unknown. */
export function listingPage(request: Request, slug: string): Promise<Response> {
  return guarded(request, async ({ cfg, api }) => {
    if (!SLUG.test(slug)) return gone(cfg);
    const listing = await listingOr410(api, slug);
    if (!listing) return gone(cfg);
    // The two calls the page can do without, made at the same time once the listing is known.
    const [more, all] = await Promise.all([moreHomes(api, listing), areasOrNone(api)]);
    const doc = page(
      cfg,
      {
        title: listing.headline,
        description: `${listing.headline} in ${listing.area_label}, ${listing.town}. ${listing.description}`.slice(0, 300),
        canonicalPath: `/property/${listing.slug}`,
        jsonLd: listingJsonLd(listing, cfg),
        current: "rent",
        bodyClass: "has-actbar",
        // Towns from the areas only: the listing's own town may be one its advertiser typed.
        towns: all ? townLinks(all) : [],
      },
      listingBody({ listing, cfg, day: today(), more, areas: all }),
    );
    return htmlResponse(doc);
  });
}

const EMPTY: ReportValues = { reason: "", note: "", contact_email: "" };

function reportResponse(
  cfg: SiteConfig,
  slug: string,
  listing: Listing | null,
  values: ReportValues,
  errors: FieldErrors,
  message: string | null,
  status: number,
): Response {
  const title = REPORT_PAGE.title;
  const doc = page(cfg, { title, description: title, canonicalPath: null, noindex: true, current: "rent" }, reportForm(listing, slug, values, errors, message));
  return htmlResponse(doc, status, NO_STORE);
}

/** GET /property/{slug}/report: the form (or the thank-you note after sending). */
export function reportPage(request: Request, slug: string): Promise<Response> {
  return guarded(request, async ({ cfg, api }) => {
    if (!SLUG.test(slug)) return gone(cfg);
    const listing = await listingOr410(api, slug);
    if (!listing) return gone(cfg);
    if (new URL(request.url).searchParams.get("sent") === "1") {
      const title = REPORT_PAGE.sent.title;
      const doc = page(cfg, { title, description: title, canonicalPath: null, noindex: true, current: "rent" }, reportSent(listing, slug));
      return htmlResponse(doc, 200, NO_STORE);
    }
    return reportResponse(cfg, slug, listing, EMPTY, {}, null, 200);
  });
}

/** POST /property/{slug}/report: a plain form post, passed to the API, then redirected. */
export function submitReport(request: Request, slug: string): Promise<Response> {
  return guarded(request, async ({ cfg, api }) => {
    if (!SLUG.test(slug)) return gone(cfg);
    let form: FormData;
    try {
      form = await request.formData();
    } catch {
      // Not a form post (wrong content type or a broken body): show the form again.
      const listing = await listingOr410(api, slug);
      if (!listing) return gone(cfg);
      return reportResponse(cfg, slug, listing, EMPTY, { reason: REPORT_PAGE.chooseReason }, null, 422);
    }
    const text = (k: string) => String(form.get(k) ?? "").trim();
    const values: ReportValues = { reason: text("reason"), note: text("note"), contact_email: text("contact_email") };
    const sent = await api.report({
      slug,
      reason: values.reason as never,
      note: values.note || null,
      contact_email: values.contact_email || null,
      website: text("website") || null,
    });
    if (sent.ok) {
      return new Response(null, { status: 303, headers: { location: `/property/${slug}/report?sent=1`, "cache-control": NO_STORE } });
    }
    if (sent.problem.status === 410) return gone(cfg);
    const found = await api.listing(slug);
    const listing = found.ok ? found.data : null;
    if (sent.problem.status === 429) return reportResponse(cfg, slug, listing, values, {}, TOO_MANY_REPORTS, 429);
    if (sent.problem.status === 422) {
      const errors = apiFieldErrors(sent.problem.errors);
      if (!values.reason) errors.reason = REPORT_PAGE.chooseReason;
      if (errors.contact_email) errors.contact_email = REPORT_PAGE.badEmail;
      if (errors.note) errors.note = REPORT_PAGE.badNote;
      return reportResponse(cfg, slug, listing, values, errors, null, 422);
    }
    throw new ApiUnavailable(`report answered ${sent.problem.status}`);
  });
}

/** /for-letting-agents. Fixed text and no API call, so it answers even when the API is down. */
export function agentsPage(cfg: SiteConfig = config()): Response {
  const { title, description, path } = AGENTS_PAGE;
  return htmlResponse(page(cfg, { title, description, canonicalPath: path, current: "agents" }, agentsBody(cfg)));
}

/**
 * /terms. Fixed text and no API call, so it answers even when the API is down. While the
 * version says the text is a draft the page asks not to be indexed (and so names no canonical
 * page); with the final version it is indexed again with no other change.
 */
export function termsPage(cfg: SiteConfig = config(), version: string = TERMS_VERSION): Response {
  const { title, description, path } = TERMS_PAGE;
  const draft = isDraft(version);
  return htmlResponse(page(cfg, { title, description, canonicalPath: draft ? null : path, noindex: draft }, termsBody(version)));
}

/** sitemap.xml: the search page, the pages with fixed text, every area page with live listings and every listing. */
export function sitemap(request: Request): Promise<Response> {
  return guarded(request, async ({ cfg, api }) => {
    // Two calls, not a walk through the search pages (which spent the visitor's public limit).
    const all = await areas(api);
    const found = await api.sitemap();
    if (!found.ok) throw apiFailure("sitemap", found.problem);
    return textResponse(sitemapXml(cfg, all, found.data.listings), "application/xml; charset=utf-8");
  });
}

export function robots(): Response {
  return textResponse(robotsTxt(config()), "text/plain; charset=utf-8");
}
