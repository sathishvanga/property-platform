import { readFileSync } from "node:fs";
import { afterAll, beforeAll, beforeEach, describe, expect, test } from "vitest";
import { GET as areaPage } from "@/app/to-rent/[town]/route";
import { GET as districtPage } from "@/app/to-rent/[town]/[district]/route";
import { GET as toRentRoute } from "@/app/to-rent/route";
import { GET as listingRoute } from "@/app/property/[slug]/route";
import { GET as reportGet, POST as reportPost } from "@/app/property/[slug]/report/route";
import { GET as sitemapRoute } from "@/app/sitemap.xml/route";
import { GET as robotsRoute } from "@/app/robots.txt/route";
import { GET as anyOther } from "@/app/[...path]/route";
import { GET as agentsRoute } from "@/app/for-letting-agents/route";
import { GET as termsRoute } from "@/app/terms/route";
import { TERMS, TERMS_VERSION } from "@/content/terms";
import { assetVersion } from "@/lib/assets";
import { MORE_HOMES_TIMEOUT_MS, termsPage } from "@/lib/pages";
import { proxy } from "@/proxy";
import { sitemapXml } from "@/lib/sitemap";
import { config } from "@/config";
import { cssRules, declared } from "./css";
import { byId, findAll, holders, lineage, matches, parseHtml, textOf, type El } from "./dom";
import { AREAS, CARD, card, FakeApi, GONE, later, LISTING, PHOTO, paths, searchOut } from "./fake-api";
import { REFUSED_WORDS } from "./words";
import { NextRequest } from "next/server";

const api = new FakeApi();
const SITE = "https://homes.example.com";
const APP = "https://app.example.com";
const XFF = "203.0.113.9, 130.176.0.1";
const ASSETS = `/site-assets/${assetVersion()}`;

