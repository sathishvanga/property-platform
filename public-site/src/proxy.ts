import type { NextRequest } from "next/server";
import { notFound } from "@/lib/pages";

/**
 * An address with a broken percent sign in its path (`/to-rent/%zz`, `/property/%ff`) names no
 * page. The framework fails to decode it before any route is chosen, and answered a bare 500.
 * This runs before that and answers with the site's own 404 page. Every other address goes on
 * to its route untouched.
 */
export function proxy(request: NextRequest): Response | undefined {
  try {
    decodeURIComponent(request.nextUrl.pathname);
    return undefined;
  } catch {
    return notFound();
  }
}

// Only addresses with a percent sign in the path come here at all.
export const config = { matcher: "/(.*%.*)" };
