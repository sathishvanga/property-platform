import type { NextConfig } from "next";
import { ASSET_CACHE, ASSET_ROOT, ASSET_VERSION_PATTERN, assetFiles, assetVersion } from "./src/lib/assets";

// Every public page is a route handler that answers plain HTML (see src/views/html.ts): no
// cookies, and one small script that only adds comforts. `standalone` keeps the container image
// small; the Dockerfile copies `public/` beside it, because standalone output leaves it out.
const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  // The site's own files (see src/lib/assets.ts): `/site-assets/{version}/{file}` is the file
  // `public/site-assets/{file}`, cached for a year when the version is this build's.
  async rewrites() {
    return {
      beforeFiles: [{ source: `${ASSET_ROOT}/:version(${ASSET_VERSION_PATTERN})/:file*`, destination: `${ASSET_ROOT}/:file*` }],
      afterFiles: [],
      fallback: [],
    };
  },
  // One rule for each file that exists, so an address with no file behind it is never told to
  // be kept for a year.
  async headers() {
    return assetFiles().map((file) => ({
      source: `${ASSET_ROOT}/${assetVersion()}/${file}`,
      headers: [{ key: "Cache-Control", value: ASSET_CACHE }],
    }));
  },
};

export default config;
