import { notFound } from "@/lib/pages";

export const dynamic = "force-dynamic";

/** Any other path: our own 404 page (Next.js's default one ships JavaScript). */
export function GET(): Response {
  return notFound();
}
