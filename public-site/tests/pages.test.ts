import { afterAll, beforeAll, beforeEach, describe, expect, test } from "vitest";
import { GET as areaPage } from "@/app/to-rent/[town]/route";
import { GET as districtPage } from "@/app/to-rent/[town]/[district]/route";
import { GET as searchRoute } from "@/app/to-rent/route";
import { GET as listingRoute } from "@/app/property/[slug]/route";
import { GET as reportGet, POST as reportPost } from "@/app/property/[slug]/report/route";
import { GET as sitemapRoute } from "@/app/sitemap.xml/route";
import { GET as robotsRoute } from "@/app/robots.txt/route";
import { GET as anyOther } from "@/app/[...path]/route";
import { AREAS, CARD, FakeApi, GONE, LISTING, PHOTO, paths, searchOut } from "./fake-api";

const api = new FakeApi();
const SITE = "https://homes.example.com";
const XFF = "203.0.113.9, 130.176.0.1";

beforeAll(async () => {
  process.env.MARKETPLACE_API_URL = await api.start();
  process.env.SITE_URL = SITE;
  process.env.APP_URL = "https://app.example.com";
  process.env.POSTCODE_DATA_YEAR = "2026";
});
afterAll(() => api.stop());
beforeEach(() => {
  api.reset();
  api.on("GET", paths.areas, { status: 200, body: AREAS });
});

function req(path: string, init: RequestInit = {}): Request {
  return new Request(`${SITE}${path}`, { ...init, headers: { "x-forwarded-for": XFF, ...(init.headers ?? {}) } });
}
const params = <T>(value: T) => ({ params: Promise.resolve(value) });

function noScriptsOrCookies(r: Response, body: string): void {
  expect(r.headers.get("set-cookie")).toBeNull();
  expect(body.replace(/<script type="application\/ld\+json">[\s\S]*?<\/script>/g, "")).not.toMatch(/<script/i);
}

