import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, test } from "vitest";
import { ABOUT_AGENT, CLIENT_MONEY_SCHEMES, REDRESS_SCHEMES, withMembershipNumber } from "@/content/advertiser";
import { AGENTS_PAGE } from "@/content/agents";
import { ERROR_PAGES } from "@/content/errors";
import { HOME_PAGE } from "@/content/home";
import { LISTING_PAGE } from "@/content/listing";
import { REPORT_PAGE } from "@/content/report";
import { SEARCH_PAGE } from "@/content/search";
import { FRAME, SITE_NAME, SITE_TAGLINE } from "@/content/site";
import { indexedPages, STATIC_PAGES } from "@/content/static-pages";
import { isDraft, TERMS, TERMS_PAGE, TERMS_VERSION, versionLine } from "@/content/terms";
import { safeFeesUrl } from "@/views/listing";
import { REFUSED_WORDS } from "./words";

/** Every string inside a content module, however it is nested. Functions are called with plain words. */
function strings(value: unknown): string[] {
  if (typeof value === "string") return [value];
  if (typeof value === "function") return strings((value as (...args: unknown[]) => unknown)("Reading", "RG4", 3));
  if (Array.isArray(value)) return value.flatMap(strings);
  if (value && typeof value === "object") return Object.values(value).flatMap(strings);
  return [];
}

const CONTENT = {
  ABOUT_AGENT,
  CLIENT_MONEY_SCHEMES,
  REDRESS_SCHEMES,
  AGENTS_PAGE,
  ERROR_PAGES,
  FRAME,
  HOME_PAGE,
  LISTING_PAGE,
  REPORT_PAGE,
  SEARCH_PAGE,
  SITE_TAGLINE,
  STATIC_PAGES,
  TERMS,
  TERMS_PAGE,
};

function sourceFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    return entry.isDirectory() ? sourceFiles(path) : [path];
  });
}

