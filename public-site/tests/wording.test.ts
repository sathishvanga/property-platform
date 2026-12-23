import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, test } from "vitest";
import { REFUSED_WORDS } from "./words";

/**
 * Spec 12, section 1.3: the platform states, it does not vouch. `content.test.ts` holds every
 * string of the content modules to the refused words, and `pages.test.ts` every page it builds.
 * This reads the source itself, so a word typed straight into a view, a route, the script or
 * the stylesheet is caught too, and it adds the two words those lists leave out.
 */
const NEVER = /\b(verified|verification|compliant|compliance|accredited|regulated|vetted|certified|approved)\b/i;

function filesUnder(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    return entry.isDirectory() ? filesUnder(path) : [path];
  });
}

// The generated API types name fields the API has; nobody reads them on a page.
const SOURCES = [...filesUnder("src"), ...filesUnder("public/site-assets")].filter((f) => /\.(ts|tsx|js|css)$/.test(f) && !f.endsWith("schema.d.ts"));

describe("the words in the site's own source", () => {
  test("the views, the content, the routes, the script and the stylesheet are all read", () => {
    expect(SOURCES.length).toBeGreaterThan(30);
    for (const file of ["src/views/listing.ts", "src/views/agents.ts", "src/views/terms.ts", "src/content/advertiser.ts", "src/content/terms.ts", "src/app/terms/route.ts", "public/site-assets/site.js", "public/site-assets/site.css"]) {
      expect(SOURCES).toContain(file);
    }
  });

  test("no file says the platform looked into an advertiser", () => {
    for (const file of SOURCES) {
      const lines = readFileSync(file, "utf8").split("\n");
      const found = lines.flatMap((line, i) => (NEVER.test(line) ? [`${file}:${i + 1}: ${line.trim()}`] : []));
      expect(found).toEqual([]);
    }
  });

  test("this list holds every word the pages are checked for, and two more", () => {
    const words = (pattern: RegExp) => pattern.source.replace(/^\\b\(|\)\\b$/g, "").split("|");
    for (const word of words(REFUSED_WORDS)) expect(words(NEVER)).toContain(word);
    expect(words(NEVER)).toEqual(expect.arrayContaining(["verification", "certified"]));
    expect(NEVER.test("A certified letting agent")).toBe(true);
    expect(NEVER.test("As stated by the agent.")).toBe(false);
  });
});
