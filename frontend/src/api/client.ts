import createClient, { type Middleware } from "openapi-fetch";
import type { MeOut, MembershipOut, PendingPaths, PropertyAccessOut, WorkspaceCreatedOut } from "./pending";
import type { components, paths } from "./schema";

// Temporary aliases to the local pending types: remove in S-F4 when the schema is regenerated.
export type Me = MeOut;
export type Membership = MembershipOut;
export type WorkspaceCreated = WorkspaceCreatedOut;
export type PropertyAccess = PropertyAccessOut;
export type Member = components["schemas"]["MemberOut"];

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

// Resolve fetch per call (not at creation) so test interceptors installed after import still apply.
export const api = createClient<paths & PendingPaths>({
  baseUrl: window.location.origin,
  credentials: "same-origin",
  fetch: (request) => globalThis.fetch(request),
});
api.use(authMiddleware);
