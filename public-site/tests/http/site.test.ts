import { spawn, type ChildProcess } from "node:child_process";
import { createServer } from "node:net";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { afterAll, beforeAll, expect, test } from "vitest";
import { isDraft } from "../../src/content/terms";
import { hashAssets } from "../../src/lib/assets";
import { AREAS, CARD, FakeApi, GONE, LISTING, paths, searchOut } from "../fake-api";

// The built site (`npm run build`), served by `next start`, fetched the way a browser without
// JavaScript or a search engine sees it.
const api = new FakeApi();
let site: ChildProcess;
let base = "";
// The version in the address of the site's own files, worked out from the files as the site does.
const VERSION = hashAssets("public/site-assets");
const ASSETS = `/site-assets/${VERSION}`;
const YEAR = "public, max-age=31536000, immutable";

async function freePort(): Promise<number> {
  return new Promise((resolve) => {
    const s = createServer().listen(0, "127.0.0.1", () => {
      const address = s.address();
      s.close(() => resolve(typeof address === "object" && address ? address.port : 0));
    });
  });
}

beforeAll(async () => {
  const apiUrl = await api.start();
  api.on("GET", paths.areas, { status: 200, body: AREAS });
  api.on("GET", paths.search, { status: 200, body: searchOut([CARD]) });
  api.on("GET", paths.listing(LISTING.slug), { status: 200, body: LISTING });
  api.on("GET", paths.listing("abcdefABCDEF"), GONE);
  api.on("POST", paths.reports, { status: 202, body: { received: true } });
  api.on("GET", paths.sitemap, { status: 200, body: { listings: [{ slug: LISTING.slug, updated_at: "2026-12-10T09:00:00Z" }] } });
  const port = await freePort();
  base = `http://127.0.0.1:${port}`;
  site = spawn("node_modules/.bin/next", ["start", "-p", String(port), "-H", "127.0.0.1"], {
    env: { ...process.env, MARKETPLACE_API_URL: apiUrl, SITE_URL: "https://homes.example.com", NODE_ENV: "production" },
    stdio: "ignore",
  });
  for (let i = 0; i < 100; i += 1) {
    try {
      await fetch(`${base}/robots.txt`);
      return;
    } catch {
      await new Promise((r) => setTimeout(r, 200));
    }
  }
  throw new Error("the site did not start");
});

afterAll(async () => {
  site.kill();
  await api.stop();
});

async function get(path: string): Promise<{ status: number; body: string; headers: Headers }> {
  const r = await fetch(`${base}${path}`, { redirect: "manual" });
  return { status: r.status, body: await r.text(), headers: r.headers };
}

/** Whether a Cache-Control header lets nothing keep the answer for more than a minute. */
function briefly(cacheControl: string | null): boolean {
  if (!cacheControl || /no-store|no-cache/.test(cacheControl)) return true;
  const age = /max-age=(\d+)/.exec(cacheControl);
  return !cacheControl.includes("immutable") && age !== null && Number(age[1]) <= 60;
}

test("every page type answers the right status with no cookies and no script but the site's own file", async () => {
  const pages: [string, number][] = [
    ["/to-rent", 200],
    ["/to-rent?location=Leeds&property_type=flat", 200],
    ["/to-rent?sort=newest", 200],
    ["/to-rent/leeds", 200],
    ["/to-rent/leeds/ls6", 200],
    ["/to-rent/york", 404],
    [`/property/${LISTING.slug}`, 200],
    [`/property/${LISTING.slug}/report`, 200],
    ["/property/abcdefABCDEF", 410],
    ["/for-letting-agents", 200],
    ["/terms", 200],
    ["/terms/anything", 404],
    ["/somewhere/else", 404],
    // A broken percent sign: the framework alone answers these with a bare 500.
    ["/to-rent/%zz", 404],
    ["/property/%ff", 404],
    ["/%zz", 404],
    ["/site-assets/%zz", 404],
    ["/to-rent/%25", 404],
  ];
  for (const [path, status] of pages) {
    const r = await get(path);
    expect([path, r.status]).toEqual([path, status]);
    expect(r.headers.get("set-cookie")).toBeNull();
    // The content policy allows scripts from the site's own origin only: one file, nothing inline.
    const scripts = r.body.replace(/<script type="application\/ld\+json">[\s\S]*?<\/script>/g, "").match(/<script[^>]*>[\s\S]*?<\/script>/gi) ?? [];
    expect([path, scripts]).toEqual([path, [`<script src="${ASSETS}/site.js" defer></script>`]]);
    expect(r.body).not.toMatch(/<[^>]+\s(style|on[a-z]+)=/i);
    expect(r.body).toContain(`<link rel="stylesheet" href="${ASSETS}/site.css">`);
    expect(r.body).toContain(`<link rel="preload" href="${ASSETS}/fonts/archivo-variable-latin.woff2" as="font" type="font/woff2" crossorigin>`);
  }
});

