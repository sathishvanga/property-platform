import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { homePath, initials, roleGroup } from "./nav";

function signIn(role: Parameters<typeof meFixture>[0]) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

test("agency admin sees the full agency sidebar including Team", async () => {
  signIn("agency_admin");
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const main = await screen.findByRole("navigation", { name: "Main" });
  for (const label of ["Dashboard", "Properties", "Agreements", "Applications", "Issues", "Complaints", "Team", "Profile"]) {
    expect(within(main).getByRole("link", { name: label })).toBeInTheDocument();
  }
  const tabs = screen.getByRole("navigation", { name: "Tabs" });
  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Home", "Properties", "Agreements", "Rent", "Profile"]);
});

test("tenant navigation has tenancy items and no Team", async () => {
  signIn("tenant");
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const main = await screen.findByRole("navigation", { name: "Main" });
  expect(within(main).getByRole("link", { name: "My tenancy" })).toBeInTheDocument();
  expect(within(main).queryByRole("link", { name: "Team" })).toBeNull();
  const tabs = screen.getByRole("navigation", { name: "Tabs" });
  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Home", "My Tenancy", "Payments", "Issues", "Profile"]);
  expect(within(main).getByRole("link", { name: "Issues" })).toHaveAttribute("href", "/issues");
  expect(within(main).getByRole("link", { name: "Complaints" })).toHaveAttribute("href", "/complaints");
  expect(within(main).queryByRole("link", { name: "Support" })).toBeNull();
});

test("the old support address opens Issues", async () => {
  signIn("tenant");
  renderWithProviders(<AppRoutes />, { route: "/support" });
  expect(await screen.findByRole("heading", { name: "Issues" })).toBeInTheDocument();
});

test("unbuilt sections show Coming soon", async () => {
  signIn("landlord");
  renderWithProviders(<AppRoutes />, { route: "/documents" });
  expect(await screen.findByRole("heading", { name: "Documents" })).toBeInTheDocument();
  expect(screen.getByText("Coming soon")).toBeInTheDocument();
});

test("unknown routes show Not found", async () => {
  signIn("landlord");
  renderWithProviders(<AppRoutes />, { route: "/nope" });
  expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
});

test("helpers", () => {
  expect(initials("Emma Carter")).toBe("EC");
  expect(initials("Cher")).toBe("C");
  expect(roleGroup("agency_staff")).toBe("agency");
  expect(roleGroup("tenant")).toBe("tenant");
});

test("applicants get their own navigation and land on My applications", async () => {
  signIn("applicant");
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { name: "My applications" })).toBeInTheDocument();
  const main = screen.getByRole("navigation", { name: "Main" });
  expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual(["My applications", "My viewings", "Agreement", "Profile"]);
  const tabs = screen.getByRole("navigation", { name: "Tabs" });
  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["My applications", "My viewings", "Agreement", "Profile"]);
});

test("other roles still land on home", async () => {
  signIn("landlord");
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { name: /Emma/ })).toBeInTheDocument();
  expect(roleGroup("applicant")).toBe("applicant");
  expect(homePath("applicant")).toBe("/my-applications");
  expect(homePath("agency")).toBe("/home");
});
