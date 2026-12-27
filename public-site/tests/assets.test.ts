import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, expect, test } from "vitest";
import { ASSET_VERSION_PATTERN, asset, assetFiles, assetVersion, hashAssets } from "@/lib/assets";

const made: string[] = [];
function folder(files: Record<string, string>): string {
  const dir = mkdtempSync(join(tmpdir(), "site-assets-"));
  made.push(dir);
  for (const [name, text] of Object.entries(files)) {
    mkdirSync(join(dir, name, ".."), { recursive: true });
    writeFileSync(join(dir, name), text);
  }
  return dir;
}
afterEach(() => {
  for (const dir of made.splice(0)) rmSync(dir, { recursive: true, force: true });
});

test("the version is the same for the same files and changes when any file does", () => {
  const files = { "site.css": "a{}", "fonts/one.woff2": "font" };
  const version = hashAssets(folder(files));
  expect(version).toMatch(new RegExp(`^${ASSET_VERSION_PATTERN}$`));
  expect(hashAssets(folder(files))).toBe(version);
  expect(hashAssets(folder({ ...files, "site.css": "a{ }" }))).not.toBe(version); // a changed file
  expect(hashAssets(folder({ ...files, "site.js": "" }))).not.toBe(version); // a new file
  expect(hashAssets(folder({ "site.css": "a{}", "fonts/two.woff2": "font" }))).not.toBe(version); // a renamed file
  // Where one file ends and the next begins is part of it.
  expect(hashAssets(folder({ ab: "c" }))).not.toBe(hashAssets(folder({ a: "bc" })));
});

test("every address of the site's own files carries the version of the files in the repository", () => {
  expect(assetVersion()).toBe(hashAssets("public/site-assets"));
  expect(asset("site.css")).toBe(`/site-assets/${assetVersion()}/site.css`);
  expect(assetFiles()).toEqual([
    "fonts/archivo-variable-latin-ext.woff2",
    "favicon.svg",
    "fonts/archivo-variable-latin.woff2",
    "img/int-flat-dining-large.webp",
    "img/int-flat-dining-thumb.webp",
    "img/int-living-blue-sofa-large.webp",
    "img/int-living-blue-sofa-thumb.webp",
    "img/int-living-plants-large.webp",
    "img/int-living-plants-thumb.webp",
    "site.css",
    "site.js",
  ]);
});

test("each photograph kept in the repository is listed as a placeholder to replace", () => {
  const notes = readFileSync("SITE-IMAGES.md", "utf8");
  const photos = new Set(assetFiles().filter((f) => f.startsWith("img/")).map((f) => f.replace(/^img\/|-(large|thumb)\.webp$/g, "")));
  expect(photos.size).toBe(3);
  for (const name of photos) {
    const line = notes.split("\n").find((l) => l.startsWith(`| \`${name}\``)) ?? "";
    expect([name, /Unsplash `photo-[0-9a-f-]+`/.test(line)]).toEqual([name, true]);
    expect([name, line.includes("placeholder: replace with an owned or licensed image before launch")]).toEqual([name, true]);
  }
  // No street photograph of a real building is kept.
  expect(assetFiles().some((f) => f.includes("ext-"))).toBe(false);
});

test("the stylesheet and the script fetch nothing from another site and run nothing they were not given", () => {
  const css = readFileSync("public/site-assets/site.css", "utf8");
  const js = readFileSync("public/site-assets/site.js", "utf8");
  expect(css).not.toMatch(/url\(\s*["']?(https?:)?\/\//i);
  expect(css).not.toMatch(/@import/i);
  expect(js).not.toMatch(/https?:\/\/|eval\(|innerHTML|document\.write|fetch\(|XMLHttpRequest|cookie|localStorage/);
});
