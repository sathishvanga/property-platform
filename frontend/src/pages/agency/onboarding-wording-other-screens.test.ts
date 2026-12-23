import { readFileSync } from "node:fs";
import { resolve } from "node:path";

// `onboarding-wording.test.ts` reads the folders this sub-project added (agency, people,
// operator) and the suspended banner. These are the older screens that gained words from it:
// the no-access screen, Home, Profile ("Your workspaces", Leave), the form for a landlord's
// own workspace, the Listings pages that show why a listing cannot be published, and the menu.
const SRC = resolve(__dirname, "../..");
const OTHER_SCREENS = [
  "pages/AccessChanged.tsx",
  "pages/Home.tsx",
  "pages/Profile.tsx",
  "pages/workspaces/StartWorkspace.tsx",
  "pages/listings/ListingsList.tsx",
  "pages/listings/ListingEditor.tsx",
  "pages/listings/PublishPanel.tsx",
  "layout/nav.ts",
];

const JUDGING = /\b(verified|verification|compliant|compliance|accredited|regulated|vetted|certified|trusted|guaranteed?)\b/i;
// None of these screens is the operator's, so none may say the platform approved anyone.
const APPROVED = /\bapproved?\b/i;
const DASH = /[\u2013\u2014]/;

/** The text a person can read: string literals and the text between tags. Code is left out. */
function wording(source: string): string[] {
  const strings = [...source.matchAll(/"([^"\n]*)"|`([^`]*)`/g)].map((m) => m[1] ?? m[2] ?? "");
  const text = [...source.matchAll(/>([^<>{}]+)</g)].map((m) => m[1]);
  return [...strings, ...text].map((s) => s.trim()).filter((s) => /[a-z]/i.test(s) && s.includes(" "));
}

const read = (file: string) => readFileSync(resolve(SRC, file), "utf8");

test("the screens are where this test looks for them, with the words it is for", () => {
  expect(read("pages/AccessChanged.tsx")).toContain("Set up a letting agency");
  expect(read("pages/Profile.tsx")).toContain("Your workspaces");
  expect(read("pages/Home.tsx")).toContain("AdvertisingNotice");
  expect(read("pages/listings/ListingsList.tsx")).toContain("AdvertisingNotice");
  expect(read("pages/listings/ListingEditor.tsx")).toContain("AdvertisingNotice");
  expect(read("layout/nav.ts")).toContain("Agency settings");
  for (const file of OTHER_SCREENS) expect(wording(read(file)).length, file).toBeGreaterThan(0);
});

test("no other screen of this sub-project judges an agency, says it was approved or uses a dash as punctuation", () => {
  for (const file of OTHER_SCREENS) {
    for (const phrase of wording(read(file))) {
      expect(JUDGING.test(phrase), `${file}: ${phrase}`).toBe(false);
      expect(APPROVED.test(phrase), `${file}: ${phrase}`).toBe(false);
      expect(DASH.test(phrase), `${file}: ${phrase}`).toBe(false);
    }
  }
});

test("the check catches what it is for", () => {
  expect(wording("<p>Your agency has been approved</p>")).toEqual(["Your agency has been approved"]);
  expect(APPROVED.test("Your agency has been approved")).toBe(true);
  expect(JUDGING.test("A trusted letting agent")).toBe(true);
  expect(DASH.test("Waiting \u2013 for review")).toBe(true);
  expect(APPROVED.test("Listings can be published once we have looked at your agency.")).toBe(false);
});
