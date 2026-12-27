import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

test("Home starts with what needs doing, each with its own way there, and shows no zeros", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/home/tasks", () =>
      HttpResponse.json({
        items: [
          { key: "a", kind: "application", title: "Decide an application", detail: "15 Alder Court", due_on: null, overdue: false, link: "/applications/a-1", action: "Open" },
          { key: "b", kind: "inspection", title: "Write the report", detail: null, due_on: "2026-01-02", overdue: true, link: "/inspections/i-1", action: "Write report" },
        ],
        more: 3,
      }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const card = await screen.findByRole("region", { name: "Needs doing" });
  const link = await within(card).findByRole("link", { name: "Write report" });
  expect(link).toHaveAttribute("href", "/inspections/i-1");
  expect(link).toHaveAccessibleDescription("Write the report");
  expect(within(card).getByText("Overdue")).toBeInTheDocument();
  expect(within(card).getByText("And 3 more, in the lists in the menu.")).toBeInTheDocument();
  expect(within(screen.getByRole("main")).queryByText(/: 0$/)).toBeNull();
});

test("a failed task list says so and can be tried again", async () => {
  let fail = true;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant"))),
    http.get("*/api/v1/home/tasks", () => (fail ? HttpResponse.json({ title: "Error", status: 500 }, { status: 500 }) : HttpResponse.json({ items: [], more: 0 }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const card = await screen.findByRole("region", { name: "Needs doing" });
  expect(await within(card).findByRole("alert")).toHaveTextContent("Something went wrong on our side");
  fail = false;
  await userEvent.click(within(card).getByRole("button", { name: "Retry" }));
  expect(await within(card).findByText("Nothing needs doing right now.")).toBeInTheDocument();
});

test("someone with no name is asked for it, and can change it on Profile", async () => {
  let name = "";
  server.use(
    http.get("*/api/v1/auth/me", () => {
      const me = meFixture("owner_landlord");
      return HttpResponse.json({ ...me, user: { ...me.user, full_name: name } });
    }),
    http.patch("*/api/v1/auth/me", async ({ request }) => {
      name = ((await request.json()) as { full_name: string }).full_name;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const ask = await screen.findByRole("region", { name: "What is your name?" });
  await userEvent.click(within(ask).getByRole("button", { name: "Save name" }));
  expect(within(ask).getByText("Enter your full name")).toBeInTheDocument();
  await userEvent.type(within(ask).getByLabelText(/Full name/), "  Ada Owner ");
  await userEvent.click(within(ask).getByRole("button", { name: "Save name" }));
  await vi.waitFor(() => expect(screen.queryByRole("region", { name: "What is your name?" })).toBeNull());
  expect(name).toBe("Ada Owner");
  await userEvent.click(screen.getByRole("button", { name: "Change name" }));
  expect(within(screen.getByRole("dialog", { name: "Change your name" })).getByLabelText(/Full name/)).toHaveValue("Ada Owner");
});

test("leaving a form with something typed asks first", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))));
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  await userEvent.type(await screen.findByLabelText(/Address line 1/), "1 High Street");
  await userEvent.click(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: "People" }));
  const ask = await screen.findByRole("dialog");
  expect(screen.getByRole("heading", { level: 1, name: "Add property", hidden: true })).toBeInTheDocument();
  await userEvent.click(within(ask).getAllByRole("button").find((b) => /leave/i.test(b.textContent ?? ""))!);
  expect(await screen.findByRole("heading", { level: 1, name: "People" })).toBeInTheDocument();
});
