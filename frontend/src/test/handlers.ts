import { http, HttpResponse } from "msw";

export const handlers = [
  http.get("*/api/v1/auth/me", () =>
    HttpResponse.json({ type: "session-expired", title: "Your session has expired", status: 401 }, { status: 401 }),
  ),
  http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: [], next_cursor: null })),
  http.get("*/api/v1/listings", () => HttpResponse.json({ items: [], next_cursor: null })),
  http.get("*/api/v1/applications", () => HttpResponse.json({ items: [], next_cursor: null })),
  // Viewings (5b): the agency sidebar badge and the property card ask on every agency screen.
  http.get("*/api/v1/viewings", () => HttpResponse.json({ items: [], next_cursor: null })),
  http.get("*/api/v1/viewings/summary", () => HttpResponse.json({ awaiting_time: 0, outcome_needed: 0 })),
  // S-F3: landlords' property pages ask who can access the property; 404 means the card stays hidden.
  http.get("*/api/v1/properties/:propertyId/access", () =>
    HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }),
  ),
];
