import { http, HttpResponse } from "msw";
import { server } from "@/test/server";
import { api, SESSION_EXPIRED_EVENT, setCsrfToken } from "./client";
import { ApiError, unwrap } from "./errors";

test("sends the CSRF token on unsafe requests only", async () => {
  const seen: Record<string, string | null> = {};
  server.use(
    http.get("*/api/v1/members", ({ request }) => {
      seen.get = request.headers.get("x-csrf-token");
      return HttpResponse.json({ items: [], next_cursor: null });
    }),
    http.post("*/api/v1/members/invite", ({ request }) => {
      seen.post = request.headers.get("x-csrf-token");
      return HttpResponse.json({}, { status: 201 });
    }),
  );
  setCsrfToken("tok-1");
  await api.GET("/api/v1/members");
  await api.POST("/api/v1/members/invite", { body: { email: "a@b.test", full_name: "A", role: "tenant" } });
  expect(seen).toEqual({ get: null, post: "tok-1" });
});

test("401 outside /me dispatches the session-expired event", async () => {
  server.use(http.get("*/api/v1/members", () => HttpResponse.json({ type: "session-expired" }, { status: 401 })));
  const listener = vi.fn();
  window.addEventListener(SESSION_EXPIRED_EVENT, listener);
  await api.GET("/api/v1/members");
  await api.GET("/api/v1/auth/me"); // default handler: 401, must NOT fire
  window.removeEventListener(SESSION_EXPIRED_EVENT, listener);
  expect(listener).toHaveBeenCalledTimes(1);
});

test("unwrap throws ApiError with the problem body", async () => {
  server.use(
    http.delete("*/api/v1/members/:id", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "last admin" }, { status: 409 }),
    ),
  );
  const result = await api.DELETE("/api/v1/members/{membership_id}", { params: { path: { membership_id: "x" } } });
  expect(() => unwrap(result)).toThrow(ApiError);
  try {
    unwrap(result);
  } catch (e) {
    expect((e as ApiError).problem.type).toBe("conflict");
    expect((e as ApiError).message).toBe("last admin");
  }
});