describe("search pages", () => {
  test("/to-rent lists results with filters kept in the query string", async () => {
    api.on("GET", paths.search, { status: 200, body: searchOut([CARD], 1, 30, 2) });
    const r = await searchRoute(req("/to-rent?location=Leeds&furnishing=furnished"));
    const body = await r.text();
    expect(r.status).toBe(200);
    expect(r.headers.get("cache-control")).toBe("public, max-age=60");
    noScriptsOrCookies(r, body);
    expect(body).toContain("<title>Homes to rent | Property Platform</title>");
    expect(body).toContain(`<link rel="canonical" href="${SITE}/to-rent">`);
    expect(body).toContain('<meta name="robots" content="noindex">'); // filtered pages are not indexed
    expect(body).toContain('<form class="search" method="get" action="/to-rent"');
    expect(body).toContain('<a href="/property/k3J9xQ2mP0aZ">Bright two-bed flat near the park</a>');
    expect(body).toContain("£1,450 a month");
    expect(body).toContain('href="/to-rent?location=Leeds&amp;page=2&amp;furnishing=furnished" rel="next"');
    expect(body).toContain("Contains OS data &copy; Crown copyright and database right 2026.");
    const search = api.seen.find((s) => s.path === paths.search);
    expect(search?.query.get("location")).toBe("Leeds");
    expect(search?.query.getAll("furnishing")).toEqual(["furnished"]);
    expect(search?.headers["x-forwarded-for"]).toBe(XFF);
  });

  test("the stylesheet is not HTML-escaped, so the font applies", async () => {
    api.on("GET", paths.search, { status: 200, body: searchOut([CARD]) });
    const body = await (await searchRoute(req("/to-rent"))).text();
    const style = body.match(/<style>([\s\S]*?)<\/style>/)?.[1] ?? "";
    expect(style).toContain('font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif');
    expect(style).not.toMatch(/&(quot|amp|lt|gt|#39);/);
  });

  test("the plain search page can be indexed", async () => {
    api.on("GET", paths.search, { status: 200, body: searchOut([CARD]) });
    const body = await (await searchRoute(req("/to-rent"))).text();
    expect(body).not.toContain("noindex");
  });

  test("API field errors are shown beside the filter", async () => {
    api.on("GET", paths.search, {
      status: 422,
      body: { type: "validation-error", status: 422, errors: [{ loc: ["query", "near"], msg: "We couldn't find that postcode or place" }] },
    });
    const r = await searchRoute(req("/to-rent?near=Nowhere"));
    const body = await r.text();
    expect(r.status).toBe(422);
    expect(r.headers.get("cache-control")).toBe("no-store");
    expect(body).toContain('<input id="near" name="near" value="Nowhere" aria-describedby="near-error" aria-invalid="true">');
    expect(body).toContain('<p class="error" id="near-error">We couldn&#39;t find that postcode or place</p>');
  });

  test("a page past the last goes to the last page, keeping the filters", async () => {
    api.on("GET", paths.search, { status: 200, body: searchOut([], 999, 30, 2) });
    const r = await searchRoute(req("/to-rent?location=Leeds&page=999"));
    expect(r.status).toBe(302);
    expect(r.headers.get("location")).toBe("/to-rent?location=Leeds&page=2");
    expect(r.headers.get("cache-control")).toBe("no-store");
  });

  test("a page number beyond what the API accepts is treated the same", async () => {
    api.on("GET", paths.search, { status: 200, body: searchOut([], 1000, 1, 1) });
    const r = await searchRoute(req("/to-rent?page=5000"));
    expect(r.status).toBe(302);
    expect(r.headers.get("location")).toBe("/to-rent");
    expect(api.seen.find((s) => s.path === paths.search)?.query.get("page")).toBe("1000");
  });

  test("numbers are checked before calling the API", async () => {
    const r = await searchRoute(req("/to-rent?min_beds=two"));
    expect(r.status).toBe(422);
    expect(await r.text()).toContain("Enter a whole number");
    expect(api.seen.some((s) => s.path === paths.search)).toBe(false);
  });

  test("no results suggests places that have homes", async () => {
    api.on("GET", paths.search, { status: 200, body: searchOut([]) });
    api.on("GET", paths.locations, { status: 200, body: [{ kind: "town", name: "Leeds" }] });
    const body = await (await searchRoute(req("/to-rent?location=Lee"))).text();
    expect(body).toContain("No homes match your search");
    expect(body).toContain('<a href="/to-rent?location=Leeds">Leeds</a>');
  });

  test("area pages exist only for areas with live listings", async () => {
    api.on("GET", paths.search, { status: 200, body: searchOut([CARD]) });
    const town = await areaPage(req("/to-rent/leeds"), params({ town: "leeds" }));
    const body = await town.text();
    expect(town.status).toBe(200);
    expect(body).toContain("<h1>Homes to rent in Leeds</h1>");
    expect(body).toContain(`<link rel="canonical" href="${SITE}/to-rent/leeds">`);
    // Town only: `location` would also match listings elsewhere whose area label is "Leeds".
    const townQuery = api.seen.find((s) => s.path === paths.search)?.query;
    expect([townQuery?.get("town"), townQuery?.get("location"), townQuery?.get("district")]).toEqual(["Leeds", null, null]);
    api.seen.length = 0;
    const district = await districtPage(req("/to-rent/leeds/ls6"), params({ town: "leeds", district: "ls6" }));
    expect(district.status).toBe(200);
    const districtQuery = api.seen.find((s) => s.path === paths.search)?.query;
    expect([districtQuery?.get("town"), districtQuery?.get("district"), districtQuery?.get("location")]).toEqual(["Leeds", "LS6", null]);
    expect(await district.text()).toContain("Homes to rent in LS6, Leeds");
    expect((await areaPage(req("/to-rent/york"), params({ town: "york" }))).status).toBe(404);
    expect((await districtPage(req("/to-rent/leeds/ls1"), params({ town: "leeds", district: "ls1" }))).status).toBe(404);
  });
});

describe("listing page", () => {
  test("shows the listing with deposit, apply link, report link and structured data", async () => {
    api.on("GET", paths.listing(LISTING.slug), { status: 200, body: LISTING });
    const r = await listingRoute(req(`/property/${LISTING.slug}`), params({ slug: LISTING.slug }));
    const body = await r.text();
    expect(r.status).toBe(200);
    expect(r.headers.get("cache-control")).toBe("public, max-age=60");
    noScriptsOrCookies(r, body);
    expect(body).toContain("<title>Bright two-bed flat near the park | Property Platform</title>");
    expect(body).toMatch(/<meta name="description" content="Bright two-bed flat near the park in Headingley, Leeds\. /);
    expect(body).toContain(`<link rel="canonical" href="${SITE}/property/k3J9xQ2mP0aZ">`);
    expect(body).toContain("<dt>Deposit</dt><dd>£1,500</dd>");
    expect(body).toContain("A bright flat &lt;b&gt;with&lt;/b&gt; a balcony.");
    expect(body).toContain('href="https://app.example.com/apply/k3J9xQ2mP0aZ">Apply for this home</a>');
    expect(body).toContain('href="https://app.example.com/apply/k3J9xQ2mP0aZ#viewing">Request a viewing</a>');
    expect(body).toContain('href="/property/k3J9xQ2mP0aZ/report"');
    expect(body).toContain("Around LS6, Leeds");
    const ld = JSON.parse(body.match(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/)?.[1] ?? "{}");
    expect(ld["@type"]).toBe("RealEstateListing");
    expect(ld.url).toBe(`${SITE}/property/k3J9xQ2mP0aZ`);
    expect(ld.offers).toMatchObject({ price: 1450, priceCurrency: "GBP" });
    expect(ld.contentLocation.address).toEqual({ "@type": "PostalAddress", addressLocality: "Leeds", postalCode: "LS6", addressCountry: "GB" });
  });

  test("a listing not accepting applications offers neither apply nor a viewing", async () => {
    api.on("GET", paths.listing(LISTING.slug), { status: 200, body: { ...LISTING, accepting_applications: false } });
    const r = await listingRoute(req(`/property/${LISTING.slug}`), params({ slug: LISTING.slug }));
    const body = await r.text();
    expect(r.status).toBe(200);
    expect(body).toContain("This home is not accepting applications at the moment.");
    expect(body).not.toContain("/apply/");
    expect(body).not.toContain("Request a viewing");
  });

  test("structured data lists only safe image URLs", async () => {
    const photos = [{ ...PHOTO, large_url: "javascript:alert(1)" }, { ...PHOTO }];
    api.on("GET", paths.listing(LISTING.slug), { status: 200, body: { ...LISTING, photos } });
    const r = await listingRoute(req(`/property/${LISTING.slug}`), params({ slug: LISTING.slug }));
    const body = await r.text();
    const ld = JSON.parse(body.match(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/)?.[1] ?? "{}");
    expect(ld.image).toEqual([PHOTO.large_url]);
    expect(body).not.toContain("javascript:");
  });

  test("a removed listing answers 410 with a way back to search", async () => {
    api.on("GET", paths.listing("abcdefABCDEF"), GONE);
    for (const slug of ["abcdefABCDEF", "not-a-slug"]) {
      const r = await listingRoute(req(`/property/${slug}`), params({ slug }));
      const body = await r.text();
      expect(r.status).toBe(410);
      expect(r.headers.get("cache-control")).toBe("public, max-age=60");
      expect(body).toContain("<h1>This property is no longer available</h1>");
      expect(body).toContain('<a class="button" href="/to-rent">');
    }
  });

  test("API down or failing gives a 503 that is never cached", async () => {
    api.on("GET", paths.listing(LISTING.slug), { status: 500, body: {} });
    const failing = await listingRoute(req(`/property/${LISTING.slug}`), params({ slug: LISTING.slug }));
    expect(failing.status).toBe(503);
    expect(failing.headers.get("cache-control")).toBe("no-store");
    expect(await failing.text()).toContain("Temporarily unavailable");
    const saved = process.env.MARKETPLACE_API_URL;
    process.env.MARKETPLACE_API_URL = "http://127.0.0.1:9"; // nothing listens there
    try {
      expect((await searchRoute(req("/to-rent"))).status).toBe(503);
    } finally {
      process.env.MARKETPLACE_API_URL = saved;
    }
  });
});

describe("report a listing", () => {
  test("the form posts without JavaScript and redirects to a thank-you page", async () => {
    api.on("GET", paths.listing(LISTING.slug), { status: 200, body: LISTING });
    api.on("POST", paths.reports, { status: 202, body: { received: true } });
    const form = await reportGet(req(`/property/${LISTING.slug}/report`), params({ slug: LISTING.slug }));
    const page = await form.text();
    expect(page).toContain(`<form method="post" action="/property/${LISTING.slug}/report">`);
    expect(page).toContain('<meta name="robots" content="noindex">');
    expect(page).toContain('<input id="website" name="website" tabindex="-1" autocomplete="off">');
    const posted = await reportPost(
      req(`/property/${LISTING.slug}/report`, {
        method: "POST",
        body: new URLSearchParams({ reason: "scam", note: "Asked for money", contact_email: "", website: "" }),
      }),
      params({ slug: LISTING.slug }),
    );
    expect(posted.status).toBe(303);
    expect(posted.headers.get("location")).toBe(`/property/${LISTING.slug}/report?sent=1`);
    const sent = api.seen.find((s) => s.path === paths.reports);
    expect(sent?.body).toEqual({ slug: LISTING.slug, reason: "scam", note: "Asked for money", contact_email: null, website: null });
    expect(sent?.headers["x-forwarded-for"]).toBe(XFF);
    const thanks = await reportGet(req(`/property/${LISTING.slug}/report?sent=1`), params({ slug: LISTING.slug }));
    expect(await thanks.text()).toContain("Thank you. Your report has been sent to our team.");
  });

  test("too many reports and bad input are shown on the form", async () => {
    api.on("GET", paths.listing(LISTING.slug), { status: 200, body: LISTING });
    api.on("POST", paths.reports, { status: 429, body: { type: "rate-limited", status: 429, detail: "Too many reports, please try again later" } });
    const post = (body: Record<string, string>) =>
      reportPost(req(`/property/${LISTING.slug}/report`, { method: "POST", body: new URLSearchParams(body) }), params({ slug: LISTING.slug }));
    const limited = await post({ reason: "scam" });
    expect(limited.status).toBe(429);
    expect(await limited.text()).toContain("Too many reports, please try again later");
    api.on("POST", paths.reports, {
      status: 422,
      body: { type: "validation-error", status: 422, errors: [{ loc: ["body", "reason"], msg: "Input should be 'scam'" }] },
    });
    const invalid = await post({ note: "No reason" });
    expect(invalid.status).toBe(422);
    expect(await invalid.text()).toContain("No reason</textarea>");
  });

  test("a post that is not a form gets the form back with a 422, not a 500", async () => {
    api.on("GET", paths.listing(LISTING.slug), { status: 200, body: LISTING });
    const r = await reportPost(
      req(`/property/${LISTING.slug}/report`, { method: "POST", headers: { "content-type": "application/json" }, body: '{"reason":"scam"}' }),
      params({ slug: LISTING.slug }),
    );
    expect(r.status).toBe(422);
    expect(r.headers.get("cache-control")).toBe("no-store");
    const page = await r.text();
    expect(page).toContain(`<form method="post" action="/property/${LISTING.slug}/report">`);
    expect(page).toContain("Choose what is wrong with the listing");
    expect(api.seen.some((s) => s.path === paths.reports)).toBe(false);
  });
});

describe("sitemap, robots and unknown paths", () => {
  test("the sitemap lists the search, area and listing pages from two API calls", async () => {
    api.on("GET", paths.sitemap, {
      status: 200,
      body: {
        listings: [
          { slug: "aaaaaaaaaaaa", updated_at: "2026-12-10T09:00:00Z" },
          { slug: "bbbbbbbbbbbb", updated_at: "2026-12-11T10:30:00.123456Z" },
        ],
      },
    });
    const r = await sitemapRoute(req("/sitemap.xml"));
    const xml = await r.text();
    expect(r.headers.get("content-type")).toBe("application/xml; charset=utf-8");
    for (const path of ["/to-rent", "/to-rent/leeds", "/to-rent/leeds/ls6", "/to-rent/newcastle-upon-tyne/ne1"]) {
      expect(xml).toContain(`<url><loc>${SITE}${path}</loc></url>`);
    }
    expect(xml).toContain(`<url><loc>${SITE}/property/aaaaaaaaaaaa</loc><lastmod>2026-12-10T09:00:00Z</lastmod></url>`);
    expect(xml).toContain(`<url><loc>${SITE}/property/bbbbbbbbbbbb</loc><lastmod>2026-12-11T10:30:00.123456Z</lastmod></url>`);
    // No page walk: one call for the areas, one for the slugs, both with the crawler's address.
    expect(api.seen.map((s) => s.path).sort()).toEqual([paths.areas, paths.sitemap].sort());
    expect(api.seen.every((s) => s.headers["x-forwarded-for"] === XFF)).toBe(true);
  });

  test("an API rate limit is a 429 with Retry-After, not a 503", async () => {
    api.on("GET", paths.sitemap, { status: 429, body: { type: "rate-limited", status: 429 } });
    const limited = await sitemapRoute(req("/sitemap.xml"));
    expect(limited.status).toBe(429);
    expect(limited.headers.get("retry-after")).toBe("60");
    expect(limited.headers.get("cache-control")).toBe("no-store");
    api.on("GET", paths.search, { status: 429, body: { type: "rate-limited", status: 429 } });
    const page = await searchRoute(req("/to-rent"));
    expect(page.status).toBe(429);
    expect(page.headers.get("retry-after")).toBe("60");
    expect(await page.text()).toContain("Too many requests");
  });

  test("robots allows the public pages only", async () => {
    const text = await robotsRoute().text();
    expect(text).toBe(
      `User-agent: *\nAllow: /to-rent\nAllow: /property/\nDisallow: /property/*/report\nDisallow: /\n\nSitemap: ${SITE}/sitemap.xml\n`,
    );
  });

  test("any other path is our own 404 without scripts", async () => {
    const r = anyOther();
    expect(r.status).toBe(404);
    noScriptsOrCookies(r, await r.text());
  });
});
