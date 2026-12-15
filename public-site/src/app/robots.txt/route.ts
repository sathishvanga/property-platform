import { robots } from "@/lib/pages";

export const dynamic = "force-dynamic";

export function GET(): Response {
  return robots();
}