describe("the words of the public pages", () => {
  test("no word says that the platform looked into an advertiser (spec 12, section 1.3)", () => {
    const all = strings(CONTENT);
    expect(all.length).toBeGreaterThan(150);
    for (const text of all) {
      expect(text).not.toMatch(REFUSED_WORDS);
      expect(text).not.toContain("\u2014"); // house style: no em dashes
    }
    expect(ABOUT_AGENT.statedLead).toBe("As stated by the agent.");
    expect(ABOUT_AGENT.statedText).toContain(`${SITE_NAME} has not checked these details.`);
    expect(ABOUT_AGENT.notRecorded).toBe("Not recorded");
  });

  test("what is said about reviews is only what happens: letting agents, once, before their first advert", () => {
    const about = strings(CONTENT).filter((text) => /review/i.test(text));
    expect(about.length).toBeGreaterThan(3);
    // The words speak of letting agents only: a look at a landlord does not show they own the home.
    for (const text of about) expect(text).not.toMatch(/review(ed|s)? (this|every|each|a) landlord|landlords? (is|are) reviewed/i);
  });

  test("no sentence promises what the platform does not do", () => {
    // The platform reviews letting agents once, takes reports and takes no payments. It does
    // not end scams, does not know who a private landlord is and does not look at each advert.
    const promises = [
      /\bwe (take away|remove|prevent|stop|block|end|eliminate|rule out)\b/i,
      /\b(scam|fraud)[- ](free|proof)\b/i,
      /\bno (scams?|fraud|fake (advertisers?|adverts?|landlords?|listings?))\b/i,
      /\bguarantee/i,
      /\bknow who is letting\b/i,
      /\b(is|are) let directly by\b/i,
      /\b(genuine|trusted|safe|secure|real) (advertisers?|landlords?|agents?|adverts?|listings?|homes?)\b/i,
      /\b(every|all|each) (advertisers?|landlords?|adverts?|listings?|homes?) (is|are|has been|have been) (reviewed|checked|looked at)\b/i,
    ];
    for (const text of strings(CONTENT)) {
      for (const promise of promises) expect([text, promise.test(text)]).toEqual([text, false]);
    }
    // The patterns do catch the sentences they were written for.
    for (const text of ["We take away both.", "Find a home to rent. Know who is letting it.", "This home is let directly by its landlord.", "Every advert is checked."]) {
      expect([text, promises.some((promise) => promise.test(text))]).toEqual([text, true]);
    }
    expect(HOME_PAGE.safer.lede).toBe("Most rental scams rely on a fake advertiser and a payment made in a hurry. Here is what we do about both.");
    expect(HOME_PAGE.safer.items).toHaveLength(3);
    // What a private landlord's block says rests on the advertiser's word, and says so.
    expect(ABOUT_AGENT.landlordLead).toBe("This advertiser says they are the landlord.");
    expect(ABOUT_AGENT.landlordText).toBe("We have not checked this, and we do not check each advert.");
  });

  test("the site's name is written in one place", () => {
    const files = [...sourceFiles("src"), ...sourceFiles("public/site-assets")].filter((f) => /\.(ts|css|js)$/.test(f) && !f.endsWith("schema.d.ts"));
    const naming = files.filter((f) => readFileSync(f, "utf8").includes(SITE_NAME));
    expect(naming).toEqual(["src/content/site.ts"]);
  });

  test("no file of the site holds an em dash", () => {
    const files = [...sourceFiles("src"), ...sourceFiles("public/site-assets"), "SITE-IMAGES.md", "Dockerfile", "next.config.ts"].filter(
      (f) => /\.(ts|css|js|md)$|Dockerfile$/.test(f) && !f.endsWith("schema.d.ts"),
    );
    for (const f of files) expect([f, readFileSync(f, "utf8").includes("\u2014")]).toEqual([f, false]);
  });

  test("a scheme is given with its membership number only when there is one", () => {
    expect(withMembershipNumber("Property Redress", "PRS001")).toBe("Property Redress, membership number PRS001");
    expect(withMembershipNumber("Property Redress", "")).toBe("Property Redress");
  });

  test("the terms are a draft exactly while the version says so", () => {
    expect(isDraft()).toBe(TERMS_VERSION.includes("draft"));
    expect(isDraft("2027-01")).toBe(false);
    expect(isDraft("1.0")).toBe(false);
    // The word anywhere in the version, in any letter case.
    for (const version of ["2027-01-draft", "2027-01-draft-2", "draft-3", "2027-01 (draft)", "2027-01-DRAFT", "Draft2"]) {
      expect([version, isDraft(version)]).toEqual([version, true]);
    }
    expect(versionLine("2027-01")).toBe("Version 2027-01");
    expect(TERMS.every((section) => section.heading && section.paragraphs.length > 0)).toBe(true);
  });

  test("the footer, the sitemap and robots share one list of the pages with fixed text", () => {
    expect(STATIC_PAGES).toEqual([
      { path: "/for-letting-agents", label: "For letting agents and landlords", footer: "How it works" },
      { path: "/terms", label: "Terms of use", footer: "Terms of use" },
    ]);
  });

  test("a draft of the terms is not among the pages search engines are asked to index", () => {
    const paths = (version?: string) => indexedPages(version).map((p) => p.path);
    expect(paths("2026-12-draft")).toEqual(["/for-letting-agents"]);
    expect(paths("2027-01-DRAFT-2")).toEqual(["/for-letting-agents"]);
    // The final version: the terms are back with no other change.
    expect(paths("2027-01")).toEqual(["/for-letting-agents", "/terms"]);
    expect(paths()).toEqual(isDraft() ? ["/for-letting-agents"] : ["/for-letting-agents", "/terms"]);
  });
});

describe("the fees link", () => {
  test("a plain https address is kept as the agent gave it", () => {
    for (const url of ["https://prime.example.test/fees", "https://www.prime.example.test/fees?year=2026&page=1#tenants", "https://PRIME.example.test"]) {
      expect(safeFeesUrl(url)).toBe(url);
    }
  });

  test("anything else is dropped", () => {
    const refused = [
      "",
      null,
      undefined,
      "prime.example.test/fees",
      "http://prime.example.test/fees",
      "ftp://prime.example.test/fees",
      "javascript:alert(1)",
      " https://prime.example.test/fees",
      "https://prime.example.test/fees ",
      "https://prime.example.test/fe\tes",
      "https://prime.example.test/fees\u0000",
      "https://prime.example.test/fees\u007f",
      "https://prime.example.test/<fees>",
      "https://prime.example.test/'fees'",
      "https://prime.example.test/`fees`",
      "https://prime.example.test\\@other.example.test/",
      "https://user:secret@prime.example.test/fees",
      "https://@prime.example.test/fees",
      "https:///fees",
      "https://localhost/fees",
      "https://./fees",
      "https://[::1/fees",
      `https://prime.example.test/${"a".repeat(280)}`,
    ];
    for (const url of refused) expect([url, safeFeesUrl(url)]).toEqual([url, null]);
  });
});
