import { createServer, type IncomingMessage, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import type { Areas, Card, Listing, SearchOut } from "../src/api/client";

export type Seen = { method: string; path: string; query: URLSearchParams; headers: IncomingMessage["headers"]; body: unknown };
export type Reply = { status: number; body?: unknown };
export type Handler = (seen: Seen) => Reply | Promise<Reply>;

/** A handler that answers after `ms` milliseconds: a slow API. */
export function later(reply: Reply, ms: number): Handler {
  return () => new Promise((resolve) => setTimeout(() => resolve(reply), ms).unref());
}

/** A stand-in for the marketplace API: tests register answers per "METHOD /path". */
export class FakeApi {
  readonly seen: Seen[] = [];
  private routes = new Map<string, Handler>();
  private server: Server | null = null;
  url = "";

  on(method: string, path: string, handler: Handler | Reply): this {
    this.routes.set(`${method} ${path}`, typeof handler === "function" ? handler : () => handler);
    return this;
  }

  reset(): void {
    this.routes.clear();
    this.seen.length = 0;
  }

  /** How many requests to `path` have arrived so far. */
  count(path: string): number {
    return this.seen.filter((s) => s.path === path).length;
  }

  async start(): Promise<string> {
    this.server = createServer((req, res) => {
      let raw = "";
      req.on("data", (chunk) => (raw += chunk));
      req.on("end", () => {
        const url = new URL(req.url ?? "/", "http://fake");
        const seen: Seen = {
          method: req.method ?? "GET",
          path: url.pathname,
          query: url.searchParams,
          headers: req.headers,
          body: raw ? JSON.parse(raw) : null,
        };
        this.seen.push(seen);
        const handler = this.routes.get(`${seen.method} ${seen.path}`);
        const answer = handler ? handler(seen) : { status: 404, body: { type: "not-found", title: "Not found", status: 404 } };
        // A handler may take its time (a promise); the caller may have gone by then.
        void Promise.resolve(answer).then((reply) => {
          if (res.destroyed) return;
          res.writeHead(reply.status, { "content-type": "application/json" });
          res.end(reply.body === undefined ? "" : JSON.stringify(reply.body));
        });
      });
    });
    await new Promise<void>((resolve) => this.server?.listen(0, "127.0.0.1", resolve));
    this.url = `http://127.0.0.1:${(this.server?.address() as AddressInfo).port}`;
    return this.url;
  }

  async stop(): Promise<void> {
    const server = this.server;
    this.server = null;
    if (server) await new Promise<void>((resolve) => server.close(() => resolve()));
  }
}

const PREFIX = "/api/v1/public/marketplace";
export const paths = {
  search: `${PREFIX}/search`,
  areas: `${PREFIX}/areas`,
  locations: `${PREFIX}/locations`,
  reports: `${PREFIX}/reports`,
  sitemap: `${PREFIX}/sitemap`,
  listing: (slug: string) => `${PREFIX}/listings/${slug}`,
};

// The stand-in answers are checked against the types generated from the API's description
// (`satisfies`), so a field the API renames or drops fails the type check here too, and page
// tests cannot keep passing on data the API no longer sends.
export const PHOTO = {
  large_url: "https://dev.example.com/media/k3J9xQ2mP0aZ/11111111-1111-1111-1111-111111111111/large.webp",
  thumb_url: "https://dev.example.com/media/k3J9xQ2mP0aZ/11111111-1111-1111-1111-111111111111/thumb.webp",
  width: 1600,
  height: 1067,
} satisfies NonNullable<Card["photo"]>;

export const CARD = {
  slug: "k3J9xQ2mP0aZ",
  headline: "Bright two-bed flat near the park",
  town: "Leeds",
  postcode_district: "LS6",
  area_label: "Headingley",
  rent_pence: 145000,
  rent_frequency: "monthly",
  rent_pcm_pence: 145000,
  bedrooms: 2,
  property_type: "flat",
  advertiser_label: "Prime Property Management",
  photo: { ...PHOTO },
  distance_miles: null,
  available_from: "2099-01-15",
  accepting_applications: true,
  advertiser_is_agent: true,
} satisfies Card;

/** A card that differs from `CARD` where given, with its own slug. */
export function card(n: number, over: Record<string, unknown> = {}) {
  return { ...CARD, slug: `card${String(n).padStart(8, "0")}`, headline: `Home number ${n}`, ...over };
}

export const LISTING = {
  slug: "k3J9xQ2mP0aZ",
  headline: "Bright two-bed flat near the park",
  description: "A bright flat <b>with</b> a balcony.\nFive minutes from the station.",
  area_label: "Headingley",
  town: "Leeds",
  postcode_district: "LS6",
  property_type: "flat",
  bedrooms: 2,
  bathrooms: 1,
  furnishing: "furnished",
  rent_pence: 145000,
  rent_frequency: "monthly",
  rent_pcm_pence: 145000,
  deposit_pence: 150000,
  available_from: "2027-01-15",
  accepting_applications: true,
  published_at: "2026-12-10T09:00:00Z",
  advertiser_label: "Prime Property Management",
  photos: [{ ...PHOTO }],
  apply_path: "/apply/k3J9xQ2mP0aZ",
  advertiser: {
    is_agent: true,
    redress_scheme: "tpo",
    redress_number: "T01234",
    cmp_state: "member",
    cmp_scheme: "propertymark",
    cmp_number: "",
    fees_url: "https://prime.example.test/fees",
  },
} satisfies Listing;

export const AREAS = {
  towns: [
    { name: "Leeds", slug: "leeds", count: 3, districts: [{ district: "LS6", slug: "ls6", count: 3 }] },
    { name: "Newcastle upon Tyne", slug: "newcastle-upon-tyne", count: 1, districts: [{ district: "NE1", slug: "ne1", count: 1 }] },
  ],
} satisfies Areas;

/** A search answer. The items are left loose: tests also send what an older or a hostile API might. */
export function searchOut(items: unknown[], page = 1, total = items.length, totalPages = 1) {
  return { items, page, page_size: 24, total, total_pages: totalPages } satisfies Omit<SearchOut, "items"> & { items: unknown[] };
}

export const GONE = { status: 410, body: { type: "gone", title: "This property is no longer available", status: 410 } };
