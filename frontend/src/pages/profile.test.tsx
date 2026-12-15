import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { externalRedirect } from "@/auth/externalRedirect";
import { loginRedirect } from "@/auth/loginRedirect";
import { AppRoutes } from "@/routes";
import { meFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const TWO = meFixture("landlord", {
  memberships: [
    { id: "m-landlord", agency_id: "a1", agency_name: "Prime Property Management", agency_kind: "agency", role: "landlord" },
    { id: "m-tenant", agency_id: "a2", agency_name: "Riverside Lettings", agency_kind: "agency", role: "tenant" },
  ],
  active_membership_id: "m-landlord",
});

test("profile shows details and switches membership", async () => {
  let switched: unknown = null;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(TWO)),
    http.post("*/api/v1/auth/switch-membership", async ({ request }) => {
      switched = await request.json();
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  expect(await screen.findByText("emma.carter@example.test")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /Tenant.*Riverside Lettings/ }));
  expect(switched).toEqual({ membership_id: "m-tenant" });
  expect(await screen.findByRole("status")).toHaveTextContent("Now viewing as Tenant");
});

test("logout redirects to the Cognito logout url", async () => {
  const go = vi.spyOn(externalRedirect, "go").mockImplementation(() => {});
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant"))),
    http.post("*/api/v1/auth/logout", () => HttpResponse.json({ logout_url: "https://auth.test/logout?x=1" })),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  await userEvent.click(await screen.findByRole("button", { name: "Log out" }));
  await vi.waitFor(() => expect(go).toHaveBeenCalledWith("https://auth.test/logout?x=1"));
});

test("MFA-required session only shows setup and asks to log in again after verifying", async () => {
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => {});
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff", { mfa_setup_required: true, permissions: [] }))),
    http.post("*/api/v1/auth/mfa/setup", () =>
      HttpResponse.json({ secret: "JBSWY3DPEHPK3PXP", otpauth_uri: "otpauth://totp/Property%20Platform:e@x.test?secret=JBSWY3DPEHPK3PXP" }),
    ),
    http.post("*/api/v1/auth/mfa/verify", () => HttpResponse.json({ relogin_required: true })),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByRole("heading", { name: "Set up two-factor sign-in" })).toBeInTheDocument();
  expect(screen.queryByRole("navigation", { name: "Tabs" })).toBeNull();
  expect(await screen.findByText("JBSWY3DPEHPK3PXP")).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("6-digit code"), "123456");
  await userEvent.click(screen.getByRole("button", { name: "Turn on" }));
  await userEvent.click(await screen.findByRole("button", { name: "Log in again" }));
  expect(go).toHaveBeenCalled();
});

