import type { Html } from "@/views/html";

export const PUBLIC_CACHE = "public, max-age=60";
export const NO_STORE = "no-store";

/** Every page: HTML, no cookies, cached for 60 seconds unless it must not be. */
export function htmlResponse(doc: Html, status = 200, cache: string = PUBLIC_CACHE): Response {
  return new Response(doc.__html, {
    status,
    headers: { "content-type": "text/html; charset=utf-8", "cache-control": cache },
  });
}

export function textResponse(body: string, contentType: string, status = 200): Response {
  return new Response(body, {
    status,
    headers: { "content-type": contentType, "cache-control": PUBLIC_CACHE },
  });
}