beforeAll(async () => {
  process.env.MARKETPLACE_API_URL = await api.start();
  process.env.SITE_URL = SITE;
  process.env.APP_URL = APP;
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

/** The page body of a GET on `/to-rent...`, with the search answered by `out`. */
async function toRent(path: string, out: unknown = searchOut([CARD])): Promise<string> {
  api.on("GET", paths.search, { status: 200, body: out });
  return (await toRentRoute(req(path))).text();
}

async function listingPage(over: Record<string, unknown> = {}, more: unknown = searchOut([])): Promise<string> {
  api.on("GET", paths.listing(LISTING.slug), { status: 200, body: { ...LISTING, ...over } });
  api.on("GET", paths.search, { status: 200, body: more });
  return (await listingRoute(req(`/property/${LISTING.slug}`), params({ slug: LISTING.slug }))).text();
}

/**
 * What the content policy needs of every page: no cookies, the one script is the site's own
 * file, and nothing in the markup runs or styles inline.
 */
function plainPage(r: Response, body: string): void {
  expect(r.headers.get("set-cookie")).toBeNull();
  const scripts = body.match(/<script[^>]*>/gi) ?? [];
  expect(scripts.filter((tag) => !tag.includes("application/ld+json"))).toEqual([`<script src="${ASSETS}/site.js" defer>`]);
  expect(body).not.toMatch(/<[^>]+\sstyle=/i);
  expect(body).not.toMatch(/<[^>]+\son[a-z]+=/i);
  expect(body).not.toMatch(/<style/i);
  expect(body).not.toMatch(/javascript:/i);
  expect(body).not.toContain("\u2014");
  expect(body).not.toMatch(REFUSED_WORDS);
}

/** Values no page may ever put into its markup unescaped. */
const EVIL = `"><img src=x onerror=alert(1)><script>alert("x")</script>`;
function neverRaw(body: string): void {
  expect(body).not.toContain("<img src=x");
  expect(body).not.toContain("<script>alert");
  expect(body).not.toMatch(/"\s*onerror=/);
}

describe("the frame of every page", () => {
  test("links the site's own stylesheet, script and font with the version in the address", async () => {
    const body = await toRent("/to-rent");
    expect(ASSETS).toMatch(/^\/site-assets\/v[0-9a-f]{10}$/);
    expect(body).toContain(`<link rel="preload" href="${ASSETS}/fonts/archivo-variable-latin.woff2" as="font" type="font/woff2" crossorigin>`);
    expect(body).toContain(`<link rel="stylesheet" href="${ASSETS}/site.css">`);
    expect(body).toContain(`<script src="${ASSETS}/site.js" defer></script>`);
    expect(body).toContain('<html lang="en-GB">');
    expect(body).toContain('<a class="skip" href="#main">Skip to the main content</a>');
  });

  test("the header goes to the search, the page for agents and sign-in in the app", async () => {
    const body = await toRent("/to-rent?sort=newest");
    const header = body.slice(body.indexOf("<header"), body.indexOf("</header>"));
    expect(header).toContain('<a class="wordmark" href="/to-rent" aria-label="Property Platform, home">');
    expect(header).toContain('<a class="site-nav__link" href="/to-rent?sort=newest" aria-current="page">Homes to rent</a>');
    expect(header).toContain('<a class="site-nav__link" href="/for-letting-agents">For agents and landlords</a>');
    expect(header).toContain(`<a class="btn btn--ghost site-nav__signin" href="${APP}/">Sign in</a>`);
    // The same three for small screens, in a menu that opens without script.
    expect(header).toContain('<details class="menu">');
    expect(header.match(/href="\/for-letting-agents"/g)).toHaveLength(2);
    const agents = await agentsRoute().text();
    expect(agents).toContain('<a class="site-nav__link" href="/for-letting-agents" aria-current="page">For agents and landlords</a>');
  });

  test("the footer names towns with homes, the pages with fixed text and where the postcode data comes from", async () => {
    const body = await toRent("/to-rent");
    const footer = body.slice(body.indexOf("<footer"));
    expect(footer).toContain('<li><a href="/to-rent/leeds">Leeds</a></li><li><a href="/to-rent/newcastle-upon-tyne">Newcastle upon Tyne</a></li><li><a href="/to-rent#areas">All areas</a></li>');
    expect(footer).toContain('<li><a href="/for-letting-agents">How it works</a></li>');
    expect(footer).toContain(`<li><a href="${APP}/start-agency">Create your agency account</a></li>`);
    expect(footer).toContain('<li><a href="/terms">Terms of use</a></li>');
    expect(footer).toContain("Contains OS data &copy; Crown copyright and database right 2026.");
    expect(footer).toContain("Contains Royal Mail data &copy; Royal Mail copyright and database right 2026.");
    expect(footer).toContain("Source: Office for National Statistics licensed under the Open Government Licence v.3.0.");
    // A page that does not know the towns still offers the search.
    const terms = await termsRoute().text();
    expect(terms.slice(terms.indexOf("<footer"))).toContain('<li><a href="/to-rent#search">Search homes to rent</a></li><li><a href="/to-rent#areas">All areas</a></li>');
  });

  test("every public page links to the page for agents and the terms", async () => {
    const pages = [await toRent("/to-rent"), await toRent("/to-rent?sort=newest"), await anyOther().text(), await agentsRoute().text(), await termsRoute().text()];
    for (const body of pages) {
      const footer = body.slice(body.indexOf("<footer"));
      expect(footer).toContain('href="/for-letting-agents"');
      expect(footer).toContain('<a href="/terms">Terms of use</a>');
    }
  });
});

describe("/to-rent is the home page until it carries a search", () => {
  test("with no search it is the home page, from two API calls", async () => {
    api.on("GET", paths.search, { status: 200, body: searchOut([CARD]) });
    const r = await toRentRoute(req("/to-rent"));
    const body = await r.text();
    expect(r.status).toBe(200);
    expect(r.headers.get("cache-control")).toBe("public, max-age=60");
    plainPage(r, body);
    expect(body).toContain("<title>Homes to rent from letting agents and landlords | Property Platform</title>");
    expect(body).toContain(`<link rel="canonical" href="${SITE}/to-rent">`);
    expect(body).not.toContain("noindex");
    expect(body).toContain('<h1 class="display hero__title">Find a home to rent. See who is advertising it.</h1>');
    expect(body).toContain('<form class="searchslab hero__search on-dark" id="search" action="/to-rent" method="get" role="search">');
    expect(body).toContain('<input id="location" name="location" type="text"');
    expect(body).toContain('<select class="select" name="min_beds">');
    expect(body).toContain('<select class="select" name="max_rent_pcm">');
    expect(body).toContain('<option value="1500">Up to £1,500 a month</option>');
    expect(body).toContain('<a href="/to-rent?near=#filters">Search near a postcode instead</a>');
    expect(body).not.toContain('class="search-layout"');
    // The areas and the newest homes: nothing else, each with the visitor's address.
    expect(api.seen.map((s) => s.path).sort()).toEqual([paths.areas, paths.search]);
    expect(api.seen.find((s) => s.path === paths.search)?.query.toString()).toBe("sort=newest");
    expect(api.seen.every((s) => s.headers["x-forwarded-for"] === XFF)).toBe(true);
  });

  test("the two calls are made at the same time, not one after the other", async () => {
    // Each answer is held back until the other request has arrived. Calls made one after the
    // other would never meet: the first would give up waiting and answer 500, and the page
    // would be a 503.
    const arrived = (path: string) =>
      new Promise<boolean>((resolve) => {
        const started = Date.now();
        const look = () => {
          if (api.count(path) > 0) resolve(true);
          else if (Date.now() - started > 1000) resolve(false);
          else setTimeout(look, 5);
        };
        look();
      });
    api.on("GET", paths.areas, async () => ((await arrived(paths.search)) ? { status: 200, body: AREAS } : { status: 500, body: {} }));
    api.on("GET", paths.search, async () => ((await arrived(paths.areas)) ? { status: 200, body: searchOut([CARD]) } : { status: 500, body: {} }));
    const r = await toRentRoute(req("/to-rent"));
    expect(r.status).toBe(200);
    const body = await r.text();
    expect(body).toContain('class="display hero__title"');
    expect(body).toContain('<a href="/property/k3J9xQ2mP0aZ">Bright two-bed flat near the park</a>');
    // When either call fails the page is the error page, whichever answers first.
    for (const [failing, status] of [[paths.areas, 500], [paths.search, 500], [paths.areas, 429], [paths.search, 429]] as const) {
      api.reset();
      api.on("GET", paths.areas, { status: 200, body: AREAS });
      api.on("GET", paths.search, { status: 200, body: searchOut([CARD]) });
      api.on("GET", failing, { status, body: {} });
      const failed = await toRentRoute(req("/to-rent"));
      expect([failing, status, failed.status, failed.headers.get("cache-control")]).toEqual([failing, status, status === 429 ? 429 : 503, "no-store"]);
    }
  });

  test("a parameter that is not a search, such as a campaign tag, still shows the home page", async () => {
    expect(await toRent("/to-rent?utm_source=newsletter&fbclid=abc")).toContain('class="display hero__title"');
  });

  test("any search parameter shows the results, even an empty one from the home page's own form", async () => {
    for (const path of ["/to-rent?location=&min_beds=&max_rent_pcm=", "/to-rent?sort=newest", "/to-rent?page=1", "/to-rent?near=", "/to-rent?property_type=flat", "/to-rent?accepting_applications=on"]) {
      api.seen.length = 0;
      const body = await toRent(path);
      expect([path, body.includes('class="search-layout"'), body.includes("hero__title")]).toEqual([path, true, false]);
      // Results on /to-rent are never indexed: the plain address is the home page. And they
      // do not name the home page (or any page) as the page they are a copy of.
      expect(body).toContain('<meta name="robots" content="noindex">');
      expect(body).not.toContain('rel="canonical"');
    }
  });

  test("a results page that is not indexed names no canonical page, and an indexed one names its own", async () => {
    const head = (body: string) => ({
      noindex: body.includes('<meta name="robots" content="noindex">'),
      canonical: /<link rel="canonical" href="([^"]*)">/.exec(body)?.[1] ?? null,
    });
    api.on("GET", paths.search, { status: 200, body: searchOut([CARD], 1, 30, 2) });
    const town = async (query: string) => head(await (await areaPage(req(`/to-rent/leeds${query}`), params({ town: "leeds" }))).text());
    const district = async (query: string) => head(await (await districtPage(req(`/to-rent/leeds/ls6${query}`), params({ town: "leeds", district: "ls6" }))).text());
    // The home page and the plain area pages: indexed, canonical to themselves.
    expect(head(await toRent("/to-rent", searchOut([CARD], 1, 30, 2)))).toEqual({ noindex: false, canonical: `${SITE}/to-rent` });
    expect(await town("")).toEqual({ noindex: false, canonical: `${SITE}/to-rent/leeds` });
    expect(await district("")).toEqual({ noindex: false, canonical: `${SITE}/to-rent/leeds/ls6` });
    // Another page or order of the same area: indexed, canonical to the plain area page.
    expect(await town("?page=2")).toEqual({ noindex: false, canonical: `${SITE}/to-rent/leeds` });
    expect(await town("?sort=price_asc")).toEqual({ noindex: false, canonical: `${SITE}/to-rent/leeds` });
    // Not indexed: no canonical at all.
    for (const path of ["/to-rent?sort=newest", "/to-rent?location=Leeds", "/to-rent?location=Leeds&page=2", "/to-rent?min_beds=2"]) {
      expect([path, head(await toRent(path, searchOut([CARD], 1, 30, 2)))]).toEqual([path, { noindex: true, canonical: null }]);
    }
    expect(await town("?min_beds=2")).toEqual({ noindex: true, canonical: null });
    expect(await district("?furnishing=furnished&page=2")).toEqual({ noindex: true, canonical: null });
    // A search that could not be run (422).
    expect(head(await (await toRentRoute(req("/to-rent?min_beds=two"))).text())).toEqual({ noindex: true, canonical: null });
    expect(head(await (await areaPage(req("/to-rent/leeds?max_rent_pcm=lots"), params({ town: "leeds" }))).text())).toEqual({ noindex: true, canonical: null });
    // Nothing matched.
    expect(head(await toRent("/to-rent?location=Leeds&min_beds=5", searchOut([])))).toEqual({ noindex: true, canonical: null });
  });

  test("the hero shows the photo of the newest home that has one, with a tag that goes to that home", async () => {
    const newest = [card(1, { photo: null }), card(2, { area_label: "Chapel Allerton", postcode_district: "LS7", bedrooms: 1, rent_pence: 95000 }), card(3)];
    const body = await toRent("/to-rent", searchOut(newest));
    const hero = body.slice(body.indexOf('<section class="hero">'), body.indexOf("</section>"));
    expect(hero).toContain('<figure class="photo hero__photo">');
    expect(hero).toContain(`<img src="${PHOTO.large_url}" srcset="${PHOTO.thumb_url} 400w, ${PHOTO.large_url} 1600w"`);
    expect(hero).toContain('alt="" width="1600" height="1067" fetchpriority="high">');
    expect(hero).toContain('<a class="hero__tag" href="/property/card00000002">');
    expect(hero).toContain('<span class="plate plate--sm"><span class="plate__name">Chapel Allerton</span> <span class="plate__code">LS7</span></span>');
    expect(hero).toContain('<span>1 bed flat, <span class="num">£950</span> pcm</span>');
  });

  test("with no photo to show the hero is the plain layout, not a hole", async () => {
    const body = await toRent("/to-rent", searchOut([card(1, { photo: null }), card(2, { photo: { ...PHOTO, large_url: "javascript:alert(1)", thumb_url: "data:x" } })]));
    expect(body).toContain('<section class="hero hero--plain">');
    expect(body).not.toContain("hero__photo");
    expect(body).not.toContain("hero__tag");
    plainPage(new Response(), body);
  });

  test("the newest homes are one large card and three small ones, without the hero's home when there are enough others", async () => {
    const five = [card(1), card(2), card(3), card(4), card(5)];
    const body = await toRent("/to-rent", searchOut(five));
    const newest = body.slice(body.indexOf('id="newest-title"'), body.indexOf('id="how"'));
    expect(newest).toContain('<a class="link-quiet" href="/to-rent?sort=newest">See all the newest homes</a>');
    expect(newest.match(/<article class="home-card home-card--feature">/g)).toHaveLength(1);
    expect(newest.match(/<article class="home-card home-card--mini">/g)).toHaveLength(3);
    expect(newest).not.toContain("/property/card00000001"); // the hero's home
    expect(newest).toContain("/property/card00000005");
    // Four in all: the hero's home is shown again rather than leaving a gap.
    const four = await toRent("/to-rent", searchOut(five.slice(0, 4)));
    expect(four.slice(four.indexOf('id="newest-title"'), four.indexOf('id="how"'))).toContain("/property/card00000001");
    // Fewer than four: plain cards in a row.
    const two = await toRent("/to-rent", searchOut(five.slice(0, 2)));
    expect(two).toContain('<div class="cards-3">');
    expect(two).not.toContain("home-card--feature");
  });

  test("towns are listed with the most homes first, each with its districts and counts", async () => {
    // As many homes in all as in the towns: every home is in a town the areas count.
    const body = await toRent("/to-rent", searchOut([CARD], 1, 4));
    const index = body.slice(body.indexOf('id="areas"'), body.indexOf('id="newest-title"'));
    expect(index).toContain('<span class="num">4</span> homes in 2 towns today.');
    expect(index.indexOf("/to-rent/leeds")).toBeLessThan(index.indexOf("/to-rent/newcastle-upon-tyne"));
    expect(index).toContain('<a class="area__town" href="/to-rent/leeds"><span class="plate plate--lg"><span class="plate__name">Leeds</span></span><span class="area__count">3 homes</span></a>');
    expect(index).toContain('<li><a class="district" href="/to-rent/leeds/ls6" aria-label="LS6, 3 homes"><span class="plate"><span class="plate__code">LS6</span></span><span>3</span></a></li>');
    expect(index).toContain('<span class="area__count">1 home</span>');
    // The quick links under the search and the datalist offer the same towns.
    expect(body).toContain('<datalist id="places"><option value="Leeds"><option value="Newcastle upon Tyne"></datalist>');
    expect(body).toContain('<div class="quick hero__quick"><span class="quick__label">Or start with a town</span><a href="/to-rent/leeds">');
  });

  test("when some homes are in no area's count, no number is shown that a town's page would contradict", async () => {
    // Five homes listed, four of them counted: the page of one of these towns lists one more.
    const body = await toRent("/to-rent", searchOut([CARD], 1, 5));
    const index = body.slice(body.indexOf('id="areas"'), body.indexOf('id="newest-title"'));
    expect(index).toContain('<p class="small">Homes in 2 towns today. Pick a town, or go straight to a postcode district.</p>');
    expect(index).toContain('<a class="area__town" href="/to-rent/leeds"><span class="plate plate--lg"><span class="plate__name">Leeds</span></span></a>');
    expect(index).toContain('<li><a class="district" href="/to-rent/leeds/ls6"><span class="plate"><span class="plate__code">LS6</span></span></a></li>');
    expect(index).not.toContain("area__count");
    expect(index).not.toMatch(/\d homes?\b/);
  });

  test("one town only reads as one town", async () => {
    api.on("GET", paths.areas, { status: 200, body: { towns: [{ name: "Stevenage", slug: "stevenage", count: 1, districts: [{ district: "SG1", slug: "sg1", count: 1 }] }] } });
    const body = await toRent("/to-rent", searchOut([card(1, { town: "Stevenage", photo: null })]));
    expect(body).toContain('<span class="num">1</span> home in 1 town today.');
    expect(body.match(/class="area"/g)).toHaveLength(1);
  });

  test("homes with no area to list: the page does not say that no homes are listed", async () => {
    // The areas hold only places from the postcode data. Homes whose towns were typed by
    // their advertisers (every home in Northern Ireland) are listed and searchable all the same.
    api.on("GET", paths.areas, { status: 200, body: { towns: [] } });
    const body = await toRent("/to-rent", searchOut([card(1, { town: "Newtownabbey", postcode_district: "BT36" }), card(2, { town: "Lisburn", postcode_district: "BT28" })]));
    const areas = body.slice(body.indexOf('id="areas"'), body.indexOf('id="newest-title"'));
    expect(areas).toContain('<div class="empty empty--first"><h3 class="h3">No areas to browse yet</h3><p class="empty__text">Search by town, area or postcode district above, or look through the newest homes below.</p></div>');
    expect(body).not.toContain("No homes are listed yet");
    expect(body).not.toContain("check back soon");
    // The homes are there, and their towns are words on their cards only: no link, no footer entry.
    expect(body).toContain('id="newest-title">Newest homes</h2>');
    expect(body.match(/<article class="home-card/g)?.length).toBe(2);
    expect(body).not.toMatch(/href="\/to-rent\/(newtownabbey|lisburn|bt)/i);
    expect(body).not.toContain("hero__quick");
    const footer = body.slice(body.indexOf("<footer"));
    expect(footer).not.toMatch(/Newtownabbey|Lisburn/);
    expect(footer).toContain('<li><a href="/to-rent#search">Search homes to rent</a></li><li><a href="/to-rent#areas">All areas</a></li>');
  });

  test("with no listings at all the page says so and still explains the service", async () => {
    api.on("GET", paths.areas, { status: 200, body: { towns: [] } });
    const body = await toRent("/to-rent", searchOut([]));
    expect(body).toContain('<section class="hero hero--plain">');
    expect(body).toContain('<h3 class="h3">No homes are listed yet</h3>');
    expect(body).not.toContain("hero__quick");
    expect(body).not.toContain('id="newest-title"');
    expect(body).toContain('id="how-title">How renting works here</h2>');
    expect(body).toContain('id="safer-title">Why renting here is safer</h2>');
  });

  test("hundreds of towns and districts are cut to a page: the busiest shown, the rest one step away", async () => {
    const towns = Array.from({ length: 40 }, (_, t) => ({
      name: `Town ${t + 1}`,
      slug: `town-${t + 1}`,
      count: 400 - t,
      districts: Array.from({ length: t === 0 ? 120 : 2 }, (_, d) => ({ district: `T${d + 1}`, slug: `t${d + 1}`, count: d === 99 ? 50 : 1 })),
    }));
    api.on("GET", paths.areas, { status: 200, body: { towns } });
    const body = await toRent("/to-rent");
    const index = body.slice(body.indexOf('id="areas"'), body.indexOf('id="newest-title"'));
    expect(index.match(/<li class="area">/g)).toHaveLength(12);
    expect(index).toContain('<details class="more"><summary class="more__toggle">More towns (28)</summary>');
    expect(index).toContain('href="/to-rent/town-40"');
    // The first town: its 14 busiest districts in the API's order, and a link to all of them.
    const first = index.slice(index.indexOf('href="/to-rent/town-1"'), index.indexOf('href="/to-rent/town-2"'));
    expect(first.match(/class="district"/g)).toHaveLength(14);
    expect(first).toContain('href="/to-rent/town-1/t100"'); // the busiest is kept
    expect(first).toContain('<li class="area__all"><a class="link-quiet" href="/to-rent/town-1">All 120 districts</a></li>');
    expect(body.match(/<option value="Town /g)).toHaveLength(40);
    const footer = body.slice(body.indexOf("<footer"));
    expect(footer.match(/href="\/to-rent\/town-/g)).toHaveLength(4);
  });

  test("the copy says who is reviewed, and only that", async () => {
    const body = await toRent("/to-rent");
    expect(body).toContain("Every letting agent here is reviewed before their first advert goes live.");
    expect(body).toContain("We review every letting agent once, before their first advert goes live.");
    expect(body).toContain("We do not visit homes or check each advert, so see a home in person before you pay anyone.");
    // "Why renting here is safer" says what the platform does about scams, not that it ends them.
    const safer = body.slice(body.indexOf('id="safer"'), body.indexOf('aria-labelledby="agents-title"'));
    expect(safer).toContain('<p class="lede">Most rental scams rely on a fake advertiser and a payment made in a hurry. Here is what we do about both.</p>');
    expect(safer.match(/<li class="safer__item">/g)).toHaveLength(3);
    expect(safer).toContain('<h3 class="h3">Letting agents are reviewed first</h3>');
    expect(safer).toContain('<h3 class="h3">Anyone can report a listing</h3>');
    expect(safer).toContain('<h3 class="h3">Nothing to pay on this site</h3>');
    expect(body).not.toMatch(/take away both|know who is letting/i);
    expect(body).toContain('<a class="btn btn--secondary btn--lg" href="/for-letting-agents">See how it works for agents</a>');
  });

  test("everything from the API is escaped on the home page", async () => {
    api.on("GET", paths.areas, {
      status: 200,
      body: { towns: [{ name: EVIL, slug: 'x"y', count: 2, districts: [{ district: EVIL, slug: 'd"e', count: 2 }] }] },
    });
    const bad = card(1, { headline: EVIL, area_label: EVIL, postcode_district: EVIL, town: EVIL, advertiser_label: EVIL, property_type: EVIL, slug: 'a"b' });
    const body = await toRent("/to-rent", searchOut([bad, card(2, { photo: { ...PHOTO, large_url: `https://x.example/"onload="alert(1)`, thumb_url: "javascript:alert(1)" } })]));
    neverRaw(body);
    expect(body).toContain("&quot;&gt;&lt;img src=x onerror=alert(1)&gt;");
    expect(body).toContain('href="/to-rent/x&quot;y"');
    expect(body).toContain('src="https://x.example/&quot;onload=&quot;alert(1)"');
    expect(body).not.toMatch(/javascript:/i);
  });
});

describe("a home on a card", () => {
  const TODAY = new Date().toISOString().slice(0, 10);
  const one = async (over: Record<string, unknown>, path = "/to-rent?sort=newest") => {
    const body = await toRent(path, searchOut([card(1, over)]));
    return body.slice(body.indexOf('<ul class="results">'), body.indexOf("</article></li>"));
  };

  test("a result row has the rent, the nameplate, the town, the headline, the facts and who lists it", async () => {
    const row = await one({});
    expect(row).toContain('<li><article class="home-row">');
    expect(row).toContain('<p class="price"><span class="price__amount">£1,450</span> <span class="price__per">pcm</span></p>');
    expect(row).toContain('<span class="plate"><span class="plate__name">Headingley</span> <span class="plate__code">LS6</span></span><span class="home-card__town">Leeds</span>');
    expect(row).toContain('<h2 class="home-row__title"><a href="/property/card00000001">Home number 1</a></h2>');
    expect(row).toContain('<ul class="facts-inline"><li>2 bed</li><li>Flat</li></ul>');
    expect(row).toContain('<p class="home-row__by">Listed by <strong>Prime Property Management</strong></p>');
    expect(row).toContain(`<div class="photo home-row__photo"><img src="${PHOTO.large_url}"`);
    expect(row).toContain('alt="" width="1600" height="1067" loading="lazy" decoding="async">');
  });

  test("available now, available on a date, and not accepting applications each read differently", async () => {
    expect(await one({ available_from: "2020-01-01" })).toContain('<p class="status status--now">Available now</p>');
    expect(await one({ available_from: TODAY })).toContain('<p class="status status--now">Available now</p>');
    expect(await one({ available_from: "2099-01-15" })).toContain('<p class="status">Available 15 Jan 2099</p>');
    const closed = await one({ available_from: "2020-01-01", accepting_applications: false });
    expect(closed).toContain('<p class="status status--closed">Not accepting applications</p>');
    expect(closed).not.toContain("Available now");
  });

  test("weekly rent is shown as entered with what it comes to a month", async () => {
    const row = await one({ rent_pence: 34500, rent_frequency: "weekly", rent_pcm_pence: 149500 });
    expect(row).toContain('<span class="price__amount">£345</span> <span class="price__per">a week</span><span class="price__note">£1,495 a month</span>');
  });

  test("a home with no photo, or a photo that is not a web address, keeps the card's shape", async () => {
    for (const photo of [null, { ...PHOTO, large_url: "javascript:alert(1)", thumb_url: "ftp://x/y.webp" }]) {
      const row = await one({ photo });
      expect(row).toContain('<div class="photo photo--none home-row__photo"><svg viewBox="0 0 24 28" aria-hidden="true" focusable="false">');
      expect(row).toContain("<span>No photo yet</span>");
      expect(row).not.toContain("<img");
    }
  });

  test("a private landlord is tagged as one, unless the name already says so", async () => {
    expect(await one({ advertiser_label: "R. Whitcombe", advertiser_is_agent: false })).toContain(
      '<p class="home-row__by">Listed by <strong>R. Whitcombe</strong> <span class="tag">Private landlord</span></p>',
    );
    const plain = await one({ advertiser_label: "Private landlord", advertiser_is_agent: false });
    expect(plain).toContain('<p class="home-row__by">Listed by <strong>Private landlord</strong></p>');
    expect(await one({ advertiser_is_agent: true })).not.toContain('class="tag"');
  });

  test("a studio is not given a bedroom count, and a long headline is shown whole", async () => {
    expect(await one({ bedrooms: 0, property_type: "studio" })).toContain('<ul class="facts-inline"><li>Studio</li></ul>');
    expect(await one({ bedrooms: 0, property_type: "flat" })).toContain("<li>Studio</li><li>Flat</li>");
    const long = "A".repeat(120);
    expect(await one({ headline: long })).toContain(`>${long}</a></h2>`);
  });

  test("a search near a place says how far away each home is", async () => {
    // The API rounds to the half mile, so the exact place of a home cannot be worked out.
    expect(await one({ distance_miles: 0.5 }, "/to-rent?near=LS6+1AA")).toContain('<span class="home-card__town">about 0.5 miles away</span>');
    expect(await one({ distance_miles: 1 }, "/to-rent?near=LS6+1AA")).toContain('<span class="home-card__town">about 1 mile away</span>');
    expect(await one({ distance_miles: 0 }, "/to-rent?near=LS6+1AA")).toContain('<span class="home-card__town">about 0 miles away</span>');
  });

  test("an API from before the new fields still gives a card", async () => {
    const row = await one({ available_from: undefined, accepting_applications: undefined, advertiser_is_agent: undefined });
    expect(row).toContain("Home number 1");
    expect(row).not.toContain('class="status');
    expect(row).not.toContain('class="tag"');
  });

  test("hostile values are escaped in a row", async () => {
    const row = await one({ headline: EVIL, area_label: EVIL, postcode_district: EVIL, town: EVIL, advertiser_label: EVIL, property_type: EVIL, slug: 'a"b' });
    neverRaw(row);
    expect(row).toContain('<a href="/property/a&quot;b">');
  });
});

describe("results", () => {
  test("/to-rent with a search lists results with the filters kept in every link", async () => {
    api.on("GET", paths.search, { status: 200, body: searchOut([CARD], 1, 30, 2) });
    const r = await toRentRoute(req("/to-rent?location=Leeds&furnishing=furnished"));
    const body = await r.text();
    expect(r.status).toBe(200);
    expect(r.headers.get("cache-control")).toBe("public, max-age=60");
    plainPage(r, body);
    expect(body).toContain("<title>Homes to rent in Leeds | Property Platform</title>");
    expect(body).toContain('<meta name="description" content="Homes to rent in Leeds: search homes from letting agents and landlords.">');
    expect(body).toContain('<h1 class="h1 search-head__title"><span>Homes to rent in</span> <span class="plate plate--xl"><span class="plate__name">Leeds</span></span></h1>');
    expect(body).toContain('<form class="filters" id="filters" action="/to-rent" method="get" aria-labelledby="filters-title">');
    expect(body).toContain('<input class="input" name="location" list="places" autocomplete="off" value="Leeds">');
    expect(body).toContain('<input type="checkbox" name="furnishing" value="furnished" checked>');
    expect(body).toContain('<a href="/property/k3J9xQ2mP0aZ">Bright two-bed flat near the park</a>');
    expect(body).toContain('<p class="toolbar__count" role="status"><span class="num">30</span> homes <span class="toolbar__of">in Leeds</span></p>');
    expect(body).toContain('<a class="btn btn--secondary" href="/to-rent?location=Leeds&amp;page=2&amp;furnishing=furnished" rel="next">Next page</a>');
    expect(body).toContain('<span class="pager__where">Page 1 of 2</span>');
    expect(body).not.toContain('rel="prev"');
    const search = api.seen.find((s) => s.path === paths.search);
    expect(search?.query.get("location")).toBe("Leeds");
    expect(search?.query.getAll("furnishing")).toEqual(["furnished"]);
    expect(search?.headers["x-forwarded-for"]).toBe(XFF);
  });

  test("every filter in use is a label that links to the same search without it", async () => {
    const path =
      "/to-rent?near=LS6+1AA&radius_miles=1&min_rent_pcm=800&max_rent_pcm=1600&min_beds=2&max_beds=4&property_type=flat&property_type=house&furnishing=furnished&available_by=2027-01-12&accepting_applications=on&sort=price_asc&page=2";
    const body = await toRent(path, searchOut([CARD], 2, 30, 2));
    const chips = body.slice(body.indexOf('<ul class="chips"'), body.indexOf("</ul>", body.indexOf('<ul class="chips"')));
    const labels = [...chips.matchAll(/<span class="visually-hidden">Remove filter: <\/span>([^<]+)</g)].map((m) => m[1]);
    expect(labels).toEqual([
      "Within 1 mile",
      "From £800 a month",
      "Up to £1,600 a month",
      "2 or more bedrooms",
      "Up to 4 bedrooms",
      "Flat",
      "House",
      "Furnished",
      "Available by 12 Jan 2027",
      "Accepting applications",
    ]);
    // Each link drops its own filter and the page number, and keeps the place, the rest and the order.
    expect(chips).toContain(
      'href="/to-rent?near=LS6+1AA&amp;radius_miles=1&amp;min_rent_pcm=800&amp;max_rent_pcm=1600&amp;min_beds=2&amp;max_beds=4&amp;available_by=2027-01-12&amp;sort=price_asc&amp;property_type=house&amp;furnishing=furnished&amp;accepting_applications=on"',
    );
    expect(chips).toContain(
      'href="/to-rent?near=LS6+1AA&amp;min_rent_pcm=800&amp;max_rent_pcm=1600&amp;min_beds=2&amp;max_beds=4&amp;available_by=2027-01-12&amp;sort=price_asc&amp;property_type=flat&amp;property_type=house&amp;furnishing=furnished&amp;accepting_applications=on"',
    );
    // "Clear all" keeps the place and nothing else.
    expect(chips).toContain('<a class="chips__clear" href="/to-rent?near=LS6+1AA">Clear all filters</a>');
    expect(body).toContain('<span class="filters-open__n" aria-label="10 applied">10</span>');
    expect(body).toContain('<p class="toolbar__count" role="status"><span class="num">30</span> homes <span class="toolbar__of">within 1 mile</span></p>');
    expect(body).toContain('rel="prev">Previous page</a>');
  });

  test("with no filter there are no labels, and the usual distance is not one", async () => {
    expect(await toRent("/to-rent?location=Leeds")).not.toContain('class="chips"');
    const near = await toRent("/to-rent?near=LS6+1AA&radius_miles=3");
    expect(near).not.toContain('class="chips"');
    expect(near).toContain('<span class="toolbar__of">within 3 miles</span>');
    // Sent to the API as no distance at all: its own default is the same.
    expect(api.seen.filter((s) => s.path === paths.search).pop()?.query.has("radius_miles")).toBe(false);
  });

  test("on /to-rent, taking off the last filter goes to every home, not to the home page", async () => {
    const body = await toRent("/to-rent?min_beds=2");
    expect(body).toContain('<a class="chip" href="/to-rent?sort=newest">');
    expect(body).toContain('<a class="chips__clear" href="/to-rent?sort=newest">Clear all filters</a>');
    expect(body).toContain('<a class="link-quiet" href="/to-rent?sort=newest">Clear all</a>');
    expect(body).toContain('<h1 class="h1 search-head__title">Homes to rent</h1>');
  });

  test("the order is a small form of its own that carries the filters, and works without script", async () => {
    const body = await toRent("/to-rent?location=Leeds&min_beds=2&property_type=flat&sort=price_desc&page=3", searchOut([CARD, card(2)], 3, 60, 3));
    const form = body.slice(body.indexOf('<form class="sort"'), body.indexOf("</form>", body.indexOf('<form class="sort"')));
    expect(form).toContain('<form class="sort" action="/to-rent" method="get">');
    expect(form).toContain('<input type="hidden" name="location" value="Leeds"><input type="hidden" name="min_beds" value="2"><input type="hidden" name="property_type" value="flat">');
    expect(form).not.toContain('name="page"');
    expect(form).toContain('<select class="select" id="sort" name="sort" data-autosubmit>');
    expect(form).toContain('<option value="price_desc" selected>Highest price</option>');
    expect(form).not.toContain("Nearest"); // only beside a place to search near
    expect(form).toContain('<button class="btn btn--ghost" type="submit">Sort</button>');
    // The filter form keeps the order too.
    expect(body).toContain('<input type="hidden" name="sort" value="price_desc">');
    expect(await toRent("/to-rent?near=LS6+1AA", searchOut([CARD, card(2)]))).toContain('<option value="nearest">Nearest</option>');
    // One home needs no order.
    expect(await toRent("/to-rent?location=Leeds", searchOut([CARD]))).not.toContain('class="sort"');
  });

  test("a typed place that names a town we have gets that town's districts, with no count that its page could contradict", async () => {
    api.on("GET", paths.areas, {
      status: 200,
      body: { towns: [{ name: "Leeds", slug: "leeds", count: 9, districts: [{ district: "LS6", slug: "ls6", count: 5 }, { district: "LS7", slug: "ls7", count: 4 }] }] },
    });
    const body = await toRent("/to-rent?location=leeds&min_beds=2", searchOut([CARD], 1, 4, 1));
    expect(body).toContain('<span class="narrow__label">Narrow to a district</span>');
    expect(body).toContain('<a class="district" href="/to-rent/leeds/ls7"><span class="plate"><span class="plate__code">LS7</span></span></a>');
    expect(body).toContain('<span class="num">4</span> homes <span class="toolbar__of">in Leeds</span>');
    expect(body).toContain('<span class="plate plate--xl"><span class="plate__name">Leeds</span></span>');
  });

  test("a distance with no place to search near is left out, so the form's own select is never an error", async () => {
    const r = await toRentRoute(req("/to-rent?location=Leeds&near=&radius_miles=10"));
    api.on("GET", paths.search, { status: 200, body: searchOut([CARD]) });
    expect((await toRentRoute(req("/to-rent?location=Leeds&near=&radius_miles=10"))).status).toBe(200);
    expect(api.seen.filter((s) => s.path === paths.search).pop()?.query.has("radius_miles")).toBe(false);
    expect(r.status).not.toBe(422);
  });

  test("the link from the home page for searching near a place opens the form on that field", async () => {
    const body = await toRent("/to-rent?near=");
    expect(body).toContain('<input class="input" name="near" autocomplete="off" value="" autofocus data-focus>');
    // site.js puts the cursor on the one element marked: that box here, Close otherwise.
    expect(body.match(/ data-focus/g)).toHaveLength(1);
    expect(await toRent("/to-rent")).toContain('<a href="/to-rent?near=#filters">Search near a postcode instead</a>');
    for (const path of ["/to-rent?near=LS6", "/to-rent?location=Leeds&near="]) {
      const other = await toRent(path);
      expect(other).not.toContain("autofocus");
      expect(other.match(/ data-focus/g)).toHaveLength(1);
      expect(other).toContain('<a class="filters__close" href="#results" data-focus>Close</a>');
    }
  });

  test("API field errors are shown beside the filter and in a summary", async () => {
    api.on("GET", paths.search, {
      status: 422,
      body: { type: "validation-error", status: 422, errors: [{ loc: ["query", "near"], msg: "We couldn't find that postcode or place" }] },
    });
    const r = await toRentRoute(req("/to-rent?near=Nowhere"));
    const body = await r.text();
    expect(r.status).toBe(422);
    expect(r.headers.get("cache-control")).toBe("no-store");
    plainPage(r, body);
    expect(body).toContain('<input class="input" name="near" autocomplete="off" value="Nowhere" aria-describedby="near-error" aria-invalid="true">');
    expect(body).toContain('<p class="error" id="near-error">We couldn&#39;t find that postcode or place</p>');
    expect(body).toContain('id="invalid-title">Check the search options</h2>');
    expect(body).toContain('<li class="error">Near: We couldn&#39;t find that postcode or place</li>');
    expect(body).toContain('<meta name="robots" content="noindex">');
    expect(body).not.toContain('class="results"');
  });

  test("numbers are checked before calling the API", async () => {
    const r = await toRentRoute(req("/to-rent?min_beds=two"));
    const body = await r.text();
    expect(r.status).toBe(422);
    expect(body).toContain('<li class="error">Fewest bedrooms: Enter a whole number</li>');
    expect(body).toContain('<p class="error" id="min_beds-error">Enter a whole number</p>');
    expect(api.seen.some((s) => s.path === paths.search)).toBe(false);
  });

  test("a full postcode typed as the place searches near it, keeping the filters", async () => {
    for (const typed of ["RG4+8AE", "rg48ae", "SW1A+1AA"]) {
      const r = await toRentRoute(req(`/to-rent?location=${typed}&min_beds=2`));
      expect([r.status, r.headers.get("location")]).toEqual([302, `/to-rent?min_beds=2&near=${typed}`]);
    }
    for (const typed of ["RG4", "RG4+8", "E17", "Reading"]) {
      api.on("GET", paths.search, { status: 200, body: searchOut([CARD]) });
      expect((await toRentRoute(req(`/to-rent?location=${typed}`))).status).toBe(200);
    }
  });

  test("a page past the last goes to the last page, keeping the filters", async () => {
    api.on("GET", paths.search, { status: 200, body: searchOut([], 999, 30, 2) });
    const r = await toRentRoute(req("/to-rent?location=Leeds&page=999"));
    expect(r.status).toBe(302);
    expect(r.headers.get("location")).toBe("/to-rent?location=Leeds&page=2");
    expect(r.headers.get("cache-control")).toBe("no-store");
  });

  test("a page number beyond what the API accepts is treated the same, and never lands on the home page", async () => {
    api.on("GET", paths.search, { status: 200, body: searchOut([], 1000, 1, 1) });
    const r = await toRentRoute(req("/to-rent?page=5000"));
    expect(r.status).toBe(302);
    expect(r.headers.get("location")).toBe("/to-rent?sort=newest");
    expect(api.seen.find((s) => s.path === paths.search)?.query.get("page")).toBe("1000");
    const area = await areaPage(req("/to-rent/leeds?page=5000"), params({ town: "leeds" }));
    expect(area.headers.get("location")).toBe("/to-rent/leeds");
  });

  test("hostile values typed into the search are escaped wherever they are shown again", async () => {
    api.on("GET", paths.locations, { status: 200, body: [{ kind: "town", name: EVIL }, { kind: "district", name: EVIL }] });
    const typed = encodeURIComponent(EVIL);
    const body = await toRent(`/to-rent?location=${typed}&property_type=${typed}&furnishing=${typed}&available_by=2027-01-12&sort=${typed}`, searchOut([]));
    neverRaw(body);
    expect(body).toContain("&quot;&gt;&lt;img src=x onerror=alert(1)&gt;");
    const near = await toRent(`/to-rent?near=${typed}&radius_miles=5&min_beds=1`, searchOut([CARD, card(2)]));
    neverRaw(near);
  });
});

describe("area pages", () => {
  test("exist only for areas with live listings, and search by exact town and district", async () => {
    api.on("GET", paths.search, { status: 200, body: searchOut([CARD]) });
    const town = await areaPage(req("/to-rent/leeds"), params({ town: "leeds" }));
    const body = await town.text();
    expect(town.status).toBe(200);
    plainPage(town, body);
    expect(body).toContain("<title>Homes to rent in Leeds | Property Platform</title>");
    expect(body).toContain('<h1 class="h1 search-head__title"><span>Homes to rent in</span> <span class="plate plate--xl"><span class="plate__name">Leeds</span></span></h1>');
    expect(body).toContain('<ol class="crumbs"><li><a href="/to-rent">Homes to rent</a></li><li aria-current="page">Leeds</li></ol>');
    expect(body).toContain(`<link rel="canonical" href="${SITE}/to-rent/leeds">`);
    expect(body).not.toContain("noindex"); // an area page with no filter is indexed
    // The area is the place: the form shows it fixed, with a way to change it.
    expect(body).toContain('<form class="filters" id="filters" action="/to-rent/leeds" method="get"');
    expect(body).toContain('<div class="filters__place"><span class="plate plate--md"><span class="plate__name">Leeds</span></span><a class="link-quiet" href="/to-rent#search">Change place</a></div>');
    expect(body).not.toContain('name="location"');
    expect(body).not.toContain('name="near"');
    // Town only: `location` would also match listings elsewhere whose area label is "Leeds".
    const townQuery = api.seen.find((s) => s.path === paths.search)?.query;
    expect([townQuery?.get("town"), townQuery?.get("location"), townQuery?.get("district")]).toEqual(["Leeds", null, null]);
    api.seen.length = 0;
    const district = await districtPage(req("/to-rent/leeds/ls6"), params({ town: "leeds", district: "ls6" }));
    expect(district.status).toBe(200);
    const districtQuery = api.seen.find((s) => s.path === paths.search)?.query;
    expect([districtQuery?.get("town"), districtQuery?.get("district"), districtQuery?.get("location")]).toEqual(["Leeds", "LS6", null]);
    const districtBody = await district.text();
    expect(districtBody).toContain("<title>Homes to rent in LS6, Leeds | Property Platform</title>");
    expect(districtBody).toContain('<span class="plate plate--xl"><span class="plate__name">Leeds</span> <span class="plate__code">LS6</span></span>');
    expect(districtBody).toContain('<li><a href="/to-rent/leeds">Leeds</a></li><li aria-current="page">LS6</li>');
    expect(districtBody).toContain(`<link rel="canonical" href="${SITE}/to-rent/leeds/ls6">`);
    const missing = await areaPage(req("/to-rent/york"), params({ town: "york" }));
    expect(missing.status).toBe(404);
    expect(await missing.text()).toContain('<a href="/to-rent/leeds"><span class="plate plate--md">'); // towns to start from
    expect((await districtPage(req("/to-rent/leeds/ls1"), params({ town: "leeds", district: "ls1" }))).status).toBe(404);
  });

  test("a filtered area page keeps its filters in its links and is not indexed", async () => {
    api.on("GET", paths.search, { status: 200, body: searchOut([CARD], 1, 2, 1) });
    const body = await (await areaPage(req("/to-rent/leeds?max_rent_pcm=1600&location=York&near=x"), params({ town: "leeds" }))).text();
    expect(body).toContain('<meta name="robots" content="noindex">');
    expect(body).not.toContain('rel="canonical"');
    expect(body).toContain('<span class="num">2</span> homes <span class="toolbar__of">in Leeds</span>');
    // The last filter comes off to the plain area page, and a place in the query is ignored.
    expect(body).toContain('<a class="chip" href="/to-rent/leeds"><span class="visually-hidden">Remove filter: </span>Up to £1,600 a month');
    expect(body).toContain('<a class="chips__clear" href="/to-rent/leeds">Clear all filters</a>');
    const query = api.seen.find((s) => s.path === paths.search)?.query;
    expect([query?.get("town"), query?.get("location"), query?.get("near")]).toEqual(["Leeds", null, null]);
  });

  test("a town with many districts shows the busiest and folds the rest away, keeping the one in view", async () => {
    const districts = Array.from({ length: 30 }, (_, d) => ({ district: `LS${d + 1}`, slug: `ls${d + 1}`, count: d < 12 ? 9 : 1 }));
    api.on("GET", paths.areas, { status: 200, body: { towns: [{ name: "Leeds", slug: "leeds", count: 126, districts }] } });
    api.on("GET", paths.search, { status: 200, body: searchOut([CARD]) });
    const body = await (await districtPage(req("/to-rent/leeds/ls30"), params({ town: "leeds", district: "ls30" }))).text();
    const narrow = body.slice(body.indexOf('<div class="narrow">'), body.indexOf('<details class="more more--narrow">'));
    expect(narrow.match(/class="district"/g)).toHaveLength(13);
    expect(narrow).toContain('href="/to-rent/leeds/ls30" aria-current="true"');
    expect(body).toContain('<details class="more more--narrow"><summary class="more__toggle">All 30 districts in Leeds</summary>');
  });
});

describe("no homes match", () => {
  const empty = searchOut([]);

  test("a place we do not have offers the places that start the same way", async () => {
    api.on("GET", paths.locations, { status: 200, body: [{ kind: "area", name: "Headingley" }, { kind: "district", name: "LS6" }] });
    const body = await toRent("/to-rent?location=Heddingley", empty);
    expect(body).toContain('<h2 class="h2 empty__title" id="empty-title">No homes found for \u201cHeddingley\u201d</h2>');
    expect(body).toContain('<p class="empty__text">Did you mean one of these?</p>');
    expect(body).toContain('<a href="/to-rent?location=Headingley"><span class="plate plate--md"><span class="plate__name">Headingley</span></span></a>');
    expect(body).toContain('<a href="/to-rent?location=LS6"><span class="plate plate--md"><span class="plate__code">LS6</span></span></a>');
    expect(body).toContain('<h3 class="h4">Browse a whole town</h3>');
    expect(body).toContain('<a class="area__town" href="/to-rent/leeds">');
    expect(api.seen.find((s) => s.path === paths.locations)?.query.get("q")).toBe("Heddingley");
  });

  test("with nothing to suggest it still offers the towns", async () => {
    api.on("GET", paths.locations, { status: 200, body: [] });
    const body = await toRent("/to-rent?location=Zzyzx&min_beds=2", empty);
    expect(body).toContain("No homes found for \u201cZzyzx\u201d");
    expect(body).not.toContain("Did you mean");
    expect(body).toContain("Nothing is listed that fits the filter. Take it off above, or try one of these.");
    expect(body).toContain("Browse a whole town");
  });

  test("near a place: look further, drop the other filters, or browse a town", async () => {
    const body = await toRent("/to-rent?near=LS6+1AA&radius_miles=1&max_rent_pcm=900&min_beds=3&furnishing=furnished", empty);
    expect(body).toContain('id="empty-title">No homes match within 1 mile of LS6 1AA</h2>');
    expect(body).toContain("Nothing is listed that fits all four filters. Take one off above, or try one of these.");
    expect(body).toContain('<h3 class="h4">Look a little further</h3>');
    for (const [radius, label] of [["3", "3 miles"], ["5", "5 miles"], ["10", "10 miles"]]) {
      expect(body).toContain(
        `<a class="btn btn--secondary" href="/to-rent?near=LS6+1AA&amp;radius_miles=${radius}&amp;max_rent_pcm=900&amp;min_beds=3&amp;furnishing=furnished">${label}</a>`,
      );
    }
    expect(body).toContain('<h3 class="h4">Keep the area, drop the other filters</h3>');
    expect(body).toContain('<a class="btn btn--secondary" href="/to-rent?near=LS6+1AA&amp;radius_miles=1">Show every home within 1 mile</a>');
    expect(body).toContain('<p class="toolbar__count" role="status"><span class="num">0</span> homes <span class="toolbar__of">within 1 mile</span></p>');
    expect(api.seen.some((s) => s.path === paths.locations)).toBe(false);
    // At the widest distance there is no further to look.
    expect(await toRent("/to-rent?near=LS6+1AA&radius_miles=20", empty)).not.toContain("Look a little further");
  });

  test("in a town with filters: drop the filters, or try another town", async () => {
    api.on("GET", paths.search, { status: 200, body: empty });
    const body = await (await areaPage(req("/to-rent/leeds?min_rent_pcm=9000&min_beds=5"), params({ town: "leeds" }))).text();
    expect(body).toContain('id="empty-title">No homes match in Leeds</h2>');
    expect(body).toContain("Nothing is listed that fits both filters.");
    expect(body).toContain('<a class="btn btn--secondary" href="/to-rent/leeds">Show every home in Leeds</a>');
    const next = body.slice(body.indexOf('<ul class="next">'));
    expect(next).toContain('href="/to-rent/newcastle-upon-tyne"');
    expect(next.slice(0, next.indexOf("</ul>"))).not.toContain('href="/to-rent/leeds"><span'); // not the town already searched
    expect(body).toContain('<span class="num">0</span> homes <span class="toolbar__of">in Leeds</span>');
    expect(next).not.toContain("area__count");
  });

  test("filters with no place, and no listings at all", async () => {
    const filtered = await toRent("/to-rent?min_beds=9", empty);
    expect(filtered).toContain('id="empty-title">No homes match these filters</h2>');
    expect(filtered).toContain('<a class="btn btn--secondary" href="/to-rent?sort=newest">Show every home</a>');
    api.on("GET", paths.areas, { status: 200, body: { towns: [] } });
    const nothing = await toRent("/to-rent?sort=newest", empty);
    expect(nothing).toContain('id="empty-title">No homes are listed yet</h2>');
    expect(nothing).not.toContain('class="next"');
    expect(nothing).not.toContain('class="sort"');
  });
});

describe("listing page", () => {
  test("shows the listing with its facts, the two actions, the report link and structured data", async () => {
    api.on("GET", paths.listing(LISTING.slug), { status: 200, body: LISTING });
    api.on("GET", paths.search, { status: 200, body: searchOut([]) });
    const r = await listingRoute(req(`/property/${LISTING.slug}`), params({ slug: LISTING.slug }));
    const body = await r.text();
    expect(r.status).toBe(200);
    expect(r.headers.get("cache-control")).toBe("public, max-age=60");
    plainPage(r, body);
    expect(body).toContain("<title>Bright two-bed flat near the park | Property Platform</title>");
    expect(body).toMatch(/<meta name="description" content="Bright two-bed flat near the park in Headingley, Leeds\. /);
    expect(body).toContain(`<link rel="canonical" href="${SITE}/property/k3J9xQ2mP0aZ">`);
    expect(body).toContain('<body class="has-actbar">');
    expect(body).toContain('<ol class="crumbs"><li><a href="/to-rent">Homes to rent</a></li><li><a href="/to-rent/leeds">Leeds</a></li><li><a href="/to-rent/leeds/ls6">LS6</a></li></ol>');
    expect(body).toContain('<p><span class="plate plate--lg"><span class="plate__name">Headingley</span> <span class="plate__code">LS6</span></span></p>');
    expect(body).toContain('<h1 class="h1 listing-head__title">Bright two-bed flat near the park</h1>');
    expect(body).toContain('<p class="listing-head__sub">2 bed flat in Headingley, Leeds</p>');
    expect(body).toContain('<div class="act__fact"><dt>Deposit</dt><dd>£1,500</dd></div>');
    expect(body).toContain('<div class="act__fact"><dt>Available from</dt><dd>15 Jan 2027</dd></div>');
    expect(body).toContain('<div class="keyfacts__cell"><dt>Rent</dt><dd>£1,450 a month</dd></div>');
    expect(body).toContain('<div class="keyfacts__cell"><dt>Added</dt><dd>10 Dec 2026</dd></div>');
    expect(body).toContain('<div class="keyfacts__cell"><dt>Furnishing</dt><dd>Furnished</dd></div>');
    expect(body).toContain("<p>A bright flat &lt;b&gt;with&lt;/b&gt; a balcony.</p><p>Five minutes from the station.</p>");
    expect(body).toContain("Around LS6, Leeds. The advertiser shares the exact address when you arrange a viewing.");
    // Request a viewing is the main action, Apply the second, in the panel and in the bar on phones.
    expect(body).toContain(`<a class="btn btn--primary btn--lg btn--block" href="${APP}/apply/k3J9xQ2mP0aZ#viewing">Request a viewing</a>`);
    expect(body).toContain(`<a class="btn btn--secondary btn--lg btn--block" href="${APP}/apply/k3J9xQ2mP0aZ">Apply for this home</a>`);
    expect(body).toContain(
      `<div class="actbar__buttons"><a class="btn btn--primary" href="${APP}/apply/k3J9xQ2mP0aZ#viewing">Request a viewing</a><a class="btn btn--secondary" href="${APP}/apply/k3J9xQ2mP0aZ">Apply for this home</a></div>`,
    );
    expect(body.indexOf("Request a viewing")).toBeLessThan(body.indexOf("Apply for this home"));
    expect(body).toContain('<a class="btn btn--ghost" href="/property/k3J9xQ2mP0aZ/report" rel="nofollow">Report this listing</a>');
    expect(body).toContain("<strong>You never pay through this site.</strong> Property Platform does not take payments.");
    const ld = JSON.parse(body.match(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/)?.[1] ?? "{}");
    expect(ld["@type"]).toBe("RealEstateListing");
    expect(ld.url).toBe(`${SITE}/property/k3J9xQ2mP0aZ`);
    expect(ld.offers).toMatchObject({ price: 1450, priceCurrency: "GBP" });
    expect(ld.contentLocation.address).toEqual({ "@type": "PostalAddress", addressLocality: "Leeds", postalCode: "LS6", addressCountry: "GB" });
  });

  test("an apply path the site does not expect is rebuilt from the slug", async () => {
    const body = await listingPage({ apply_path: "//evil.example/apply" });
    expect(body).toContain(`href="${APP}/apply/k3J9xQ2mP0aZ"`);
    expect(body).not.toContain("evil.example");
  });

  test("photos open full screen by a plain link, with no script", async () => {
    const photos = [1, 2, 3, 4].map((n) => ({ ...PHOTO, large_url: `https://dev.example.com/media/p${n}/large.webp`, thumb_url: `https://dev.example.com/media/p${n}/thumb.webp` }));
    const body = await listingPage({ photos });
    expect(body).toContain('<div class="gallery" id="gallery">');
    expect(body).toContain('<div class="gallery__strip" tabindex="0" role="group" aria-label="Photos of this home, 4 in all">');
    expect(body).toContain('<a class="photo gallery__item" href="#photo-1"><img src="https://dev.example.com/media/p1/large.webp"');
    expect(body).toContain('alt="Photo 1 of 4" width="1600" height="1067" fetchpriority="high">');
    expect(body).toContain('alt="Photo 2 of 4" width="1600" height="1067" loading="lazy" decoding="async">');
    expect(body).toContain('<a class="btn btn--on-dark gallery__count" href="#photo-1">See all 4 photos</a>');
    expect(body.match(/<div class="viewer on-dark" id="photo-\d" role="dialog" aria-modal="true"/g)).toHaveLength(4);
    const second = body.slice(body.indexOf('id="photo-2"'), body.indexOf('id="photo-3"'));
    expect(second).toContain('<a class="btn" href="#gallery" data-close data-focus>Close</a>');
    expect(second).toContain('<a class="btn" href="#photo-1" data-prev>Previous</a><a class="btn" href="#photo-3" data-next>Next</a>');
    expect(body.slice(body.indexOf('id="photo-1"'), body.indexOf('id="photo-2"'))).toContain('<a class="btn" aria-disabled="true" tabindex="-1" data-prev>Previous</a>');
    expect(body.slice(body.indexOf('id="photo-4"'))).toContain('<a class="btn" aria-disabled="true" tabindex="-1" data-next>Next</a>');
  });

  test("one photo, two photos and none each have a layout of their own", async () => {
    const one = await listingPage({ photos: [{ ...PHOTO }] });
    expect(one).toContain('<div class="gallery gallery--1" id="gallery">');
    expect(one).not.toContain("gallery__count");
    expect(one).not.toContain("viewer__nav");
    expect(await listingPage({ photos: [{ ...PHOTO }, { ...PHOTO }] })).toContain('<div class="gallery gallery--2" id="gallery">');
    const none = await listingPage({ photos: [] });
    expect(none).toContain('<div class="gallery gallery--none" id="gallery"><div class="photo photo--none gallery__none">');
    expect(none).toContain("<span>No photo yet</span>");
    expect(none).not.toContain('class="viewer');
    expect(none).not.toContain("<img");
  });

  test("weekly rent is given with what it comes to a month, and a missing deposit is simply not shown", async () => {
    const body = await listingPage({ rent_pence: 34500, rent_frequency: "weekly", rent_pcm_pence: 149500, deposit_pence: null, available_from: "2020-01-01" });
    expect(body).toContain('<span class="price__amount">£345</span> <span class="price__per">a week</span><span class="price__note">£1,495 a month</span>');
    expect(body).toContain('<div class="keyfacts__cell"><dt>Rent</dt><dd>£345 a week</dd></div><div class="keyfacts__cell"><dt>Rent a month</dt><dd>£1,495</dd></div>');
    expect(body).not.toContain("<dt>Deposit</dt>");
    expect(body).toContain('<div class="act__fact"><dt>Available from</dt><dd>Now</dd></div>');
    expect(body).toContain('<p class="actbar__line"><span class="actbar__price">£345 a week</span><span>Available now</span></p>');
  });

  test("a listing not accepting applications offers neither action and says why", async () => {
    const body = await listingPage({ accepting_applications: false });
    expect(body).toContain('<p class="status status--closed">Not accepting applications</p>');
    expect(body).toContain("The advertiser is not taking viewing requests or applications for this home at the moment.");
    expect(body).toContain('<a class="btn btn--secondary btn--lg btn--block" href="/to-rent/leeds/ls6">See other homes in LS6</a>');
    expect(body).toContain('<div class="actbar actbar--closed" role="region" aria-label="Rent and next steps">');
    expect(body).not.toContain("/apply/");
    expect(body).not.toContain("Request a viewing");
    expect(body).not.toContain("Apply for this home");
    expect(body).not.toContain("Accepting applications</p>");
  });

  test("more homes in the same town come from one more call, and the page does not need it", async () => {
    const others = searchOut([card(1), { ...CARD }, card(2), card(3), card(4)]);
    const body = await listingPage({}, others);
    const more = body.slice(body.indexOf('id="more-title"'));
    expect(more).toContain('id="more-title">More homes in Leeds</h2><p><a class="link-quiet" href="/to-rent/leeds">See all homes in Leeds</a></p>');
    expect(more.match(/<article class="home-card">/g)).toHaveLength(3);
    expect(more).not.toContain(`/property/${LISTING.slug}"`); // not the home being looked at
    const query = api.seen.find((s) => s.path === paths.search)?.query;
    expect(query?.toString()).toBe("town=Leeds&sort=newest");
    // The listing first, then the two calls the page can do without (more homes, the areas).
    expect(api.seen[0]?.path).toBe(paths.listing(LISTING.slug));
    expect(api.seen.slice(1).map((s) => s.path).sort()).toEqual([paths.areas, paths.search]);
    expect(api.seen.every((s) => s.headers["x-forwarded-for"] === XFF)).toBe(true);
    // No others, a failing call or a rate limit: the page is whole without the section.
    for (const reply of [{ status: 200, body: searchOut([{ ...CARD }]) }, { status: 500, body: {} }, { status: 429, body: {} }, { status: 422, body: {} }]) {
      api.on("GET", paths.listing(LISTING.slug), { status: 200, body: LISTING });
      api.on("GET", paths.search, reply);
      const r = await listingRoute(req(`/property/${LISTING.slug}`), params({ slug: LISTING.slug }));
      const page = await r.text();
      expect([reply.status, r.status, page.includes("More homes in")]).toEqual([reply.status, 200, false]);
      expect(page).toContain("Before you pay anything");
    }
  });

  test("the town and the district link to their area pages when the API lists them", async () => {
    const body = await listingPage({ accepting_applications: false }, searchOut([card(1), card(2)]));
    expect(body).toContain('<ol class="crumbs"><li><a href="/to-rent">Homes to rent</a></li><li><a href="/to-rent/leeds">Leeds</a></li><li><a href="/to-rent/leeds/ls6">LS6</a></li></ol>');
    expect(body).toContain('<a class="btn btn--secondary btn--lg btn--block" href="/to-rent/leeds/ls6">See other homes in LS6</a>');
    expect(body).toContain('<div class="actbar__buttons"><a class="btn btn--secondary" href="/to-rent/leeds/ls6">See other homes in LS6</a></div>');
    expect(body).toContain('<a class="link-quiet" href="/to-rent/leeds">See all homes in Leeds</a>');
    expect(body).not.toContain("/to-rent?location=");
    // The footer names the towns with the most homes, as on every other page.
    const footer = body.slice(body.indexOf("<footer"));
    expect(footer).toContain('<li><a href="/to-rent/leeds">Leeds</a></li><li><a href="/to-rent/newcastle-upon-tyne">Newcastle upon Tyne</a></li><li><a href="/to-rent#areas">All areas</a></li>');
    // A town typed in other letter case or with stray spaces is the same town.
    const loose = await listingPage({ town: "  leeds ", postcode_district: "ls6" });
    expect(loose).toContain('<li><a href="/to-rent/leeds">  leeds </a></li><li><a href="/to-rent/leeds/ls6">ls6</a></li>');
  });

  test("a home in a town the API does not list gets links that search, and its town is in no footer", async () => {
    // The town an advertiser typed for a postcode the postcode data does not hold (every home
    // in Northern Ireland): the areas leave it out, so /to-rent/newtownabbey would be a 404.
    const over = { town: "Newtownabbey", postcode_district: "BT36", area_label: "Glengormley", accepting_applications: false };
    const body = await listingPage(over, searchOut([card(1, { town: "Newtownabbey" })]));
    expect(body).toContain('<ol class="crumbs"><li><a href="/to-rent">Homes to rent</a></li><li><a href="/to-rent?location=Newtownabbey">Newtownabbey</a></li><li><a href="/to-rent?location=BT36">BT36</a></li></ol>');
    expect(body).toContain('<a class="btn btn--secondary btn--lg btn--block" href="/to-rent?location=BT36">See other homes in BT36</a>');
    expect(body).toContain('<div class="actbar__buttons"><a class="btn btn--secondary" href="/to-rent?location=BT36">See other homes in BT36</a></div>');
    expect(body).toContain('id="more-title">More homes in Newtownabbey</h2><p><a class="link-quiet" href="/to-rent?location=Newtownabbey">See all homes in Newtownabbey</a></p>');
    expect(body).not.toMatch(/href="\/to-rent\/(newtownabbey|bt36)/i);
    const footer = body.slice(body.indexOf("<footer"));
    expect(footer).not.toContain("Newtownabbey");
    expect(footer).toContain('<li><a href="/to-rent/leeds">Leeds</a></li><li><a href="/to-rent/newcastle-upon-tyne">Newcastle upon Tyne</a></li><li><a href="/to-rent#areas">All areas</a></li>');
    // The page still says where the home is.
    expect(body).toContain("in Glengormley, Newtownabbey</p>");

    // A listed town with a district the API does not list: the town has its page, the district is a search.
    const district = await listingPage({ postcode_district: "LS99", accepting_applications: false });
    expect(district).toContain('<li><a href="/to-rent/leeds">Leeds</a></li><li><a href="/to-rent?location=LS99">LS99</a></li>');
    expect(district).toContain('href="/to-rent?location=LS99">See other homes in LS99</a>');
    expect(district).not.toContain('href="/to-rent/leeds/ls99"');
    // A district of another listed town is not this town's district.
    const other = await listingPage({ town: "Leeds", postcode_district: "NE1" });
    expect(other).toContain('<li><a href="/to-rent/leeds">Leeds</a></li><li><a href="/to-rent?location=NE1">NE1</a></li>');
  });

  test("a typed town is written into a search link as a value, whatever it holds", async () => {
    const town = `A&B "x" <i>é/?#=`;
    const body = await listingPage({ town, postcode_district: "ZZ9" }, searchOut([card(1)]));
    const href = `/to-rent?location=${encodeURIComponent(town)}`;
    expect(href).toBe("/to-rent?location=A%26B%20%22x%22%20%3Ci%3E%C3%A9%2F%3F%23%3D");
    expect(body).toContain(`<li><a href="${href}">A&amp;B &quot;x&quot; &lt;i&gt;é/?#=</a></li><li><a href="/to-rent?location=ZZ9">ZZ9</a></li>`);
    expect(body).toContain(`<a class="link-quiet" href="${href}">See all homes in A&amp;B &quot;x&quot; &lt;i&gt;é/?#=</a>`);
    expect(body).not.toContain("<i>");
    // The link finds the home again: the search gets the town exactly as typed.
    api.seen.length = 0;
    await toRent(href, searchOut([card(1, { town })]));
    expect(api.seen.find((s) => s.path === paths.search)?.query.get("location")).toBe(town);
    // A town of 100 characters, the most the API accepts, still searches.
    const long = "T".repeat(100);
    const longBody = await listingPage({ town: long });
    expect(longBody).toContain(`<a href="/to-rent?location=${long}">${long}</a>`);
    api.seen.length = 0;
    const found = await toRentRoute(req(`/to-rent?location=${long}`));
    expect(found.status).toBe(200);
    expect(api.seen.find((s) => s.path === paths.search)?.query.get("location")).toBe(long);
  });

  test("without the areas the page is whole and every place link is a search", { timeout: 15_000 }, async () => {
    const page = async () => {
      api.on("GET", paths.listing(LISTING.slug), { status: 200, body: { ...LISTING, accepting_applications: false } });
      api.on("GET", paths.search, { status: 200, body: searchOut([card(1), card(2)]) });
      const started = Date.now();
      const r = await listingRoute(req(`/property/${LISTING.slug}`), params({ slug: LISTING.slug }));
      return { r, body: await r.text(), took: Date.now() - started };
    };
    for (const reply of [{ status: 500, body: {} }, { status: 429, body: {} }, { status: 200, body: { towns: [] } }]) {
      api.on("GET", paths.areas, reply);
      const { r, body } = await page();
      expect([reply.status, r.status, r.headers.get("cache-control")]).toEqual([reply.status, 200, "public, max-age=60"]);
      expect(body).toContain('<li><a href="/to-rent?location=Leeds">Leeds</a></li><li><a href="/to-rent?location=LS6">LS6</a></li>');
      expect(body).toContain('href="/to-rent?location=LS6">See other homes in LS6</a>');
      expect(body).toContain('id="more-title">More homes in Leeds</h2><p><a class="link-quiet" href="/to-rent?location=Leeds">See all homes in Leeds</a></p>');
      expect(body).not.toContain('href="/to-rent/leeds');
      expect(body.slice(body.indexOf("<footer"))).toContain('<li><a href="/to-rent#search">Search homes to rent</a></li><li><a href="/to-rent#areas">All areas</a></li>');
    }
    // Too slow: the page is sent at the same short limit as for more homes, not after it.
    api.on("GET", paths.areas, later({ status: 200, body: AREAS }, MORE_HOMES_TIMEOUT_MS + 3000));
    const slow = await page();
    expect(slow.r.status).toBe(200);
    expect(slow.body).toContain('<li><a href="/to-rent?location=Leeds">Leeds</a></li>');
    expect(slow.body).toContain('id="more-title">More homes in Leeds</h2>'); // the other call was in time
    expect(slow.took).toBeGreaterThanOrEqual(MORE_HOMES_TIMEOUT_MS - 50);
    expect(slow.took).toBeLessThan(MORE_HOMES_TIMEOUT_MS + 1000);
  });

  test("more homes and the areas are asked for at the same time", async () => {
    // Each answer is held back until the other request has arrived; one after the other, the
    // first would give up waiting and the page would lose its section and its area links.
    const arrived = (path: string) =>
      new Promise<boolean>((resolve) => {
        const started = Date.now();
        const look = () => {
          if (api.count(path) > 0) resolve(true);
          else if (Date.now() - started > 1000) resolve(false);
          else setTimeout(look, 5);
        };
        look();
      });
    api.on("GET", paths.listing(LISTING.slug), { status: 200, body: LISTING });
    api.on("GET", paths.search, async () => ((await arrived(paths.areas)) ? { status: 200, body: searchOut([card(1)]) } : { status: 500, body: {} }));
    api.on("GET", paths.areas, async () => ((await arrived(paths.search)) ? { status: 200, body: AREAS } : { status: 500, body: {} }));
    const r = await listingRoute(req(`/property/${LISTING.slug}`), params({ slug: LISTING.slug }));
    const body = await r.text();
    expect(r.status).toBe(200);
    expect(body).toContain('id="more-title">More homes in Leeds</h2>');
    expect(body).toContain('<li><a href="/to-rent/leeds">Leeds</a></li><li><a href="/to-rent/leeds/ls6">LS6</a></li>');
    // A listing that is gone asks for neither.
    api.reset();
    api.on("GET", paths.listing(LISTING.slug), GONE);
    expect((await listingRoute(req(`/property/${LISTING.slug}`), params({ slug: LISTING.slug }))).status).toBe(410);
    expect(api.seen.map((s) => s.path)).toEqual([paths.listing(LISTING.slug)]);
  });

  test("the page waits a short time for more homes, then is sent without them", { timeout: 15_000 }, async () => {
    const others = searchOut([card(1), card(2)]);
    const get = async () => {
      const started = Date.now();
      const r = await listingRoute(req(`/property/${LISTING.slug}`), params({ slug: LISTING.slug }));
      return { r, body: await r.text(), took: Date.now() - started };
    };
    // In time: the section is there.
    api.on("GET", paths.listing(LISTING.slug), { status: 200, body: LISTING });
    api.on("GET", paths.search, later({ status: 200, body: others }, 150));
    const quick = await get();
    expect(quick.r.status).toBe(200);
    expect(quick.body).toContain('id="more-title">More homes in Leeds</h2>');
    expect(quick.took).toBeLessThan(MORE_HOMES_TIMEOUT_MS);
    // Too slow: the page is sent when the limit is reached, whole apart from that section, and
    // may be cached like any other. The listing itself is not held to the short limit: here it
    // takes longer than that and is still shown.
    const listingTakes = MORE_HOMES_TIMEOUT_MS + 200;
    api.on("GET", paths.listing(LISTING.slug), later({ status: 200, body: LISTING }, listingTakes));
    api.on("GET", paths.search, later({ status: 200, body: others }, MORE_HOMES_TIMEOUT_MS + 3000));
    const slow = await get();
    expect(slow.r.status).toBe(200);
    expect(slow.r.headers.get("cache-control")).toBe("public, max-age=60");
    expect(slow.body).toContain('<h1 class="h1 listing-head__title">Bright two-bed flat near the park</h1>');
    expect(slow.body).toContain("Before you pay anything");
    expect(slow.body).not.toContain("More homes in");
    expect(slow.took).toBeGreaterThanOrEqual(listingTakes + MORE_HOMES_TIMEOUT_MS - 50);
    expect(slow.took).toBeLessThan(listingTakes + MORE_HOMES_TIMEOUT_MS + 1000);
    expect(MORE_HOMES_TIMEOUT_MS).toBe(1500);
  });

  test("structured data lists only safe image URLs", async () => {
    const photos = [{ ...PHOTO, large_url: "javascript:alert(1)" }, { ...PHOTO }];
    const body = await listingPage({ photos });
    const ld = JSON.parse(body.match(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/)?.[1] ?? "{}");
    expect(ld.image).toEqual([PHOTO.large_url]);
    expect(body).not.toContain("javascript:");
    expect(body).toContain('<div class="gallery gallery--1" id="gallery">'); // the unsafe one is not shown either
  });

  test("everything about a listing is escaped", async () => {
    const body = await listingPage(
      {
        headline: EVIL,
        description: `${EVIL}\n${EVIL}`,
        area_label: EVIL,
        town: EVIL,
        postcode_district: EVIL,
        property_type: EVIL,
        furnishing: EVIL,
        advertiser_label: EVIL,
        rent_frequency: EVIL,
        photos: [{ ...PHOTO, large_url: `https://x.example/"onerror="alert(1)` }],
      },
      searchOut([card(1, { headline: EVIL, advertiser_label: EVIL })]),
    );
    const html = body.replace(/<script type="application\/ld\+json">[\s\S]*?<\/script>/, "");
    neverRaw(html);
    expect(html).toContain("&quot;&gt;&lt;img src=x onerror=alert(1)&gt;");
    // The structured data cannot close its own tag.
    const ld = body.match(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/)?.[1] ?? "";
    expect(ld).not.toContain("<");
    expect(JSON.parse(ld).name).toBe(EVIL);
  });

  test("a removed listing answers 410 with a way back to search", async () => {
    api.on("GET", paths.listing("abcdefABCDEF"), GONE);
    for (const slug of ["abcdefABCDEF", "not-a-slug"]) {
      const r = await listingRoute(req(`/property/${slug}`), params({ slug }));
      const body = await r.text();
      expect(r.status).toBe(410);
      expect(r.headers.get("cache-control")).toBe("public, max-age=60");
      plainPage(r, body);
      expect(body).toContain('<h1 class="h1">This property is no longer available</h1>');
      expect(body).toContain('<span class="plate notfound__plate"><span class="plate__name">No longer listed</span></span>');
      expect(body).toContain('<a class="btn btn--primary btn--lg" href="/to-rent#search">Search homes to rent</a>');
      expect(body).toContain('<meta name="robots" content="noindex">');
    }
  });

  test("API down or failing gives a 503 that is never cached", async () => {
    api.on("GET", paths.listing(LISTING.slug), { status: 500, body: {} });
    const failing = await listingRoute(req(`/property/${LISTING.slug}`), params({ slug: LISTING.slug }));
    expect(failing.status).toBe(503);
    expect(failing.headers.get("cache-control")).toBe("no-store");
    const body = await failing.text();
    plainPage(failing, body);
    expect(body).toContain('<h1 class="h1">Temporarily unavailable</h1>');
    expect(body).not.toContain("Search homes to rent</a></div>"); // no search to offer while it is down
    const saved = process.env.MARKETPLACE_API_URL;
    process.env.MARKETPLACE_API_URL = "http://127.0.0.1:9"; // nothing listens there
    try {
      expect((await toRentRoute(req("/to-rent"))).status).toBe(503);
      expect((await toRentRoute(req("/to-rent?sort=newest"))).status).toBe(503);
    } finally {
      process.env.MARKETPLACE_API_URL = saved;
    }
  });
});

describe("an open panel keeps the keyboard inside it", () => {
  // The photo viewer and the phone filter sheet are opened by a plain link to their id
  // (`:target`). While one is open the stylesheet hides the body and shows only the panel, so
  // nothing behind it can take focus or be read out. Checked in a browser by hand as well
  // (Tab goes round the panel's own controls); this pins the rules and the markup they need.
  const rules = cssRules(readFileSync("public/site-assets/site.css", "utf8"));
  const PHONE = "(max-width: 999px)";

  test("the page behind the photo viewer is hidden, and the viewer holds Close, Previous and Next", async () => {
    expect(declared(rules, "html:has(.viewer:target) body", "visibility")).toBe("hidden");
    expect(declared(rules, ".viewer:target", "visibility")).toBe("visible");
    const photos = [1, 2, 3].map((n) => ({ ...PHOTO, large_url: `https://dev.example.com/media/p${n}/large.webp` }));
    const page = parseHtml(await listingPage({ photos }));
    for (const n of [1, 2, 3]) {
      const viewer = byId(page, `photo-${n}`);
      // The element the link targets is the panel itself: the rule shows it and nothing else.
      expect(viewer?.classes).toContain("viewer");
      // White on the dark viewer, so the focus ring can be seen.
      expect(viewer?.classes).toContain("on-dark");
      const links = findAll(viewer as NonNullable<typeof viewer>, (el) => el.tag === "a");
      expect(links.map(textOf)).toEqual(["Close", "Previous", "Next"]);
      // The ones that lead somewhere can be reached by Tab; the ends of the row cannot.
      const reachable = links.filter((a) => a.attrs.href && a.attrs.tabindex !== "-1").map(textOf);
      expect(reachable).toEqual(n === 1 ? ["Close", "Next"] : n === 3 ? ["Close", "Previous"] : ["Close", "Previous", "Next"]);
    }
    // A viewer is not inside anything else that the rule would leave hidden around it.
    expect(byId(page, "photo-1")?.parent?.classes).toEqual(["wrap"]);
  });

  test("on a phone the page behind the filter sheet is hidden, and the sheet holds Close and Show homes", async () => {
    expect(declared(rules, "html:has(.filters:target) body", "visibility", PHONE)).toBe("hidden");
    expect(declared(rules, ".filters:target", "visibility", PHONE)).toBe("visible");
    // On a wide screen the filters are a column beside the results: nothing is hidden there.
    expect(declared(rules, "html:has(.filters:target) body", "visibility")).toBeUndefined();
    const page = parseHtml(await toRent("/to-rent?location=Leeds"));
    const sheet = byId(page, "filters");
    expect(sheet?.tag).toBe("form");
    expect(sheet?.classes).toEqual(["filters"]);
    const close = findAll(sheet as NonNullable<typeof sheet>, (el) => el.classes.includes("filters__close"));
    expect(close.map((a) => [textOf(a), a.attrs.href])).toEqual([["Close", "#results"]]);
    expect(findAll(sheet as NonNullable<typeof sheet>, (el) => el.tag === "button").map(textOf)).toEqual(["Show homes"]);
  });

  test("nothing else in the stylesheet hides or shows by itself, and focus is always drawn", () => {
    const visibility = rules.filter((rule) => "visibility" in rule.declarations).map((rule) => `${rule.media ?? ""}|${rule.selectors.join(", ")}`);
    expect(visibility.sort()).toEqual(
      [`${PHONE}|.filters:target`, `${PHONE}|html:has(.filters:target) body`, "|.viewer:target", "|html:has(.viewer:target) body"].sort(),
    );
    expect(declared(rules, ":focus-visible", "outline")).toBe("3px solid var(--action-dark)");
    expect(declared(rules, ".on-dark :focus-visible", "outline-color")).toBe("#fff");
    // No rule takes the outline away.
    const removed = rules.filter((rule) => /^(none|0)\b/.test(rule.declarations.outline ?? "") || rule.declarations["outline-style"] === "none");
    expect(removed).toEqual([]);
  });
});

describe("small screens and the keyboard", () => {
  const rules = cssRules(readFileSync("public/site-assets/site.css", "utf8"));

  test("the results toolbar may break onto another line, so its Sort button never leaves a small screen", () => {
    for (const selector of [".toolbar", ".toolbar__actions", ".sort"]) expect([selector, declared(rules, selector, "flex-wrap")]).toEqual([selector, "wrap"]);
    expect(declared(rules, ".sort .select", "max-width")).toBe("100%");
  });

  test("a home's only photo fills the width", () => {
    expect(declared(rules, ".gallery__item", "width")).toBe("88%"); // the edge of the next one shows
    expect(declared(rules, ".gallery--1 .gallery__item", "width")).toBe("100%");
  });

  test("a phone zoomed to 200% puts the menu under the wordmark", () => {
    const ZOOMED = "(max-width: 319px)";
    expect(declared(rules, ".site-header__bar", "flex-wrap", ZOOMED)).toBe("wrap");
    expect(declared(rules, ".wordmark__name", "white-space", ZOOMED)).toBe("normal");
    expect(declared(rules, ".menu", "flex-basis", ZOOMED)).toBe("100%");
  });

  test("what takes focus on a property page stops above the bottom bar, wherever the bar is shown", async () => {
    expect(declared(rules, "html:has(.has-actbar)", "scroll-padding-bottom", "(max-width: 999px)")).toBe("148px");
    expect(declared(rules, ".actbar", "display", "(min-width: 1000px)")).toBe("none");
    expect(await listingPage()).toMatch(/<body class="has-actbar">/);
  });
});

describe("one long word never needs more room than the screen has", () => {
  // A town, an area label, a headline and an advertiser's name are typed by advertisers. Each
  // is tried as one unbroken word of 100 characters. Wherever a page prints one, the stylesheet
  // must let the word break (`overflow-wrap: anywhere`) and must not hold it on one line.
  // Measured in a browser by hand as well (no sideways scroll from 320 to 1280 pixels); this
  // pins that every such place is covered, so a new one cannot be added without its rule.
  const rules = cssRules(readFileSync("public/site-assets/site.css", "utf8")).filter((rule) => rule.media === null);
  const word = (start: string) => start + "W".repeat(100 - start.length);
  const WORDS = { town: word("Town"), area: word("Area"), headline: word("Head"), name: word("Name") };
  const long = { town: WORDS.town, area_label: WORDS.area, headline: WORDS.headline, advertiser_label: WORDS.name };
  const slug = WORDS.town.toLowerCase();
  const LONG_AREAS = {
    towns: [
      { name: WORDS.town, slug, count: 5, districts: [{ district: "ZZ9", slug: "zz9", count: 4 }, { district: "ZZ10", slug: "zz10", count: 1 }] },
      ...AREAS.towns,
    ],
  };
  const cards = [1, 2, 3, 4, 5].map((n) => card(n, { ...long, advertiser_is_agent: n % 2 === 0 }));

  /** What an inherited property comes to for an element: the nearest rule up the page that sets it. */
  function inherited(el: El, property: string): string | undefined {
    for (const at of lineage(el)) {
      let value: string | undefined;
      for (const rule of rules) {
        if (property in rule.declarations && rule.selectors.some((selector) => matches(at, selector))) value = rule.declarations[property];
      }
      if (value !== undefined) return value;
    }
    return undefined;
  }

  /** Where a page shows one of the words to a person: not the head, a list of suggestions or text for screen readers only. */
  function shown(body: string, text: string): El[] {
    const unseen = new Set(["head", "datalist", "script"]);
    return holders(parseHtml(body), text).filter((el) => !lineage(el).some((at) => unseen.has(at.tag) || at.classes.includes("visually-hidden")));
  }

  function everyWordCanBreak(body: string, expected: Partial<Record<keyof typeof WORDS, number>>): void {
    for (const [field, text] of Object.entries(WORDS) as [keyof typeof WORDS, string][]) {
      const places = shown(body, text);
      expect([field, places.length >= (expected[field] ?? 1)]).toEqual([field, true]);
      for (const el of places) {
        const where = lineage(el)
          .slice(0, 3)
          .map((at) => `${at.tag}.${at.classes.join(".")}`)
          .join(" < ");
        expect([field, where, inherited(el, "overflow-wrap")]).toEqual([field, where, "anywhere"]);
        expect([field, where, inherited(el, "white-space") ?? "normal"]).toEqual([field, where, "normal"]);
      }
    }
  }

  beforeEach(() => {
    api.on("GET", paths.areas, { status: 200, body: LONG_AREAS });
  });

  test("on the home page", async () => {
    const body = await toRent("/to-rent", searchOut(cards));
    expect(body).toContain('<h1 class="display hero__title">');
    // The town is in the quick links, the list of areas, the footer and on every card.
    everyWordCanBreak(body, { town: 7, area: 5, headline: 4, name: 4 });
  });

  test("on the results, for a search and for an area page", async () => {
    const results = await toRent(`/to-rent?location=${WORDS.town}`, searchOut(cards));
    expect(results).toContain('<ul class="results">');
    // The town is in the heading, the footer and on every row.
    everyWordCanBreak(results, { town: 7, area: 5, headline: 5, name: 5 });
    api.on("GET", paths.search, { status: 200, body: searchOut(cards) });
    const area = await (await districtPage(req(`/to-rent/${slug}/zz9`), params({ town: slug, district: "zz9" }))).text();
    expect(area).toContain('<li aria-current="page">ZZ9</li>');
    // And in the breadcrumbs, the label of the districts row and the filter form's place.
    everyWordCanBreak(area, { town: 10, area: 5, headline: 5, name: 5 });
    // Filters that match nothing: the town is also in the count above the results ("0 homes
    // in ..."), the heading of the empty state and the button that drops the filters.
    const none = await toRent(`/to-rent?location=${WORDS.town}&min_beds=5`, searchOut([]));
    expect(shown(none, WORDS.town).map((el) => el.classes.join("."))).toEqual(["plate__name", "toolbar__of", "h2.empty__title", "btn.btn--secondary", ""]);
    for (const el of shown(none, WORDS.town)) expect([el.classes.join("."), inherited(el, "overflow-wrap")]).toEqual([el.classes.join("."), "anywhere"]);
  });

  test("on the property page and the report pages", async () => {
    for (const advertiser of [{ ...LISTING.advertiser, is_agent: false }, LISTING.advertiser]) {
      const body = await listingPage({ ...long, advertiser }, searchOut(cards));
      expect(body).toContain('<section class="section section--tight section--flush" aria-labelledby="more-title">');
      // The town: breadcrumbs, the line under the headline, "Where it is" twice, "More homes
      // in ..." twice, three cards and the footer. The name: beside the rent, in "Who is
      // letting this home" and on three cards.
      everyWordCanBreak(body, { town: 10, area: 6, headline: 4, name: 5 });
    }
    api.on("GET", paths.listing(LISTING.slug), { status: 200, body: { ...LISTING, ...long } });
    for (const path of [`/property/${LISTING.slug}/report`, `/property/${LISTING.slug}/report?sent=1`]) {
      const body = await (await reportGet(req(path), params({ slug: LISTING.slug }))).text();
      everyWordCanBreak(body, { town: 0, area: 1, headline: 1, name: 1 });
    }
  });

  test("the places the review named, and two it missed, each have the rule, with room to shrink inside a row", () => {
    const named = [".home-card__town", ".crumbs", ".listing-head__sub", ".where p", ".section-head .link-quiet", ".summary-card__body", ".site-footer a", ".narrow__label"];
    for (const selector of [...named, ".toolbar__count", ".next__links .btn"]) {
      expect([selector, declared(rules, selector, "overflow-wrap"), declared(rules, selector, "min-width")]).toEqual([selector, "anywhere", "0"]);
    }
  });
});

describe("who is letting this home", () => {
  const page = (advertiser: unknown, over: Record<string, unknown> = {}) => listingPage({ advertiser, ...over });
  const block = (body: string) => body.slice(body.indexOf('id="adv-title"'), body.indexOf('id="safe-title"'));
  const NOTHING_STATED = { is_agent: true, redress_scheme: null, redress_number: "", cmp_state: "not_recorded", cmp_scheme: null, cmp_number: "", fees_url: "" };

  test("an agent's stated details are shown as stated, with what the platform did and did not do", async () => {
    const body = block(await page(LISTING.advertiser));
    expect(body).toContain('id="adv-title">Who is letting this home</h2>');
    expect(body).toContain('<p class="advertiser__name">Prime Property Management</p><span class="tag">Letting agent</span>');
    expect(body).toContain('<div class="stated__row"><dt>Redress scheme</dt><dd>The Property Ombudsman, membership number T01234</dd></div>');
    expect(body).toContain('<div class="stated__row"><dt>Client money protection</dt><dd>Propertymark</dd></div>');
    expect(body).toContain('<dt>Fees</dt><dd><a href="https://prime.example.test/fees" rel="nofollow noopener noreferrer">See this agent&#39;s fees</a></dd>');
    expect(body).toContain(
      '<p class="advertiser__foot"><strong>As stated by the agent.</strong> Property Platform has not checked these details. We reviewed this agent once, before their first advert went live, and we do not check each advert.</p>',
    );
  });

  test("a client money scheme is shown with its membership number", async () => {
    const body = block(await page({ ...LISTING.advertiser, redress_scheme: "property_redress", redress_number: "", cmp_scheme: "client_money_protect", cmp_number: "CMP009" }));
    expect(body).toContain("<dt>Redress scheme</dt><dd>Property Redress</dd>");
    expect(body).toContain("<dt>Client money protection</dt><dd>Client Money Protect, membership number CMP009</dd>");
  });

  test("an agent with nothing stated reads Not recorded three times, and a non-web link is never rendered", async () => {
    const body = block(await page({ ...NOTHING_STATED, fees_url: "javascript:alert(1)" }));
    expect(body).toContain("<dt>Redress scheme</dt><dd>Not recorded</dd>");
    expect(body).toContain("<dt>Client money protection</dt><dd>Not recorded</dd>");
    expect(body).toContain("<dt>Fees</dt><dd>Not recorded</dd>");
    expect(body).not.toContain("javascript:");
    const none = block(await page({ ...LISTING.advertiser, cmp_state: "no_client_money", cmp_scheme: null }));
    expect(none).toContain("<dt>Client money protection</dt><dd>The agent states that it does not hold client money</dd>");
  });

  test("only a plain https address is made a link", async () => {
    const refused = [
      "http://prime.example.test/fees", // not https
      "//prime.example.test/fees",
      "/fees",
      "data:text/html,hello",
      "https://prime.example.test@other.example.test/fees", // a name before the host hides where it goes
      "https://localhost/fees", // no dot in the host
      "https://prime.example.test/fe es",
      "https://prime.example.test/fees\njavascript:alert(1)",
      'https://prime.example.test/"onmouseover="alert(1)',
      `https://prime.example.test/${"a".repeat(300)}`,
    ];
    for (const fees_url of refused) {
      const body = block(await page({ ...LISTING.advertiser, fees_url }));
      expect([fees_url, body.includes("<dt>Fees</dt><dd>Not recorded</dd>")]).toEqual([fees_url, true]);
      expect(body).not.toContain("See this agent");
    }
    const kept = await page({ ...LISTING.advertiser, fees_url: "https://prime.example.test/fees?page=1&year=2026" });
    expect(kept).toContain('<a href="https://prime.example.test/fees?page=1&amp;year=2026" rel="nofollow noopener noreferrer">');
  });

  test("everything the agent states is escaped, and a scheme the site does not know is not named", async () => {
    const body = await page({
      ...LISTING.advertiser,
      redress_scheme: "<b>made up</b>",
      redress_number: `<script>alert("x")</script>`,
      cmp_scheme: "new_scheme",
      cmp_number: "<i>7</i>",
    });
    expect(body).toContain("<dd>Another scheme, membership number &lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;</dd>");
    expect(body).toContain("<dd>Another scheme, membership number &lt;i&gt;7&lt;/i&gt;</dd>");
    expect(body).not.toContain("made up");
    expect(body).not.toContain("<i>7</i>");
    expect(body).not.toContain("<script>alert");
  });

  test("a private landlord is named and tagged, with no stated details and no claim of a review", async () => {
    const body = block(await page({ ...LISTING.advertiser, is_agent: false }, { advertiser_label: "R. Whitcombe" }));
    expect(body).toContain('<p class="advertiser__name">R. Whitcombe</p><span class="tag">Private landlord</span>');
    // Who the landlord is rests on the advertiser's word, and the block says so.
    expect(body).toContain(
      '<p class="advertiser__foot advertiser__foot--plain"><strong>This advertiser says they are the landlord.</strong> We have not checked this, and we do not check each advert.</p>',
    );
    expect(body).not.toContain("is let directly by its landlord");
    expect(body).not.toContain('class="stated"');
    expect(body).not.toMatch(/review/i);
    expect(body).not.toContain("Redress scheme");
    // The usual name of a landlord's adverts is not repeated as a tag.
    const plain = block(await page({ ...LISTING.advertiser, is_agent: false }, { advertiser_label: "Private landlord" }));
    expect(plain).toContain('<div class="advertiser__head"><p class="advertiser__name">Private landlord</p></div>');
  });

  test("an API that sends no advertiser still names who lists the home, and says nothing more", async () => {
    for (const advertiser of [null, undefined]) {
      const body = block(await page(advertiser));
      expect(body).toContain('<div class="advertiser__head"><p class="advertiser__name">Prime Property Management</p></div>');
      expect(body).toContain('<p class="advertiser__foot advertiser__foot--plain">We do not check each advert.</p>');
      expect(body).not.toContain('class="tag"');
      expect(body).not.toContain("Redress scheme");
    }
    expect(await page(null)).toContain('<p class="act__by">Listed by <strong>Prime Property Management</strong></p>');
  });

  test("the contact details of an agency are never on the page", async () => {
    // Spec 12, section 11: an agency's contact email and phone are never on the public site.
    const body = await page({ ...LISTING.advertiser, contact_email: "office@prime.example.test", contact_phone: "0113 496 0000" });
    expect(body).not.toContain("office@prime.example.test");
    expect(body).not.toContain("0113 496 0000");
  });

  test("no public page says that anyone checked an advertiser", async () => {
    api.on("GET", paths.locations, { status: 200, body: [] });
    const texts = [
      await agentsRoute().text(),
      await termsRoute().text(),
      await anyOther().text(),
      await page(LISTING.advertiser),
      await page(NOTHING_STATED),
      await page({ ...LISTING.advertiser, is_agent: false }),
      await page(LISTING.advertiser, { accepting_applications: false }),
      await toRent("/to-rent"),
      await toRent("/to-rent?location=Leeds&min_beds=2"),
      await toRent("/to-rent?location=Nowhere", searchOut([])),
    ];
    for (const body of texts) {
      expect(body).not.toMatch(REFUSED_WORDS);
      expect(body).not.toContain("\u2014");
    }
    expect(texts[3]).toContain("As stated by the agent.");
  });
});

describe("report a listing", () => {
  const post = (body: Record<string, string>) =>
    reportPost(req(`/property/${LISTING.slug}/report`, { method: "POST", body: new URLSearchParams(body) }), params({ slug: LISTING.slug }));

  test("the form posts without JavaScript and redirects to a page that says it was received", async () => {
    api.on("GET", paths.listing(LISTING.slug), { status: 200, body: LISTING });
    api.on("POST", paths.reports, { status: 202, body: { received: true } });
    const form = await reportGet(req(`/property/${LISTING.slug}/report`), params({ slug: LISTING.slug }));
    const page = await form.text();
    expect(form.headers.get("cache-control")).toBe("no-store");
    plainPage(form, page);
    expect(page).toContain(`<form class="form report-grid__form" method="post" action="/property/${LISTING.slug}/report">`);
    expect(page).toContain('<meta name="robots" content="noindex">');
    expect(page).toContain('<h1 class="h1">Report this listing</h1>');
    expect(page).toContain(`<li><a href="/property/${LISTING.slug}">Back to the listing</a></li>`);
    // The trap field: hidden from people, left empty by them.
    expect(page).toContain('<div hidden><label for="website">Leave this empty</label><input id="website" name="website" tabindex="-1" autocomplete="off"></div>');
    // Six reasons in the mockup's order, each with a line of explanation, one required.
    const reasons = [...page.matchAll(/<input type="radio" name="reason" value="([a-z_]+)" required>/g)].map((m) => m[1]);
    expect(reasons).toEqual(["scam", "misleading", "already_let", "discriminatory", "offensive", "other"]);
    expect(page).toContain('<span class="reason__text">Suspected scam<span class="reason__hint">Asks for money before a viewing, or looks fake</span></span>');
    expect(page).toContain('<textarea class="textarea" name="note" maxlength="1000" rows="5" aria-describedby="note-hint"></textarea>');
    expect(page).toContain('<input class="input" type="email" name="contact_email" autocomplete="email" value="" aria-describedby="email-hint">');
    // What is being reported, and what to do if money has already changed hands.
    expect(page).toContain('<p class="h4">Bright two-bed flat near the park</p>');
    expect(page).toContain('<p class="small">£1,450 a month, listed by Prime Property Management</p>');
    expect(page).toContain("If you have already paid someone");
    const posted = await post({ reason: "scam", note: "Asked for money", contact_email: "", website: "" });
    expect(posted.status).toBe(303);
    expect(posted.headers.get("location")).toBe(`/property/${LISTING.slug}/report?sent=1`);
    const sent = api.seen.find((s) => s.path === paths.reports);
    expect(sent?.body).toEqual({ slug: LISTING.slug, reason: "scam", note: "Asked for money", contact_email: null, website: null });
    expect(sent?.headers["x-forwarded-for"]).toBe(XFF);
    const thanks = await reportGet(req(`/property/${LISTING.slug}/report?sent=1`), params({ slug: LISTING.slug }));
    const done = await thanks.text();
    plainPage(thanks, done);
    expect(done).toContain('<h1 class="h1">Report received</h1>');
    expect(done).toContain('<p class="lede">Thank you. Your report has been sent to our team.</p>');
    expect(done).toContain(`<a class="btn btn--primary" href="/property/${LISTING.slug}">Back to the listing</a><a class="btn btn--secondary" href="/to-rent">Search homes</a>`);
    expect(done).not.toContain("<form");
  });

  test("what the trap field holds is passed on for the API to judge", async () => {
    api.on("POST", paths.reports, { status: 202, body: { received: true } });
    expect((await post({ reason: "other", website: "https://spam.example" })).status).toBe(303);
    expect(api.seen.find((s) => s.path === paths.reports)?.body).toMatchObject({ website: "https://spam.example" });
  });

  test("too many reports and bad input are shown on the form, with what was typed still in it", async () => {
    api.on("GET", paths.listing(LISTING.slug), { status: 200, body: LISTING });
    api.on("POST", paths.reports, { status: 429, body: { type: "rate-limited", status: 429, detail: "Too many reports, please try again later" } });
    const limited = await post({ reason: "scam", note: "They asked for a deposit", contact_email: "renter@example.test" });
    const limitedBody = await limited.text();
    expect(limited.status).toBe(429);
    expect(limited.headers.get("cache-control")).toBe("no-store");
    expect(limitedBody).toContain('<p class="error error--box" role="alert">Too many reports, please try again later</p>');
    expect(limitedBody).toContain('<input type="radio" name="reason" value="scam" required checked>');
    expect(limitedBody).toContain(">They asked for a deposit</textarea>");
    expect(limitedBody).toContain('value="renter@example.test"');
    api.on("POST", paths.reports, {
      status: 422,
      body: {
        type: "validation-error",
        status: 422,
        errors: [
          { loc: ["body", "reason"], msg: "Input should be 'scam'" },
          { loc: ["body", "contact_email"], msg: "value is not a valid email address: The part after the @-sign is not valid. It should have a period." },
          { loc: ["body", "note"], msg: "String should have at most 1000 characters" },
        ],
      },
    });
    const invalid = await post({ note: "No reason", contact_email: "not-an-email" });
    const invalidBody = await invalid.text();
    expect(invalid.status).toBe(422);
    plainPage(invalid, invalidBody);
    expect(invalidBody).toContain("No reason</textarea>");
    expect(invalidBody).toContain('<fieldset class="fieldset" aria-describedby="reason-error">');
    expect(invalidBody).toContain('<p class="error" id="reason-error" role="alert">Choose what is wrong with the listing</p>');
    expect(invalidBody).toContain('value="not-an-email" aria-describedby="email-hint contact_email-error" aria-invalid="true">');
    expect(invalidBody).toContain('<p class="error" id="contact_email-error" role="alert">Enter a full email address, like name@example.com, or leave this empty</p>');
    expect(invalidBody).toContain('<p class="error" id="note-error" role="alert">Keep this to 1,000 characters or fewer</p>');
    expect(invalidBody).not.toMatch(/@-sign|String should/);
  });

  test("what was typed comes back escaped", async () => {
    api.on("GET", paths.listing(LISTING.slug), { status: 200, body: { ...LISTING, headline: EVIL, advertiser_label: EVIL, area_label: EVIL } });
    api.on("POST", paths.reports, { status: 422, body: { status: 422, errors: [{ loc: ["body", "note"], msg: EVIL }] } });
    const body = await (await post({ reason: EVIL, note: `</textarea>${EVIL}`, contact_email: EVIL })).text();
    neverRaw(body);
    expect(body).toContain("&lt;/textarea&gt;");
    expect(body.match(/<\/textarea>/g)).toHaveLength(1);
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
    expect(page).toContain(`method="post" action="/property/${LISTING.slug}/report">`);
    expect(page).toContain("Choose what is wrong with the listing");
    expect(api.seen.some((s) => s.path === paths.reports)).toBe(false);
  });

  test("a listing that has gone has no report form", async () => {
    api.on("GET", paths.listing(LISTING.slug), GONE);
    api.on("POST", paths.reports, GONE);
    expect((await reportGet(req(`/property/${LISTING.slug}/report`), params({ slug: LISTING.slug }))).status).toBe(410);
    expect((await post({ reason: "scam" })).status).toBe(410);
    expect((await reportGet(req("/property/nope/report"), params({ slug: "nope" }))).status).toBe(410);
  });
});

describe("pages for agents", () => {
  test("/for-letting-agents explains the offer and links to sign-up in the app", async () => {
    const r = agentsRoute();
    const body = await r.text();
    expect(r.status).toBe(200);
    expect(r.headers.get("cache-control")).toBe("public, max-age=60");
    plainPage(r, body);
    expect(body).toContain("<title>For letting agents and landlords | Property Platform</title>");
    expect(body).toContain(`<link rel="canonical" href="${SITE}/for-letting-agents">`);
    expect(body).not.toContain("noindex");
    expect(body).toContain('<h1 class="display" id="agents-h1">Advertise a home. Run the whole let from one place.</h1>');
    // The facts the page has always stated: quick to set up, reviewed once, own sign-ins.
    expect(body).toContain("Three steps, about two minutes. The review happens once.");
    expect(body).toContain("We review your agency once, before that first advert goes live. After that your adverts go live when you publish them.");
    expect(body).toContain("Renters see these on your adverts, as stated by you.");
    expect(body).toContain("your tenant and landlord each see their side of it");
    // Both buttons go to sign-up in the app, which asks for sign-in first; the small link to sign-in.
    expect(body.match(new RegExp(`href="${APP}/start-agency">Create your agency account</a>`, "g"))).toHaveLength(3); // hero, closing panel, footer
    expect(body).toContain(`<a class="btn btn--primary btn--lg" href="${APP}/start-agency">Create your agency account</a><a class="link-quiet" href="${APP}/">Already have an account? Sign in</a>`);
    expect(body).toContain('<a href="/to-rent?sort=newest">See what renters see</a>');
    expect(body.match(/<li class="ledger__row">/g)).toHaveLength(6);
    expect(body.match(/<li class="join__step">/g)).toHaveLength(3);
    expect(body.match(/<li class="nots__row">/g)).toHaveLength(4);
    // The example advert is labelled as one, and its photos are the site's own files.
    expect(body).toContain('<article class="home-card home-card--example" aria-label="An example advert">');
    expect(body).toContain("<strong>Your agency&#39;s name</strong>");
    expect(body).toContain(`<img src="${ASSETS}/img/int-living-blue-sofa-large.webp" srcset="${ASSETS}/img/int-living-blue-sofa-thumb.webp 800w, ${ASSETS}/img/int-living-blue-sofa-large.webp 1600w"`);
    expect(api.seen).toEqual([]); // a static page: no API call
  });

  test("/terms shows the version and says when it is a draft", async () => {
    const r = termsRoute();
    const body = await r.text();
    expect(r.status).toBe(200);
    expect(r.headers.get("cache-control")).toBe("public, max-age=60");
    plainPage(r, body);
    expect(body).toContain("<title>Terms of use | Property Platform</title>");
    expect(body).toContain('<h1 class="h1">Terms of use</h1>');
    expect(body).toContain(`<p class="small textpage__version">Version ${TERMS_VERSION}</p>`);
    expect(body.includes('<p class="notice">This is a draft.')).toBe(TERMS_VERSION.includes("draft"));
    expect(body).toContain("does not hold or move money");
    for (const section of TERMS) expect(body).toContain(`<h2 class="h3">${section.heading}</h2>`);
    expect(api.seen).toEqual([]); // a static page: no API call
  });

  test("the terms shipped with this build are a draft and say so before the text", async () => {
    // Spec 12, D5: the final text is the owner's to supply. Until then the page must say "draft".
    expect(TERMS_VERSION).toBe("2026-12-draft");
    const body = await termsRoute().text();
    const notice = body.indexOf("This is a draft. The final terms will replace it before the service opens to agencies.");
    expect(notice).toBeGreaterThan(body.indexOf('<h1 class="h1">Terms of use</h1>'));
    expect(notice).toBeLessThan(body.indexOf("<h2"));
  });

  test("a draft of the terms is not indexed, and the final terms are, by the version alone", async () => {
    const head = (body: string) => ({
      noindex: body.includes('<meta name="robots" content="noindex">'),
      canonical: /<link rel="canonical" href="([^"]*)">/.exec(body)?.[1] ?? null,
      notice: body.includes('<p class="notice">This is a draft.'),
    });
    // What this build ships: a draft.
    expect(head(await termsRoute().text())).toEqual({ noindex: true, canonical: null, notice: true });
    for (const version of ["2026-12-draft", "2027-01-draft-2", "draft-3", "2027-01-DRAFT"]) {
      const r = termsPage(undefined, version);
      const body = await r.text();
      expect(r.status).toBe(200);
      expect([version, head(body)]).toEqual([version, { noindex: true, canonical: null, notice: true }]);
      expect(body).toContain(`<p class="small textpage__version">Version ${version}</p>`);
    }
    // The final text: only the version changes, and the page is indexed with its own address.
    const final = termsPage(undefined, "2027-01");
    const body = await final.text();
    expect(final.status).toBe(200);
    expect(final.headers.get("cache-control")).toBe("public, max-age=60");
    expect(head(body)).toEqual({ noindex: false, canonical: `${SITE}/terms`, notice: false });
    expect(body).not.toContain("noindex");
    expect(body).toContain('<p class="small textpage__version">Version 2027-01</p>');
    for (const section of TERMS) expect(body).toContain(`<h2 class="h3">${section.heading}</h2>`);
    // Either way the footer of every page links to the terms: an agency reads them to sign up.
    expect(body).toContain('<li><a href="/terms">Terms of use</a></li>');
    expect(await termsRoute().text()).toContain('<li><a href="/terms">Terms of use</a></li>');
  });

  test("the two pages answer when the API cannot be reached", async () => {
    const saved = process.env.MARKETPLACE_API_URL;
    process.env.MARKETPLACE_API_URL = "http://127.0.0.1:9"; // nothing listens there
    try {
      expect(agentsRoute().status).toBe(200);
      expect(termsRoute().status).toBe(200);
    } finally {
      process.env.MARKETPLACE_API_URL = saved;
    }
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
    for (const path of ["/to-rent", "/for-letting-agents", "/to-rent/leeds", "/to-rent/leeds/ls6", "/to-rent/newcastle-upon-tyne/ne1"]) {
      expect(xml).toContain(`<url><loc>${SITE}${path}</loc></url>`);
    }
    // The terms this build ships are a draft, which the sitemap leaves out.
    expect(TERMS_VERSION).toContain("draft");
    expect(xml).not.toContain("/terms");
    expect(xml).toContain(`<url><loc>${SITE}/property/aaaaaaaaaaaa</loc><lastmod>2026-12-10T09:00:00Z</lastmod></url>`);
    expect(xml).toContain(`<url><loc>${SITE}/property/bbbbbbbbbbbb</loc><lastmod>2026-12-11T10:30:00.123456Z</lastmod></url>`);
    expect(xml).not.toContain("site-assets");
    // No page walk: one call for the areas, one for the slugs, both with the crawler's address.
    expect(api.seen.map((s) => s.path).sort()).toEqual([paths.areas, paths.sitemap].sort());
    expect(api.seen.every((s) => s.headers["x-forwarded-for"] === XFF)).toBe(true);
  });

  test("the sitemap lists the terms only when they are not a draft", () => {
    const xml = (version?: string) => sitemapXml(config(), AREAS, [{ slug: "aaaaaaaaaaaa", updated_at: "2026-12-10T09:00:00Z" }], version);
    const terms = `<url><loc>${SITE}/terms</loc></url>`;
    for (const version of ["2026-12-draft", "2027-01-draft-2", "draft-3", "2027-01-DRAFT"]) {
      expect([version, xml(version).includes("/terms")]).toEqual([version, false]);
      // Nothing else is lost with it.
      expect(xml(version)).toContain(`<url><loc>${SITE}/for-letting-agents</loc></url>`);
      expect(xml(version)).toContain(`<url><loc>${SITE}/to-rent/leeds</loc></url>`);
      expect(xml(version)).toContain(`<loc>${SITE}/property/aaaaaaaaaaaa</loc>`);
    }
    expect(xml("2027-01")).toContain(terms);
    expect(xml("2027-01").replace(`${terms}\n`, "")).toBe(xml("2026-12-draft"));
    expect(xml().includes(terms)).toBe(!TERMS_VERSION.includes("draft"));
  });

  test("robots.txt lets a search engine fetch the terms even as a draft, to read that they are not to be indexed", async () => {
    expect(await robotsRoute().text()).toContain("Allow: /terms\n");
  });

  test("an API rate limit is a 429 with Retry-After, not a 503", async () => {
    api.on("GET", paths.sitemap, { status: 429, body: { type: "rate-limited", status: 429 } });
    const limited = await sitemapRoute(req("/sitemap.xml"));
    expect(limited.status).toBe(429);
    expect(limited.headers.get("retry-after")).toBe("60");
    expect(limited.headers.get("cache-control")).toBe("no-store");
    api.on("GET", paths.search, { status: 429, body: { type: "rate-limited", status: 429 } });
    for (const path of ["/to-rent", "/to-rent?sort=newest"]) {
      const page = await toRentRoute(req(path));
      expect(page.status).toBe(429);
      expect(page.headers.get("retry-after")).toBe("60");
      const body = await page.text();
      plainPage(page, body);
      expect(body).toContain('<h1 class="h1">Too many requests</h1>');
    }
  });

  test("robots allows the public pages and the site's own files only", async () => {
    const text = await robotsRoute().text();
    expect(text).toBe(
      `User-agent: *\nAllow: /to-rent\nAllow: /property/\nAllow: /for-letting-agents\nAllow: /terms\nAllow: /site-assets/\nDisallow: /property/*/report\nDisallow: /\n\nSitemap: ${SITE}/sitemap.xml\n`,
    );
  });

  test("a broken percent sign in the path is our own 404, and nothing else is stopped", async () => {
    for (const path of ["/to-rent/%zz", "/property/%ff", "/%", "/terms/%E0%A4"]) {
      const r = proxy(new NextRequest(`${SITE}${path}`));
      expect([path, r?.status]).toEqual([path, 404]);
      expect(await r?.text()).toContain('<h1 class="h1">Page not found</h1>');
    }
    for (const path of ["/to-rent/%25", "/to-rent/caf%C3%A9", "/to-rent?location=%zz"]) expect([path, proxy(new NextRequest(`${SITE}${path}`))]).toEqual([path, undefined]);
  });

  test("any other path is our own 404, in the same frame", async () => {
    const r = anyOther();
    const body = await r.text();
    expect(r.status).toBe(404);
    plainPage(r, body);
    expect(body).toContain('<p aria-hidden="true"><span class="plate notfound__plate"><span class="plate__name">No such page</span> <span class="plate__code">404</span></span></p>');
    expect(body).toContain('<h1 class="h1">Page not found</h1>');
    expect(body).toContain('<a class="btn btn--primary btn--lg" href="/to-rent#search">Search homes to rent</a>');
    expect(body).toContain('<meta name="robots" content="noindex">');
    expect(api.seen).toEqual([]);
  });
});