test("wrong MFA code shows the error", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff", { mfa_setup_required: true, permissions: [] }))),
    http.post("*/api/v1/auth/mfa/setup", () => HttpResponse.json({ secret: "S", otpauth_uri: "otpauth://totp/x?secret=S" })),
    http.post("*/api/v1/auth/mfa/verify", () =>
      HttpResponse.json({ type: "bad-request", title: "Bad request", status: 400, detail: "that code did not match; try the next one" }, { status: 400 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  await userEvent.type(await screen.findByLabelText("6-digit code"), "000000");
  await userEvent.click(screen.getByRole("button", { name: "Turn on" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("that code did not match");
});

test("setup-only session can log out from the setup screen", async () => {
  const go = vi.spyOn(externalRedirect, "go").mockImplementation(() => {});
  let loggedOut = false;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff", { mfa_setup_required: true, permissions: [] }))),
    http.post("*/api/v1/auth/mfa/setup", () => HttpResponse.json({ secret: "S", otpauth_uri: "otpauth://totp/x?secret=S" })),
    http.post("*/api/v1/auth/logout", () => {
      loggedOut = true;
      return HttpResponse.json({ logout_url: "https://auth.test/logout?y=2" });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  await userEvent.click(await screen.findByRole("button", { name: "Log out" }));
  await vi.waitFor(() => expect(go).toHaveBeenCalledWith("https://auth.test/logout?y=2"));
  expect(loggedOut).toBe(true);
});

test("verify error is linked to the code input and cleared on edit", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff", { mfa_setup_required: true, permissions: [] }))),
    http.post("*/api/v1/auth/mfa/setup", () => HttpResponse.json({ secret: "S", otpauth_uri: "otpauth://totp/x?secret=S" })),
    http.post("*/api/v1/auth/mfa/verify", () =>
      HttpResponse.json({ type: "bad-request", title: "Bad request", status: 400, detail: "that code did not match" }, { status: 400 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const input = await screen.findByLabelText("6-digit code");
  await userEvent.type(input, "000000");
  await userEvent.click(screen.getByRole("button", { name: "Turn on" }));
  const alert = await screen.findByRole("alert");
  expect(input).toHaveAttribute("aria-invalid", "true");
  expect(input).toHaveAttribute("aria-describedby", alert.id);
  await userEvent.type(input, "{Backspace}");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(input).not.toHaveAttribute("aria-invalid", "true");
});

test("switching role drops cached data from the previous role", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(TWO)),
    http.post("*/api/v1/auth/switch-membership", () => new HttpResponse(null, { status: 204 })),
  );
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/profile" });
  await screen.findByText("emma.carter@example.test");
  queryClient.setQueryData(["properties", { q: "" }], { items: [{ id: "agency-a-property" }] });
  queryClient.setQueryData(["property", "p1"], { id: "p1" });
  await userEvent.click(screen.getByRole("button", { name: /Tenant.*Riverside Lettings/ }));
  expect(await screen.findByRole("status")).toHaveTextContent("Now viewing as Tenant");
  expect(queryClient.getQueryData(["properties", { q: "" }])).toBeUndefined();
  expect(queryClient.getQueryData(["property", "p1"])).toBeUndefined();
  expect(queryClient.getQueryData(["me"])).toBeDefined();
});

test("logging out drops all cached data", async () => {
  const go = vi.spyOn(externalRedirect, "go").mockImplementation(() => {});
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(TWO)),
    http.post("*/api/v1/auth/logout", () => HttpResponse.json({ logout_url: "https://auth.test/logout" })),
  );
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/profile" });
  await screen.findByText("emma.carter@example.test");
  queryClient.setQueryData(["tenancies", {}], { items: [] });
  await userEvent.click(await screen.findByRole("button", { name: "Log out" }));
  await vi.waitFor(() => expect(go).toHaveBeenCalledWith("https://auth.test/logout"));
  expect(queryClient.getQueryData(["tenancies", {}])).toBeUndefined();
});

test("a tenant membership in someone else's workspace is not called Your properties", async () => {
  let switched: unknown = null;
  const me = meFixture("owner_landlord", {
    memberships: [
      { id: "m-own", agency_id: "w1", agency_name: "My flats", agency_kind: "self_managed", role: "owner_landlord" },
      { id: "m-tenant", agency_id: "w2", agency_name: "Private landlord", agency_kind: "self_managed", role: "tenant" },
    ],
    active_membership_id: "m-own",
  });
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(me)),
    http.post("*/api/v1/auth/switch-membership", async ({ request }) => {
      switched = await request.json();
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const row = await screen.findByRole("button", { name: /Tenant.*Private landlord/ });
  expect(screen.queryByRole("button", { name: /Your properties/ })).toBeNull();
  await userEvent.click(row);
  expect(switched).toEqual({ membership_id: "m-tenant" });
  expect(await screen.findByRole("status")).toHaveTextContent("Now viewing as Tenant");
});

test("MFA setup shows the secret under StrictMode, asks Cognito once and sends the CSRF token", async () => {
  let calls = 0;
  let csrf: string | null = null;
  server.use(
    http.get("*/api/v1/auth/me", () =>
      HttpResponse.json(meFixture("agency_staff", { mfa_setup_required: true, permissions: [], csrf_token: "tok-1" })),
    ),
    http.post("*/api/v1/auth/mfa/setup", ({ request }) => {
      calls += 1;
      csrf = request.headers.get("X-CSRF-Token");
      return HttpResponse.json({ secret: "JBSWY3DPEHPK3PXP", otpauth_uri: "otpauth://totp/x?secret=JBSWY3DPEHPK3PXP" });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/home", strict: true });
  expect(await screen.findByText("JBSWY3DPEHPK3PXP")).toBeInTheDocument();
  expect(calls).toBe(1);
  // The request starts as soon as the screen mounts, so the CSRF token must already be set.
  expect(csrf).toBe("tok-1");
});
