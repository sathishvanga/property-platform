import { createHash } from "node:crypto";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

/**
 * The site's own static files (stylesheet, script, fonts, a few fixed photos) live in
 * `public/site-assets/` and are served under `/site-assets/`.
 *
 * Every page links to them as `/site-assets/{version}/{file}`, where the version is a hash of
 * all the files. `next.config.ts` maps that address back to the file and answers with a one
 * year, immutable cache lifetime, but only for a file this build holds under the version this
 * build holds: any other version gets the same file with no long lifetime, and a file that does
 * not exist is an ordinary 404. So a page cached for a minute across a release, or
 * a request that reaches a server from the release before, is never left with a stale file
 * cached for a year. Relative addresses inside the stylesheet (the fonts) carry the version too.
 */
export const ASSET_ROOT = "/site-assets";
export const ASSET_CACHE = "public, max-age=31536000, immutable";
/** The shape of a version in an address: `v` and ten hex digits. */
export const ASSET_VERSION_PATTERN = "v[0-9a-f]{10}";

function filesUnder(dir: string, prefix = ""): string[] {
  return readdirSync(dir)
    .sort()
    .flatMap((name) => {
      const path = join(dir, name);
      const relative = prefix ? `${prefix}/${name}` : name;
      return statSync(path).isDirectory() ? filesUnder(path, relative) : [relative];
    });
}

/** `v` and the first ten hex digits of a SHA-256 over every file's path and bytes. */
export function hashAssets(dir: string): string {
  const hash = createHash("sha256");
  for (const file of filesUnder(dir)) {
    hash.update(file);
    hash.update("\0");
    hash.update(readFileSync(join(dir, file)));
  }
  return `v${hash.digest("hex").slice(0, 10)}`;
}

function assetDir(): string {
  return join(process.cwd(), "public", "site-assets");
}

let cached: string | null = null;

/** The version of the files this server holds, read once. */
export function assetVersion(): string {
  cached ??= hashAssets(assetDir());
  return cached;
}

/** Every file under `public/site-assets`, as paths with forward slashes: `fonts/x.woff2`. */
export function assetFiles(): string[] {
  return filesUnder(assetDir());
}

/** The address of one of the site's own files: `asset("site.css")`. */
export function asset(file: string): string {
  return `${ASSET_ROOT}/${assetVersion()}/${file}`;
}
