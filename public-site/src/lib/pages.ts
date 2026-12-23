import { apiFailure, ApiRateLimited, ApiUnavailable, marketplaceApi, type Areas, type Location, type MarketplaceApi, type SearchQuery } from "@/api/client";
import { config, type SiteConfig } from "@/config";
import { AGENTS_PAGE } from "@/content/agents";
import { TERMS_PAGE } from "@/content/terms";
import { agentsBody } from "@/views/agents";
import { goneBody, GONE_TITLE, notFoundBody, rateLimitedBody, unavailableBody } from "@/views/errors";
import { html } from "@/views/html";
import { page } from "@/views/layout";
import { listingBody } from "@/views/listing";
import { reportForm, type ReportValues } from "@/views/report";
import { results, searchForm } from "@/views/search";
import { termsBody } from "@/views/terms";
import { apiFieldErrors, hasFilters, linkQuery, readState, toQuery, type FieldErrors } from "./query";
import { htmlResponse, NO_STORE, textResponse } from "./respond";
import { robotsTxt, sitemapXml } from "./sitemap";
import { listingJsonLd } from "./structured-data";

const SLUG = /^[A-Za-z0-9]{12}$/;
// The API rate-limit window: when to try again after a 429.
const RETRY_AFTER_SECONDS = "60";
// The API refuses higher page numbers; anything past the last page is redirected to it anyway.
const MAX_PAGE = 1000;
export const TOO_MANY_REPORTS = "Too many reports, please try again later";
export const REPORT_SENT = "Thank you. Your report has been sent to our team.";

type Ctx = { cfg: SiteConfig; api: MarketplaceApi };

function context(request: Request): Ctx {
  const cfg = config();
  return { cfg, api: marketplaceApi(cfg, request.headers.get("x-forwarded-for")) };
}

/** The API is down or failing: a 503 that nothing may cache. */
function unavailable(cfg: SiteConfig): Response {
  return htmlResponse(
    page(cfg, { title: "Temporarily unavailable", description: "Temporarily unavailable", canonicalPath: null, noindex: true }, unavailableBody()),
    503,
    NO_STORE,
  );
}

