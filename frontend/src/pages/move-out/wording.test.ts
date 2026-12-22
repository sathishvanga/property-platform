import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

// Spec 9, sections 1 and 10: the app records what happened and never judges it.
const BANNED = /\b(compliant|compliance|valid|invalid|legal|lawful|statutory|deadline)\b|\u2014/i;
const PAGES = join(__dirname, "..");
const isSource = (f: string) => /\.tsx?$/.test(f) && !/\.test\.tsx?$/.test(f);
const dir = (name: string) => readdirSync(join(PAGES, name)).filter(isSource).map((f) => join(PAGES, name, f));

// The move-out screens, plus the tenancy and notification files this feature changed.
const CHANGED = [
  "TenanciesList.tsx",
  "TenanciesCard.tsx",
  "TenancyDetail.tsx",
  "ActiveManagement.tsx",
  "MyTenancy.tsx",
  "queries.ts",
].map((f) => join(PAGES, "tenancies", f));
const FILES = [...dir("move-out"), ...CHANGED, join(PAGES, "notifications", "labels.ts"), join(PAGES, "..", "lib", "labels.ts")];

test("no move-out screen text judges a notice, a deposit or a deduction", () => {
  expect(FILES.length).toBeGreaterThan(15);
  for (const file of FILES) {
    // Quoted strings, template strings (with any ${..} inside) and JSX text, braces included.
    const strings = readFileSync(file, "utf8").match(/"[^"\n]*"|`[^`]*`|>[^<>]+</g) ?? [];
    for (const text of strings) expect(`${file}: ${text}`).not.toMatch(BANNED);
  }
});

test("the check catches a banned word", () => {
  expect("The notice is valid").toMatch(BANNED);
  expect("A statutory deadline").toMatch(BANNED);
  expect("Notice {n} is valid").toMatch(BANNED);
  expect("Moved out \u2014 done").toMatch(BANNED);
  expect("Not recorded").not.toMatch(BANNED);
});
