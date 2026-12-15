/**
 * A tiny HTML builder. App Router pages can only answer 200, 404, redirects or 500, but the
 * site must answer 410 and 503 too, so every page is a route handler that returns a string.
 * Every interpolated value is escaped unless it is already `Html`.
 */
export type Html = { readonly __html: string };

const ESCAPES: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

export function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (c) => ESCAPES[c] ?? c);
}

export function raw(value: string): Html {
  return { __html: value };
}

function isHtml(value: unknown): value is Html {
  return typeof value === "object" && value !== null && "__html" in value;
}

function piece(value: unknown): string {
  if (value === null || value === undefined || value === false) return "";
  if (Array.isArray(value)) return value.map(piece).join("");
  if (isHtml(value)) return value.__html;
  return escapeHtml(String(value));
}

export function html(strings: TemplateStringsArray, ...values: unknown[]): Html {
  let out = strings[0] ?? "";
  values.forEach((value, i) => {
    out += piece(value) + (strings[i + 1] ?? "");
  });
  return raw(out);
}

/** JSON for a `<script type="application/ld+json">` block: `<` can never close the tag. */
export function jsonForScript(value: unknown): Html {
  return raw(JSON.stringify(value).replace(/</g, "\\u003c"));
}