test("/to-rent is the home page, and the results as soon as it carries a search", async () => {
  const home = await get("/to-rent");
  expect(home.headers.get("cache-control")).toBe("public, max-age=60");
  expect(home.body).toContain('<h1 class="display hero__title">');
  expect(home.body).not.toContain("noindex");
  const results = await get("/to-rent?location=&min_beds=&max_rent_pcm=");
  expect(results.headers.get("cache-control")).toBe("public, max-age=60");
  expect(results.body).toContain('<h1 class="h1 search-head__title">Homes to rent</h1>');
  expect(results.body).toContain('<meta name="robots" content="noindex">');
  // The home page names itself as canonical; results, which are not indexed, name no page.
  expect(home.body).toContain('<link rel="canonical" href="https://homes.example.com/to-rent">');
  expect(results.body).not.toContain('rel="canonical"');
});

test("the site's own files are served under the version of this build, to be kept for a year", async () => {
  const files: [string, string][] = [
    ["site.css", "text/css"],
    ["site.js", "application/javascript"],
    ["fonts/archivo-variable-latin.woff2", "font/woff2"],
    ["fonts/archivo-variable-latin-ext.woff2", "font/woff2"],
    ["img/int-living-plants-large.webp", "image/webp"],
  ];
  for (const [file, type] of files) {
    const r = await fetch(`${base}${ASSETS}/${file}`);
    const bytes = Buffer.from(await r.arrayBuffer());
    expect([file, r.status]).toEqual([file, 200]);
    expect([file, r.headers.get("cache-control")]).toEqual([file, YEAR]);
    expect(r.headers.get("content-type")).toContain(type);
    expect(r.headers.get("set-cookie")).toBeNull();
    // Byte for byte the file in the repository.
    const sha = (data: Buffer) => createHash("sha256").update(data).digest("hex");
    expect([file, sha(bytes)]).toEqual([file, sha(readFileSync(`public/site-assets/${file}`))]);
  }
});

test("only a file this build holds, under this build's version, is told to be kept", async () => {
  // Another release's version (a page cached across a deploy): the file, with no long lifetime.
  const other = await fetch(`${base}/site-assets/v0000000000/site.css`);
  expect(other.status).toBe(200);
  expect(other.headers.get("cache-control")).not.toContain("immutable");
  expect(other.headers.get("cache-control")).not.toContain("31536000");
  // The same without a version.
  const plain = await fetch(`${base}/site-assets/site.css`);
  expect(plain.status).toBe(200);
  expect(plain.headers.get("cache-control")).not.toContain("immutable");
  // No such file: our own 404, never to be kept for long.
  for (const path of [`${ASSETS}/nothing.css`, `${ASSETS}/fonts/nothing.woff2`, "/site-assets/nothing.css", "/site-assets", ASSETS, `${ASSETS}/fonts`, `${ASSETS}/../../package.json`, `${ASSETS}/%2e%2e/%2e%2e/package.json`]) {
    const r = await get(path);
    expect([path, r.status]).toEqual([path, 404]);
    expect([path, briefly(r.headers.get("cache-control"))]).toEqual([path, true]);
    expect(r.body).not.toContain('"dependencies"');
  }
  // Something that only looks like a version is not one.
  expect((await get("/site-assets/vXYZ/site.css")).status).toBe(404);
});

test("a file name in other letter case is not this build's file: a 404 that is not kept", async () => {
  // The files are found by their exact names, so the header rules must be matched the same
  // way. When they were not, these addresses answered 404 with the one-year lifetime.
  const paths = [
    `${ASSETS}/SITE.CSS`,
    `${ASSETS}/Site.Js`,
    `${ASSETS}/fonts/ARCHIVO-variable-latin.woff2`,
    `${ASSETS}/Fonts/archivo-variable-latin.woff2`,
    `${ASSETS}/IMG/int-living-plants-large.webp`,
    "/site-assets/SITE.CSS",
  ];
  for (const path of paths) {
    for (const method of ["GET", "HEAD"]) {
      const r = await fetch(`${base}${path}`, { method, redirect: "manual" });
      await r.arrayBuffer();
      expect([method, path, r.status]).toEqual([method, path, 404]);
      expect([method, path, r.headers.get("cache-control")]).toEqual([method, path, "public, max-age=60"]);
    }
  }
  // The version or the folder in other letter case is not this build's address either: like
  // another release's version it may still find the file, but never with the long lifetime.
  for (const path of [`/site-assets/${VERSION.toUpperCase()}/site.css`, `/SITE-ASSETS/${VERSION}/site.css`, `/Site-Assets/${VERSION}/fonts/archivo-variable-latin.woff2`]) {
    const r = await fetch(`${base}${path}`, { redirect: "manual" });
    await r.arrayBuffer();
    expect([path, briefly(r.headers.get("cache-control"))]).toEqual([path, true]);
  }
  // The right names keep the year, so the rule above did not simply switch the lifetime off.
  const right = await fetch(`${base}${ASSETS}/site.css`, { method: "HEAD" });
  expect([right.status, right.headers.get("cache-control")]).toEqual([200, YEAR]);
});