/** The API limited this visitor's address: a 429 that nothing may cache. */
function rateLimited(cfg: SiteConfig): Response {
  const r = htmlResponse(
    page(cfg, { title: "Too many requests", description: "Too many requests", canonicalPath: null, noindex: true }, rateLimitedBody()),
    429,
    NO_STORE,
  );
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

export function notFound(cfg: SiteConfig = config()): Response {
  return htmlResponse(
    page(cfg, { title: "Page not found", description: "Page not found", canonicalPath: null, noindex: true }, notFoundBody()),
    404,
  );
}

function gone(cfg: SiteConfig): Response {
  return htmlResponse(page(cfg, { title: GONE_TITLE, description: GONE_TITLE, canonicalPath: null, noindex: true }, goneBody()), 410);
}

async function areas(api: MarketplaceApi): Promise<Areas> {
  const result = await api.areas();
  if (!result.ok) throw apiFailure("areas", result.problem);
  return result.data;
}

export type Area = { town?: string; district?: string };

/** /to-rent, /to-rent/{town} and /to-rent/{town}/{district}. */
export function searchPage(request: Request, area: Area = {}): Promise<Response> {
  return guarded(request, async ({ cfg, api }) => {
    const all = await areas(api);
    const state = readState(new URL(request.url).searchParams);
    let title = "Homes to rent";
    let path = "/to-rent";
    let place: string | null = null;
    // Exact town (and district): `location` would also match other towns' area labels.
    const areaQuery: Pick<SearchQuery, "town" | "district"> = {};
    if (area.town) {
      const town = all.towns.find((t) => t.slug === area.town);
      const district = area.district ? town?.districts.find((d) => d.slug === area.district) : undefined;
      if (!town || (area.district && !district)) return notFound(cfg);
      place = district ? district.district : town.name;
      title = district ? `Homes to rent in ${district.district}, ${town.name}` : `Homes to rent in ${town.name}`;
      path = district ? `/to-rent/${town.slug}/${district.slug}` : `/to-rent/${town.slug}`;
      areaQuery.town = town.name;
      if (district) areaQuery.district = district.district;
    }
    // On an area page the area is the place searched; the form shows the other filters only.
    const formState = place ? { ...state, location: "", near: "" } : state;
    const { query: filters, errors } = toQuery(formState);
    const query: SearchQuery = { ...filters, ...areaQuery };
    if (query.page) query.page = Math.min(query.page, MAX_PAGE);
    let body = html``;
    let status = 200;
    let fieldErrors: FieldErrors = errors;
    if (Object.keys(errors).length) {
      status = 422;
    } else {
      const found = await api.search(query);
      if (found.ok) {
        const { page: asked, total_pages } = found.data;
        if (asked > total_pages) {
          const last = total_pages > 1 ? String(total_pages) : "";
          return new Response(null, { status: 302, headers: { location: `${path}${linkQuery(formState, { page: last })}`, "cache-control": NO_STORE } });
        }
        let suggestions: Location[] = [];
        if (found.data.total === 0 && !place && state.location.length >= 2) {
          const near = await api.locations(state.location.slice(0, 60));
          suggestions = near.ok ? near.data : [];
        }
        body = results(found.data, path, formState, suggestions);
      } else if (found.problem.status === 422) {
        status = 422;
        fieldErrors = apiFieldErrors(found.problem.errors);
      } else {
        throw apiFailure("search", found.problem);
      }
    }
    const doc = page(
      cfg,
      {
        title,
        description: `${title}: search homes from letting agents and private landlords.`,
        // Filtered pages point search engines at the plain page and are not indexed.
        canonicalPath: path,
        noindex: status !== 200 || hasFilters(formState),
      },
      html`<h1>${title}</h1>
${searchForm(path, formState, fieldErrors, all.towns.map((t) => t.name))}
${status === 200 ? body : html`<p class="notice" role="alert">Please check the highlighted search options.</p>`}`,
    );
    return htmlResponse(doc, status, status === 200 ? undefined : NO_STORE);
  });
}

/** /property/{slug}: the listing, or 410 when it is closed, taken down or unknown. */
export function listingPage(request: Request, slug: string): Promise<Response> {
  return guarded(request, async ({ cfg, api }) => {
    if (!SLUG.test(slug)) return gone(cfg);
    const found = await api.listing(slug);
    if (!found.ok) {
      if (found.problem.status === 410 || found.problem.status === 404) return gone(cfg);
      throw apiFailure("listing", found.problem);
    }
    const listing = found.data;
    const doc = page(
      cfg,
      {
        title: listing.headline,
        description: `${listing.headline} in ${listing.area_label}, ${listing.town}. ${listing.description}`.slice(0, 300),
        canonicalPath: `/property/${listing.slug}`,
        jsonLd: listingJsonLd(listing, cfg),
      },
      listingBody(listing, cfg, null),
    );
    return htmlResponse(doc);
  });
}

const EMPTY: ReportValues = { reason: "", note: "", contact_email: "" };

function reportResponse(
  cfg: SiteConfig,
  slug: string,
  headline: string,
  values: ReportValues,
  errors: FieldErrors,
  message: string | null,
  status: number,
): Response {
  const doc = page(
    cfg,
    { title: "Report this listing", description: "Report this listing", canonicalPath: null, noindex: true },
    reportForm(slug, headline, values, errors, message),
  );
  return htmlResponse(doc, status, NO_STORE);
}

/** GET /property/{slug}/report: the form (or the thank-you note after sending). */
export function reportPage(request: Request, slug: string): Promise<Response> {
  return guarded(request, async ({ cfg, api }) => {
    if (!SLUG.test(slug)) return gone(cfg);
    const found = await api.listing(slug);
    if (!found.ok) {
      if (found.problem.status === 410 || found.problem.status === 404) return gone(cfg);
      throw apiFailure("listing", found.problem);
    }
    if (new URL(request.url).searchParams.get("sent") === "1") {
      const doc = page(
        cfg,
        { title: "Report sent", description: "Report sent", canonicalPath: null, noindex: true },
        html`<h1>Report sent</h1><p class="notice" role="status">${REPORT_SENT}</p><p><a href="/property/${slug}">Back to the listing</a></p>`,
      );
      return htmlResponse(doc, 200, NO_STORE);
    }
    return reportResponse(cfg, slug, found.data.headline, EMPTY, {}, null, 200);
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
      const listing = await api.listing(slug);
      if (!listing.ok) {
        if (listing.problem.status === 410 || listing.problem.status === 404) return gone(cfg);
        throw apiFailure("listing", listing.problem);
      }
      const errors = { reason: "Choose what is wrong with the listing" };
      return reportResponse(cfg, slug, listing.data.headline, EMPTY, errors, null, 422);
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
    const listing = await api.listing(slug);
    const headline = listing.ok ? listing.data.headline : "";
    if (sent.problem.status === 429) return reportResponse(cfg, slug, headline, values, {}, TOO_MANY_REPORTS, 429);
    if (sent.problem.status === 422) {
      const errors = apiFieldErrors(sent.problem.errors);
      if (!values.reason) errors.reason = "Choose what is wrong with the listing";
      return reportResponse(cfg, slug, headline, values, errors, null, 422);
    }
    throw new ApiUnavailable(`report answered ${sent.problem.status}`);
  });
}

/** /for-letting-agents. Fixed text and no API call, so it answers even when the API is down. */
export function agentsPage(cfg: SiteConfig = config()): Response {
  const { title, description, path } = AGENTS_PAGE;
  return htmlResponse(page(cfg, { title, description, canonicalPath: path }, agentsBody(cfg)));
}

/** /terms. Fixed text and no API call, so it answers even when the API is down. */
export function termsPage(cfg: SiteConfig = config()): Response {
  const { title, description, path } = TERMS_PAGE;
  return htmlResponse(page(cfg, { title, description, canonicalPath: path }, termsBody()));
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
