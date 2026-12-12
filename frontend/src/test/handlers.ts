import { http, HttpResponse } from "msw";

export const handlers = [
  http.get("*/api/v1/auth/me", () =>
    HttpResponse.json({ type: "session-expired", title: "Your session has expired", status: 401 }, { status: 401 }),
  ),
];