test("the stylesheet finds its fonts beside it, under the same version", async () => {
  const css = await (await fetch(`${base}${ASSETS}/site.css`)).text();
  const urls = [...css.matchAll(/url\(["']?([^"')]+)["']?\)/g)].map((m) => m[1] ?? "");
  expect(urls.filter((u) => u.endsWith(".woff2")).sort()).toEqual(["fonts/archivo-variable-latin-ext.woff2", "fonts/archivo-variable-latin.woff2"]);
  for (const url of urls) {
    // Relative addresses only: nothing is fetched from another site.
    expect(url).not.toMatch(/^(https?:)?\/\//);
    if (url.startsWith("data:")) continue;
    const r = await fetch(new URL(url, `${base}${ASSETS}/site.css`));
    expect([url, r.status, r.headers.get("cache-control")]).toEqual([url, 200, YEAR]);
  }
});

test("sitemap and robots", async () => {
  const sitemap = await get("/sitemap.xml");
  expect(sitemap.status).toBe(200);
  expect(sitemap.body).toContain("<loc>https://homes.example.com/property/k3J9xQ2mP0aZ</loc><lastmod>2026-12-10T09:00:00Z</lastmod>");
  expect(sitemap.body).toContain("<loc>https://homes.example.com/for-letting-agents</loc>");
  const robots = await get("/robots.txt");
  expect(robots.body).toContain("Sitemap: https://homes.example.com/sitemap.xml");
  expect(robots.body).toContain("Allow: /for-letting-agents\nAllow: /terms\nAllow: /site-assets/\n");
  // The terms: out of the sitemap and not indexed while this build's version is a draft, and
  // back in both when it is not. Either way a search engine may fetch the page.
  const terms = await get("/terms");
  expect(terms.status).toBe(200);
  expect(sitemap.body.includes("<loc>https://homes.example.com/terms</loc>")).toBe(!isDraft());
  expect(terms.body.includes('<meta name="robots" content="noindex">')).toBe(isDraft());
  expect(terms.body.includes('<link rel="canonical" href="https://homes.example.com/terms">')).toBe(!isDraft());
  expect(terms.body.includes('<p class="notice">This is a draft.')).toBe(isDraft());
});

test("the listing of an agent says what the agent states, and the page for agents links to the app", async () => {
  const listing = await get(`/property/${LISTING.slug}`);
  expect(listing.body).toContain("<strong>As stated by the agent.</strong> Property Platform has not checked these details.");
  expect(listing.body).toContain("<dt>Redress scheme</dt><dd>The Property Ombudsman, membership number T01234</dd>");
  // No APP_URL in this run: the app is on the site's own origin, as it is in AWS.
  expect(listing.body).toContain(`href="https://homes.example.com/apply/${LISTING.slug}#viewing">Request a viewing</a>`);
  expect(listing.body).toContain(`href="https://homes.example.com/apply/${LISTING.slug}">Apply for this home</a>`);
  const agents = await get("/for-letting-agents");
  expect(agents.headers.get("cache-control")).toBe("public, max-age=60");
  expect(agents.body).toContain('<a class="btn btn--primary btn--lg" href="https://homes.example.com/start-agency">Create your agency account</a>');
  expect(agents.body).toContain('<a class="btn btn--ghost site-nav__signin" href="https://homes.example.com/">Sign in</a>');
});

test("the report form works as a plain form post", async () => {
  const r = await fetch(`${base}/property/${LISTING.slug}/report`, {
    method: "POST",
    body: new URLSearchParams({ reason: "misleading", note: "", contact_email: "", website: "" }),
    redirect: "manual",
  });
  expect(r.status).toBe(303);
  expect(r.headers.get("location")).toContain(`/property/${LISTING.slug}/report?sent=1`);
});

test("with the API down every page that needs it is a 503 that is not cached", async () => {
  await api.stop();
  const r = await get(`/property/${LISTING.slug}`);
  expect(r.status).toBe(503);
  expect(r.headers.get("cache-control")).toBe("no-store");
  expect((await get("/to-rent")).status).toBe(503);
  // The two static pages call no API, so they still answer, and so do the site's own files.
  expect((await get("/for-letting-agents")).status).toBe(200);
  expect((await get("/terms")).status).toBe(200);
  expect((await fetch(`${base}${ASSETS}/site.css`)).status).toBe(200);
});
