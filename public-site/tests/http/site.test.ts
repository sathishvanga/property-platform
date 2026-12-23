import { spawn, type ChildProcess } from "node:child_process";
import { createServer } from "node:net";
import { afterAll, beforeAll, expect, test } from "vitest";
import { AREAS, CARD, FakeApi, GONE, LISTING, paths, searchOut } from "../fake-api";

// The built site (`npm run build`), served by `next start`, fetched the way a browser without
// JavaScript or a search engine sees it.
const api = new FakeApi();
let site: ChildProcess;
let base = "";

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

test("every page type answers the right status with no scripts and no cookies", async () => {
  const pages: [string, number][] = [
    ["/to-rent", 200],
    ["/to-rent?location=Leeds&property_type=flat", 200],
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
  ];
  for (const [path, status] of pages) {
    const r = await get(path);
    expect([path, r.status]).toEqual([path, status]);
    expect(r.headers.get("set-cookie")).toBeNull();
    expect(r.body.replace(/<script type="application\/ld\+json">[\s\S]*?<\/script>/g, "")).not.toMatch(/<script/i);
  }
});

test("sitemap and robots", async () => {
  const sitemap = await get("/sitemap.xml");
  expect(sitemap.status).toBe(200);
  expect(sitemap.body).toContain("<loc>https://homes.example.com/property/k3J9xQ2mP0aZ</loc><lastmod>2026-12-10T09:00:00Z</lastmod>");
  expect(sitemap.body).toContain("<loc>https://homes.example.com/for-letting-agents</loc>");
  expect(sitemap.body).toContain("<loc>https://homes.example.com/terms</loc>");
  const robots = await get("/robots.txt");
  expect(robots.body).toContain("Sitemap: https://homes.example.com/sitemap.xml");
  expect(robots.body).toContain("Allow: /for-letting-agents\nAllow: /terms\n");
});

test("the listing of an agent says what the agent states, and the page for agents links to the app", async () => {
  const listing = await get(`/property/${LISTING.slug}`);
  expect(listing.body).toContain("These details are as stated by the agent. Property Platform has not checked them.");
  expect(listing.body).toContain("<li>Redress scheme: The Property Ombudsman, membership number T01234</li>");
  const agents = await get("/for-letting-agents");
  expect(agents.headers.get("cache-control")).toBe("public, max-age=60");
  // No APP_URL in this run: the app is on the site's own origin, as it is in AWS.
  expect(agents.body).toContain('<a class="button" href="https://homes.example.com/start-agency">Set up your agency</a>');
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
  // The two static pages call no API, so they still answer.
  expect((await get("/for-letting-agents")).status).toBe(200);
  expect((await get("/terms")).status).toBe(200);
});
