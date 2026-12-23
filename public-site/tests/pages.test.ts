import { afterAll, beforeAll, beforeEach, describe, expect, test } from "vitest";
import { GET as areaPage } from "@/app/to-rent/[town]/route";
import { GET as districtPage } from "@/app/to-rent/[town]/[district]/route";
import { GET as searchRoute } from "@/app/to-rent/route";
import { GET as listingRoute } from "@/app/property/[slug]/route";
import { GET as reportGet, POST as reportPost } from "@/app/property/[slug]/report/route";
import { GET as sitemapRoute } from "@/app/sitemap.xml/route";
import { GET as robotsRoute } from "@/app/robots.txt/route";
import { GET as anyOther } from "@/app/[...path]/route";
import { GET as agentsRoute } from "@/app/for-letting-agents/route";
import { GET as termsRoute } from "@/app/terms/route";
import { TERMS, TERMS_VERSION } from "@/content/terms";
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

describe("pages for agents", () => {
  test("/for-letting-agents explains the offer and links to sign-up in the app", async () => {
    const r = agentsRoute();
    const body = await r.text();
    expect(r.status).toBe(200);
    expect(r.headers.get("cache-control")).toBe("public, max-age=60");
    noScriptsOrCookies(r, body);
    expect(body).toContain("<title>For letting agents | Property Platform</title>");
    expect(body).toContain(`<link rel="canonical" href="${SITE}/for-letting-agents">`);
    expect(body).not.toContain("noindex");
    expect(body).toContain("<h1>Run your lettings in one place</h1>");
    expect(body).toContain(
      "<p>Set up your agency in about two minutes. You can invite your team, add landlords and properties and create tenancies straight away.</p>",
    );
    expect(body).toContain(
      "<p>Advertise your properties on Property Platform. We look at each new agency once before its first listing goes live.</p>",
    );
    expect(body).toContain("<p>Your landlords and tenants get their own sign-in to see their tenancy, rent record, repairs and messages.</p>");
    expect(body).toContain('<a class="button" href="https://app.example.com/start-agency">Set up your agency</a>');
    expect(api.seen).toEqual([]); // a static page: no API call
  });

  test("/terms shows the version and says when it is a draft", async () => {
    const r = termsRoute();
    const body = await r.text();
    expect(r.status).toBe(200);
    expect(r.headers.get("cache-control")).toBe("public, max-age=60");
    noScriptsOrCookies(r, body);
    expect(body).toContain("<title>Terms of use | Property Platform</title>");
    expect(body).toContain(`<link rel="canonical" href="${SITE}/terms">`);
    expect(body).toContain("<h1>Terms of use</h1>");
    expect(body).toContain(`<p class="muted">Version ${TERMS_VERSION}</p>`);
    expect(body.includes('<p class="notice">This is a draft.')).toBe(TERMS_VERSION.endsWith("-draft"));
    expect(body).toContain("does not hold or move money");
    for (const section of TERMS) expect(body).toContain(`<h2>${section.heading}</h2>`);
    expect(api.seen).toEqual([]); // a static page: no API call
  });

  test("the terms shipped with this build are a draft and say so before the text", async () => {
    // Spec 12, D5: the final text is the owner's to supply. Until then the page must say "draft".
    expect(TERMS_VERSION).toBe("2026-12-draft");
    const body = await termsRoute().text();
    const notice = body.indexOf("This is a draft. The final terms will replace it before the service opens to agencies.");
    expect(notice).toBeGreaterThan(body.indexOf("<h1>Terms of use</h1>"));
    expect(notice).toBeLessThan(body.indexOf("<h2>"));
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

  test("every public page links to the page for agents and the terms", async () => {
    api.on("GET", paths.search, { status: 200, body: searchOut([CARD]) });
    const pages = [await (await searchRoute(req("/to-rent"))).text(), await anyOther().text(), await agentsRoute().text(), await termsRoute().text()];
    for (const body of pages) {
      const footer = body.slice(body.indexOf("<footer>"));
      expect(footer).toContain('<a href="/for-letting-agents">For letting agents</a>');
      expect(footer).toContain('<a href="/terms">Terms of use</a>');
    }
  });
});

describe("about this agent", () => {
  const page = async (advertiser: unknown) => {
    api.on("GET", paths.listing(LISTING.slug), { status: 200, body: { ...LISTING, advertiser } });
    return (await listingRoute(req(`/property/${LISTING.slug}`), params({ slug: LISTING.slug }))).text();
  };
  const NOTHING_STATED = { is_agent: true, redress_scheme: null, redress_number: "", cmp_state: "not_recorded", cmp_scheme: null, cmp_number: "", fees_url: "" };

  test("an agent's stated details are shown as stated, with the platform's disclaimer", async () => {
    const body = await page(LISTING.advertiser);
    expect(body).toContain('<h2 id="about-agent">About this agent</h2>');
    expect(body).toContain("These details are as stated by the agent. Property Platform has not checked them.");
    expect(body).toContain("<li>Redress scheme: The Property Ombudsman, membership number T01234</li>");
    expect(body).toContain("<li>Client money protection: Propertymark</li>");
    expect(body).toContain('<li>Fees: <a href="https://prime.example.test/fees" rel="nofollow noopener noreferrer">See the agent&#39;s fees</a></li>');
    // Under "Listed by", above the buttons (spec 12, section 9.11).
    const at = body.indexOf("About this agent");
    expect(at).toBeGreaterThan(body.indexOf("Listed by Prime Property Management"));
    expect(at).toBeLessThan(body.indexOf("Apply for this home"));
  });

  test("a client money scheme is shown with its membership number", async () => {
    const body = await page({ ...LISTING.advertiser, redress_scheme: "property_redress", redress_number: "", cmp_scheme: "client_money_protect", cmp_number: "CMP009" });
    expect(body).toContain("<li>Redress scheme: Property Redress</li>");
    expect(body).toContain("<li>Client money protection: Client Money Protect, membership number CMP009</li>");
  });

  test("what is not recorded says so, and a non-web link is never rendered", async () => {
    const body = await page({ ...NOTHING_STATED, fees_url: "javascript:alert(1)" });
    expect(body).toContain("<li>Redress scheme: Not recorded</li>");
    expect(body).toContain("<li>Client money protection: Not recorded</li>");
    expect(body).toContain("<li>Fees: Not recorded</li>");
    expect(body).not.toContain("javascript:");
    const none = await page({ ...LISTING.advertiser, cmp_state: "no_client_money", cmp_scheme: null });
    expect(none).toContain("<li>The agent states that it does not hold client money</li>");
    expect(none).not.toContain("Client money protection:");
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
      const body = await page({ ...LISTING.advertiser, fees_url });
      expect([fees_url, body.includes("<li>Fees: Not recorded</li>")]).toEqual([fees_url, true]);
      expect(body).not.toContain("See the agent");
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
    expect(body).toContain("<li>Redress scheme: Another scheme, membership number &lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;</li>");
    expect(body).toContain("<li>Client money protection: Another scheme, membership number &lt;i&gt;7&lt;/i&gt;</li>");
    expect(body).not.toContain("made up");
    expect(body).not.toContain("<i>7</i>");
    expect(body).not.toContain("<script>alert");
  });

  test("a private landlord, or an API that sends no advertiser, has no such block", async () => {
    expect(await page({ ...LISTING.advertiser, is_agent: false })).not.toContain("About this agent");
    expect(await page(null)).not.toContain("About this agent");
    expect(await page(undefined)).not.toContain("About this agent");
    // The rest of the page is as before.
    expect(await page(null)).toContain('<p class="muted">Listed by Prime Property Management</p>');
  });

  test("the contact details of an agency are never on the page", async () => {
    // Spec 12, section 11: an agency's contact email and phone are never on the public site.
    const body = await page({ ...LISTING.advertiser, contact_email: "office@prime.example.test", contact_phone: "0113 496 0000" });
    expect(body).not.toContain("office@prime.example.test");
    expect(body).not.toContain("0113 496 0000");
  });

  test("the new public text says what the agent states and never that anyone checked it", async () => {
    const banned = /\b(verified|compliant|compliance|accredited|regulated|vetted|approved)\b/i;
    const texts = [await agentsRoute().text(), await termsRoute().text(), await page(LISTING.advertiser), await page(NOTHING_STATED)];
    for (const body of texts) expect(body).not.toMatch(banned);
    expect(texts[2]).toContain("as stated by the agent");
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
    for (const path of ["/to-rent", "/for-letting-agents", "/terms", "/to-rent/leeds", "/to-rent/leeds/ls6", "/to-rent/newcastle-upon-tyne/ne1"]) {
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
      `User-agent: *\nAllow: /to-rent\nAllow: /property/\nAllow: /for-letting-agents\nAllow: /terms\nDisallow: /property/*/report\nDisallow: /\n\nSitemap: ${SITE}/sitemap.xml\n`,
    );
  });

  test("any other path is our own 404 without scripts", async () => {
    const r = anyOther();
    expect(r.status).toBe(404);
    noScriptsOrCookies(r, await r.text());
  });
});
