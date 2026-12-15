import { defineConfig } from "vitest/config";

// Runs the built site (`npm run build` first) against a fake API and fetches pages over HTTP,
// the way a browser without JavaScript or a search engine sees them.
export default defineConfig({
  test: { environment: "node", include: ["tests/http/**/*.test.ts"], testTimeout: 60_000, hookTimeout: 60_000 },
});
