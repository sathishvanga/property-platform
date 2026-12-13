import { act, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { SESSION_EXPIRED_EVENT } from "@/api/client";
import { AppRoutes } from "@/routes";
import { meFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { SessionExpiredNotice } from "./SessionExpiredNotice";
import { loginRedirect } from "./loginRedirect";

test("signed-out users see the welcome screen and can log in", async () => {
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => {});
  renderWithProviders(<AppRoutes />);
  expect(await screen.findByText(/One Property\./)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Log in" }));
  expect(go).toHaveBeenCalled();
});

test.each([
  ["no_access", "Your account doesn't have access yet. Ask your agency to invite you."],
  ["expired", "Your sign-in link expired. Please try again."],
])("shows the %s login error", async (code, text) => {
  renderWithProviders(<AppRoutes />, { route: `/?login_error=${code}` });
  expect(await screen.findByText(text)).toBeInTheDocument();
});

test("signed-in users land on home with a greeting", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))));
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { name: /Emma/ })).toBeInTheDocument();
  expect(screen.getAllByText("Prime Property Management").length).toBeGreaterThan(0);
});

test("session-expired event shows the notice", async () => {
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => {});
  renderWithProviders(<SessionExpiredNotice />);
  act(() => {
    window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
  });
  expect(await screen.findByRole("dialog", { name: "Your session has expired" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Log in again" }));
  expect(go).toHaveBeenCalled();
});

test("a server error on /me shows a retry state, not the welcome screen", async () => {
  let fail = true;
  server.use(
    http.get("*/api/v1/auth/me", () => (fail ? new HttpResponse(null, { status: 500 }) : HttpResponse.json(meFixture("agency_admin")))),
  );
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByText("We couldn't reach the server")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /sign in/i })).toBeNull();
  fail = false;
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByRole("heading", { name: /Emma/ })).toBeInTheDocument();
});

test("a 503 on /me is retried and the app then loads", async () => {
  let calls = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => {
      calls += 1;
      return calls === 1
        ? HttpResponse.json({ type: "service-unavailable" }, { status: 503, headers: { "Retry-After": "0" } })
        : HttpResponse.json(meFixture("agency_admin"));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { name: /Emma/ })).toBeInTheDocument();
  expect(calls).toBe(2);
});

test("a 401 on /me is not retried", async () => {
  let calls = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => {
      calls += 1;
      return HttpResponse.json({ type: "session-expired" }, { status: 401 });
    }),
  );
  renderWithProviders(<AppRoutes />);
  expect(await screen.findByText(/One Property\./)).toBeInTheDocument();
  expect(calls).toBe(1);
});
