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
  await api.POST("/api/v1/members/invite", { body: { email: "a@b.test", full_name: "A", role: "tenant", send_invite: true } });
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

test("a GET answered 503 with Retry-After is retried, up to twice", async () => {
  let calls = 0;
  server.use(
    http.get("*/api/v1/members", () => {
      calls += 1;
      return calls < 3
        ? HttpResponse.json({ type: "service-unavailable" }, { status: 503, headers: { "Retry-After": "0" } })
        : HttpResponse.json({ items: [], next_cursor: null });
    }),
  );
  const result = await api.GET("/api/v1/members");
  expect(result.response.status).toBe(200);
  expect(calls).toBe(3);
});

test("a GET that keeps answering 503 gives up after the retries", async () => {
  let calls = 0;
  server.use(
    http.get("*/api/v1/members", () => {
      calls += 1;
      return HttpResponse.json({ type: "service-unavailable" }, { status: 503, headers: { "Retry-After": "0" } });
    }),
  );
  const result = await api.GET("/api/v1/members");
  expect(result.response.status).toBe(503);
  expect(calls).toBe(3);
});

test("a 503 without Retry-After is retried after the default wait", async () => {
  let calls = 0;
  server.use(
    http.get("*/api/v1/members", () => {
      calls += 1;
      return calls === 1
        ? HttpResponse.json({ type: "service-unavailable" }, { status: 503 })
        : HttpResponse.json({ items: [], next_cursor: null });
    }),
  );
  const result = await api.GET("/api/v1/members");
  expect(result.response.status).toBe(200);
  expect(calls).toBe(2);
});

test("non-503 errors on a GET are not retried", async () => {
  const calls: Record<number, number> = { 401: 0, 403: 0, 404: 0 };
  for (const status of [401, 403, 404]) {
    server.use(
      http.get("*/api/v1/members", () => {
        calls[status] += 1;
        return HttpResponse.json({ type: "x" }, { status });
      }),
    );
    await api.GET("/api/v1/members");
  }
  expect(calls).toEqual({ 401: 1, 403: 1, 404: 1 });
});

test("a mutation answered 503 is not retried", async () => {
  let calls = 0;
  server.use(
    http.post("*/api/v1/members/invite", () => {
      calls += 1;
      return HttpResponse.json({ type: "service-unavailable" }, { status: 503, headers: { "Retry-After": "0" } });
    }),
  );
  await api.POST("/api/v1/members/invite", { body: { email: "a@b.test", full_name: "A", role: "tenant", send_invite: true } });
  expect(calls).toBe(1);
});
