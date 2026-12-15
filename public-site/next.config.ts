import type { NextConfig } from "next";

// Every public page is a route handler that answers plain HTML (see src/views/html.ts): no
// client JavaScript, no cookies. `standalone` keeps the container image small.
const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
};

export default config;
