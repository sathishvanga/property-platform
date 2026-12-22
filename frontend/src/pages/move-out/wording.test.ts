import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

// Spec 9, sections 1 and 10: the app records what happened and never judges it.
const BANNED = /\b(compliant|compliance|valid|invalid|legal|lawful|statutory|deadline)\b/i;
const DIR = join(__dirname);

test("no move-out screen text judges a notice, a deposit or a deduction", () => {
  const files = readdirSync(DIR).filter((f) => /\.tsx?$/.test(f) && !f.endsWith(".test.ts") && !f.endsWith(".test.tsx"));
  expect(files.length).toBeGreaterThan(5);
  for (const file of files) {
    const strings = readFileSync(join(DIR, file), "utf8").match(/"[^"\n]*"|`[^`]*`|>[^<>{}]+</g) ?? [];
    expect(strings.length).toBeGreaterThan(0);
    for (const text of strings) expect(`${file}: ${text}`).not.toMatch(BANNED);
  }
});

test("the check catches a banned word", () => {
  expect("The notice is valid").toMatch(BANNED);
  expect("A statutory deadline").toMatch(BANNED);
  expect("Not recorded").not.toMatch(BANNED);
});
