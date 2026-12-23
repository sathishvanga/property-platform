import createClient, { type Middleware } from "openapi-fetch";
import type { components, paths } from "./schema";

export type Me = components["schemas"]["MeOut"];
export type Membership = components["schemas"]["MembershipOut"];
export type WorkspaceCreated = components["schemas"]["WorkspaceCreatedOut"];
export type PropertyAccess = components["schemas"]["PropertyAccessOut"];
export type Member = components["schemas"]["MemberOut"];
export type Workspace = components["schemas"]["WorkspaceOut"];
export type PendingInvite = components["schemas"]["PendingInviteOut"];
export type PeopleRow = components["schemas"]["PeopleRowOut"];

export const SESSION_EXPIRED_EVENT = "pp:session-expired";
const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);
let csrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

const authMiddleware: Middleware = {
  onRequest({ request }) {
    if (UNSAFE.has(request.method) && csrfToken) request.headers.set("X-CSRF-Token", csrfToken);
    return request;
  },
  onResponse({ request, response }) {
    if (response.status === 401 && !new URL(request.url).pathname.endsWith("/api/v1/auth/me")) {
      window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
    }
    return response;
  },
};

const SAFE_RETRY_METHODS = new Set(["GET", "HEAD"]);
const MAX_503_RETRIES = 2;
const MAX_RETRY_AFTER_SECONDS = 5;
const DEFAULT_RETRY_AFTER_SECONDS = 1;

/** Retry a safe request that the API answered 503 (waiting its Retry-After, default 1 s; for example while a
 * session refresh is briefly unavailable), at most twice. Mutations are never retried. */
async function fetchWithRetry(request: Request): Promise<Response> {
  const retryable = SAFE_RETRY_METHODS.has(request.method);
  for (let attempt = 0; ; attempt += 1) {
    const response = await globalThis.fetch(retryable ? request.clone() : request);
    if (!retryable || response.status !== 503 || attempt >= MAX_503_RETRIES) return response;
    const seconds = Number(response.headers.get("Retry-After") ?? DEFAULT_RETRY_AFTER_SECONDS);
    const wait = Number.isFinite(seconds) ? seconds : DEFAULT_RETRY_AFTER_SECONDS; // an HTTP-date is not supported
    await new Promise((resolve) => setTimeout(resolve, Math.min(Math.max(wait, 0), MAX_RETRY_AFTER_SECONDS) * 1000));
  }
}

// Resolve fetch per call (not at creation) so test interceptors installed after import still apply.
export const api = createClient<paths>({
  baseUrl: window.location.origin,
  credentials: "same-origin",
  fetch: fetchWithRetry,
});
api.use(authMiddleware);
