import { agentsPage } from "@/lib/pages";

// Fixed text, but the addresses in it (canonical URL, the app) are read when the site runs.
export const dynamic = "force-dynamic";

export function GET(): Response {
  return agentsPage();
}
