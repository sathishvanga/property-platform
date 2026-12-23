import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const EMMA = {
  membership_id: "00000000-0000-0000-0000-0000000000a1",
  user_id: "00000000-0000-0000-0000-0000000000u1",
  email: "emma.carter@example.test",
  full_name: "Emma Carter",
  role: "agency_admin",
  status: "active",
  created_at: "2026-12-01T09:00:00Z",
};
const SAM = {
  membership_id: "00000000-0000-0000-0000-0000000000b2",
  user_id: "00000000-0000-0000-0000-0000000000u2",
  email: "sam@example.test",
  full_name: "Sam Patel",
  role: "tenant",
  status: "pending",
  created_at: "2026-12-02T09:00:00Z",
};

function asRole(role: Parameters<typeof meFixture>[0]) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/members", () => HttpResponse.json({ items: [EMMA, SAM], next_cursor: null })),
  );
}

test("tenant gets the forbidden page", async () => {
  asRole("tenant");
  renderWithProviders(<AppRoutes />, { route: "/team" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});

test("staff can view but not invite or remove", async () => {
  asRole("agency_staff");
  renderWithProviders(<AppRoutes />, { route: "/team" });
  expect(await screen.findByText("Sam Patel")).toBeInTheDocument();
  expect(screen.getByText("Invited")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Invite" })).toBeNull();
  expect(screen.queryByRole("button", { name: /Remove/ })).toBeNull();
});

test("admin invites a tenant", async () => {
  asRole("agency_admin");
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/members/invite", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json({ ...SAM, membership_id: "new", email: "new@example.test", full_name: "New Person" }, { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/team" });
  await userEvent.click(await screen.findByRole("button", { name: "Invite" }));
  const dialog = screen.getByRole("dialog", { name: "Invite someone" });
  await userEvent.type(within(dialog).getByLabelText("Full name"), "New Person");
  await userEvent.type(within(dialog).getByLabelText("Email"), "new@example.test");
  await userEvent.selectOptions(within(dialog).getByLabelText("Role"), "tenant");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send invitation" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Invitation sent to new@example.test");
  expect(body).toEqual({ full_name: "New Person", email: "new@example.test", role: "tenant", send_invite: true });
});

test("admin resends a pending invite", async () => {
  asRole("agency_admin");
  let resent = "";
  server.use(
    http.post("*/api/v1/members/:id/resend-invite", ({ params }) => {
      resent = String(params.id);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/team" });
  await userEvent.click(await screen.findByRole("button", { name: "Resend invite to Sam Patel" }));
  expect(resent).toBe(SAM.membership_id);
  expect(await screen.findByRole("status")).toHaveTextContent("Invitation resent");
});

test("admin cannot remove themselves and sees server errors on remove", async () => {
  asRole("agency_admin");
  server.use(
    http.delete("*/api/v1/members/:id", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "an agency needs at least one admin" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/team" });
  await screen.findByText("Sam Patel");
  expect(screen.queryByRole("button", { name: "Remove Emma Carter" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Remove Sam Patel" }));
  const dialog = screen.getByRole("dialog", { name: "Remove Sam Patel?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
  // error toasts use role="alert" (F2 design system)
  expect(await screen.findByRole("alert")).toHaveTextContent("an agency needs at least one admin");
});

test("load more fetches the next page", async () => {
  asRole("agency_admin");
  const seen: (string | null)[] = [];
  server.use(
    http.get("*/api/v1/members", ({ request }) => {
      const cursor = new URL(request.url).searchParams.get("cursor");
      seen.push(cursor);
      return cursor
        ? HttpResponse.json({ items: [SAM], next_cursor: null })
        : HttpResponse.json({ items: [EMMA], next_cursor: "c2" });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/team" });
  await screen.findByText("Emma Carter");
  expect(screen.queryByText("Sam Patel")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Load more" }));
  expect(await screen.findByText("Sam Patel")).toBeInTheDocument();
  expect(seen).toEqual([null, "c2"]);
});

test("a refused invitation names the field and the reason", async () => {
  asRole("agency_admin");
  let calls = 0;
  server.use(
    http.post("*/api/v1/members/invite", () => {
      calls += 1;
      return HttpResponse.json(
        { type: "validation-error", title: "Invalid request", status: 422, errors: [{ loc: ["body", "email"], msg: "value is not a valid email address: The part after the @-sign is a reserved name." }] },
        { status: 422 },
      );
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/team" });
  await userEvent.click(await screen.findByRole("button", { name: "Invite" }));
  const dialog = screen.getByRole("dialog", { name: "Invite someone" });
  await userEvent.type(within(dialog).getByLabelText("Full name"), "   ");
  await userEvent.type(within(dialog).getByLabelText("Email"), "x@example.test");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send invitation" }));
  expect(within(dialog).getByLabelText("Full name")).toHaveAccessibleDescription("Enter their full name");
  expect(calls).toBe(0);

  await userEvent.type(within(dialog).getByLabelText("Full name"), "New Person");
  // O1: the hint goes as soon as a name is typed, before sending again.
  expect(within(dialog).queryByText("Enter their full name")).toBeNull();
  expect(within(dialog).getByLabelText("Full name")).not.toHaveAccessibleDescription("Enter their full name");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send invitation" }));
  await vi.waitFor(() =>
    expect(within(dialog).getByLabelText("Email")).toHaveAccessibleDescription("Enter a valid email address. The part after the @-sign is a reserved name."),
  );
  expect(within(dialog).queryByText("Invalid request")).toBeNull();
});
