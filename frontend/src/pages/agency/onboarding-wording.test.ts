import { readdirSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";

const PAGES = resolve(__dirname, "..");
const isSource = (file: string) => /\.tsx?$/.test(file) && !/\.test\.tsx?$/.test(file);
// What an agency, a landlord or a tenant reads. "approved" is banned here: the app says
// "Can advertise", never that the platform approved anyone.
const AGENCY_FILES = [
  ...["agency", "people"].flatMap((dir) => readdirSync(join(PAGES, dir)).map((f) => join(PAGES, dir, f))),
  resolve(PAGES, "../layout/WorkspaceBanner.tsx"),
].filter(isSource);
// What an operator reads. They decide, so "Approve" is their word; the judging words are still out.
const OPERATOR_FILES = readdirSync(join(PAGES, "operator"))
  .filter(isSource)
  .map((f) => join(PAGES, "operator", f));

const JUDGING = /\b(verified|verification|compliant|compliance|accredited|regulated|vetted|certified|trusted|guaranteed?)\b/i;
const APPROVED = /\bapproved?\b/i;
const DASH = /[\u2013\u2014]/;

/** The text a person can read: string literals and the text between tags. Code is left out. */
function wording(source: string): string[] {
  const strings = [...source.matchAll(/"([^"\n]*)"|`([^`]*)`/g)].map((m) => m[1] ?? m[2] ?? "");
  const text = [...source.matchAll(/>([^<>{}]+)</g)].map((m) => m[1]);
  return [...strings, ...text].map((s) => s.trim()).filter((s) => /[a-z]/i.test(s) && s.includes(" "));
}

test("the new screens are found", () => {
  expect(AGENCY_FILES.length).toBeGreaterThanOrEqual(15);
  expect(OPERATOR_FILES.length).toBeGreaterThanOrEqual(12);
  const names = [...AGENCY_FILES, ...OPERATOR_FILES].map((f) => f.split("/").slice(-2).join("/"));
  expect(names).toEqual(
    expect.arrayContaining([
      "agency/AgencySettings.tsx", "agency/AdvertisingNotice.tsx", "agency/StartAgency.tsx", "agency/GetStarted.tsx", "people/PeoplePage.tsx",
      "operator/Overview.tsx", "operator/Workspaces.tsx", "operator/WorkspacePage.tsx", "operator/WorkspaceDialogs.tsx", "operator/CreateAgency.tsx",
      "operator/Operators.tsx", "operator/Activity.tsx", "operator/Accounts.tsx", "operator/labels.ts",
    ]),
  );
});

test("no screen judges an agency or uses a dash as punctuation", () => {
  for (const file of [...AGENCY_FILES, ...OPERATOR_FILES]) {
    for (const phrase of wording(readFileSync(file, "utf8"))) {
      expect(JUDGING.test(phrase), `${file}: ${phrase}`).toBe(false);
      expect(DASH.test(phrase), `${file}: ${phrase}`).toBe(false);
    }
  }
});

test("nothing an agency reads says the platform approved it", () => {
  for (const file of AGENCY_FILES) {
    for (const phrase of wording(readFileSync(file, "utf8"))) {
      expect(APPROVED.test(phrase), `${file}: ${phrase}`).toBe(false);
    }
  }
});

test("the operator's own word for the state an agency reads as can advertise is the same", () => {
  // An operator approves; what both sides read afterwards is "Can advertise", never "Approved".
  const labels = readFileSync(join(PAGES, "operator", "labels.ts"), "utf8");
  expect(labels).toContain('approved: ["Can advertise", "green"]');
  expect(readFileSync(join(PAGES, "agency", "AgencySettings.tsx"), "utf8")).toContain('approved: { words: "Can advertise", tone: "green" }');
});

test("the check catches what it is for", () => {
  expect(wording('const a = "A verified agent";')).toEqual(["A verified agent"]);
  expect(wording("<p>Your agency is approved to advertise</p>")).toEqual(["Your agency is approved to advertise"]);
  expect(JUDGING.test("A verified agent")).toBe(true);
  expect(JUDGING.test("Guaranteed rent")).toBe(true);
  expect(APPROVED.test("Your agency is approved to advertise")).toBe(true);
  expect(DASH.test("Saved \u2014 thank you")).toBe(true);
  expect(JUDGING.test("These details are shown on your public listings as stated by you. Property Platform does not check them.")).toBe(false);
  // A state value in code is one word, so it is not wording.
  expect(wording('if (state === "approved") return;')).toEqual([]);
});
