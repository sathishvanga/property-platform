import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useEffect } from "react";
import { api, SESSION_EXPIRED_EVENT } from "@/api/client";
import { AppRoutes } from "@/routes";
import { meFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { useAuth } from "./AuthProvider";
import { SessionExpiredNotice } from "./SessionExpiredNotice";
import { loginRedirect } from "./loginRedirect";

afterEach(() => loginRedirect.forget());

test("signed-out users go straight to sign-in", async () => {
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => {});
  renderWithProviders(<AppRoutes />);
  await waitFor(() => expect(go).toHaveBeenCalledTimes(1));
  expect(screen.queryByRole("button", { name: "Log in" })).toBeNull();
});

test("back from sign-in at once without a session: asks instead of going round for ever", async () => {
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => {});
  loginRedirect.auto();
  go.mockClear();
  renderWithProviders(<AppRoutes />);
  const button = await screen.findByRole("button", { name: "Log in" });
  expect(go).not.toHaveBeenCalled();
  await userEvent.click(button);
  expect(go).toHaveBeenCalledTimes(1);
});

test.each([
  ["no_access", "Your account doesn't have access yet. Ask your agency to invite you."],
  ["something_new", "We couldn't sign you in. Please try again."],
  ["expired", "Your sign-in link expired. Please try again."],
])("shows the %s login error", async (code, text) => {
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => {});
  renderWithProviders(<AppRoutes />, { route: `/?login_error=${code}` });
  expect(await screen.findByText(text)).toBeInTheDocument();
  expect(go).not.toHaveBeenCalled();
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
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => {});
  let calls = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => {
      calls += 1;
      return HttpResponse.json({ type: "session-expired" }, { status: 401 });
    }),
  );
  renderWithProviders(<AppRoutes />);
  await waitFor(() => expect(go).toHaveBeenCalled());
  expect(calls).toBe(1);
});

/** Writes once on mount, like a screen that saves something as soon as it opens. */
function WritesOnMount() {
  useEffect(() => {
    void api.POST("/api/v1/auth/me/notices/dismiss");
  }, []);
  return <p>written</p>;
}

function WhenSignedIn() {
  const { me } = useAuth();
  return me ? <WritesOnMount /> : null;
}

test("after /me loads, the first write carries the CSRF token, even under StrictMode", async () => {
  const sent: (string | null)[] = [];
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff", { csrf_token: "tok-1" }))),
    http.post("*/api/v1/auth/me/notices/dismiss", ({ request }) => {
      sent.push(request.headers.get("X-CSRF-Token"));
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<WhenSignedIn />, { strict: true });
  expect(await screen.findByText("written")).toBeInTheDocument();
  await vi.waitFor(() => expect(sent.length).toBeGreaterThan(0));
  // Child effects run before the provider's own effect, so the token must be set before render.
  expect(sent.every((token) => token === "tok-1")).toBe(true);
});
