import { describe, expect, test } from "vitest";
import { ABOUT_AGENT, CLIENT_MONEY_SCHEMES, REDRESS_SCHEMES, withMembershipNumber } from "@/content/advertiser";
import { AGENTS_PAGE } from "@/content/agents";
import { STATIC_PAGES } from "@/content/static-pages";
import { isDraft, TERMS, TERMS_PAGE, TERMS_VERSION, versionLine } from "@/content/terms";
import { safeFeesUrl } from "@/views/listing";

/** Every string inside a content module, however it is nested. */
function strings(value: unknown): string[] {
  if (typeof value === "string") return [value];
  if (Array.isArray(value)) return value.flatMap(strings);
  if (value && typeof value === "object") return Object.values(value).flatMap(strings);
  return [];
}

const CONTENT = { ABOUT_AGENT, CLIENT_MONEY_SCHEMES, REDRESS_SCHEMES, AGENTS_PAGE, STATIC_PAGES, TERMS, TERMS_PAGE };

describe("the words of the pages for agents", () => {
  test("no word says that the platform looked into an agency (spec 12, section 1.3)", () => {
    const all = strings(CONTENT);
    expect(all.length).toBeGreaterThan(30);
    for (const text of all) {
      expect(text).not.toMatch(/\b(verified|compliant|compliance|accredited|regulated|vetted|approved)\b/i);
      expect(text).not.toContain("\u2014"); // house style: no em dashes
    }
    expect(ABOUT_AGENT.asStated).toBe("These details are as stated by the agent. Property Platform has not checked them.");
    expect(ABOUT_AGENT.notRecorded).toBe("Not recorded");
  });

  test("a scheme is given with its membership number only when there is one", () => {
    expect(withMembershipNumber("Property Redress", "PRS001")).toBe("Property Redress, membership number PRS001");
    expect(withMembershipNumber("Property Redress", "")).toBe("Property Redress");
  });

  test("the terms are a draft exactly while the version says so", () => {
    expect(isDraft()).toBe(TERMS_VERSION.endsWith("-draft"));
    expect(isDraft("2027-01")).toBe(false);
    expect(isDraft("2027-01-draft")).toBe(true);
    expect(versionLine("2027-01")).toBe("Version 2027-01");
    expect(TERMS.every((section) => section.heading && section.paragraphs.length > 0)).toBe(true);
  });

  test("the footer, the sitemap and robots share one list of the pages with fixed text", () => {
    expect(STATIC_PAGES).toEqual([
      { path: "/for-letting-agents", label: "For letting agents" },
      { path: "/terms", label: "Terms of use" },
    ]);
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
