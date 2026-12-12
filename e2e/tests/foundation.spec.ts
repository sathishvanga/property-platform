import { expect, test, type Browser, type Page } from "@playwright/test";
import { deleteCognitoUser, logIn, logOut, setPermanentPassword, TEST_PASSWORD } from "../support/cognito";
import { env, testEmail } from "../support/env";

test.describe.configure({ mode: "serial" });

const landlord = testEmail("landlord");
const tenant = testEmail("tenant");
let admin: Page;

async function newPage(browser: Browser): Promise<Page> {
  return (await browser.newContext()).newPage();
}

/** The toast is role=status; the loading spinner is too, so always match by text. */
function toast(page: Page, text: string) {
  return page.getByRole("status").filter({ hasText: text });
}

async function invite(page: Page, fullName: string, email: string, role: string): Promise<void> {
  await page.goto("/team");
  // exact: rows also carry "Resend invite to ..." buttons whose names contain "invite".
  await page.getByRole("button", { name: "Invite", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Invite someone" });
  await dialog.getByLabel("Full name").fill(fullName);
  await dialog.getByLabel("Email").fill(email);
  await dialog.getByLabel("Role").selectOption(role);
  await dialog.getByRole("button", { name: "Send invitation" }).click();
  await expect(toast(page, `Invitation sent to ${email}`)).toBeVisible();
}

async function removeMember(page: Page, row: ReturnType<Page["getByRole"]>): Promise<void> {
  await row.getByRole("button", { name: /^Remove/ }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Remove", exact: true }).click();
  await expect(toast(page, "Removed")).toBeVisible();
}

test.beforeAll(async ({ browser }) => {
  admin = await newPage(browser);
});

// Always delete the Cognito users this run created, even when a test failed.
test.afterAll(async () => {
  await Promise.allSettled([deleteCognitoUser(landlord), deleteCognitoUser(tenant)]);
});

test("agency admin logs in with MFA and sees the agency layout", async () => {
  await logIn(admin, env.adminEmail, env.adminPassword, env.adminTotpSecret);
  const nav = admin.getByRole("navigation", { name: "Main" });
  for (const item of ["Dashboard", "Properties", "Issues and complaints", "Team"]) {
    await expect(nav.getByRole("link", { name: item })).toBeVisible();
  }
});

test("admin invites a landlord and a tenant", async () => {
  await invite(admin, "E2E Landlord", landlord, "landlord");
  await invite(admin, "E2E Tenant", tenant, "tenant");
  await expect(admin.getByRole("listitem").filter({ hasText: landlord })).toBeVisible();
  await expect(admin.getByRole("listitem").filter({ hasText: tenant })).toBeVisible();
});

test("landlord logs in and sees the landlord layout", async ({ browser }) => {
  await setPermanentPassword(landlord);
  const page = await newPage(browser);
  await logIn(page, landlord, TEST_PASSWORD);
  const nav = page.getByRole("navigation", { name: "Main" });
  await expect(nav.getByRole("link", { name: "My properties" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Team" })).toHaveCount(0);
  await logOut(page);
});

test("tenant with a second membership switches roles, and removal takes effect", async ({ browser }) => {
  await setPermanentPassword(tenant);
  await invite(admin, "E2E Tenant", tenant, "landlord"); // same person, second membership

  const page = await newPage(browser);
  await logIn(page, tenant, TEST_PASSWORD);
  await page.goto("/profile");
  await page.getByRole("button", { name: /Landlord/ }).click();
  await expect(toast(page, "Now viewing as Landlord")).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "My properties" })).toBeVisible();

  await page.goto("/profile");
  await page.getByRole("button", { name: /Tenant/ }).click();
  await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "My tenancy" })).toBeVisible();

  // Admin removes the landlord membership; the user's next request no longer offers it.
  await admin.goto("/team");
  const row = admin.getByRole("listitem").filter({ hasText: tenant }).filter({ hasText: "Landlord" });
  await removeMember(admin, row);

  await page.goto("/profile");
  await expect(page.getByText("Switch role")).toHaveCount(0);
  await logOut(page);
});

test("admin removes the test users", async () => {
  await admin.goto("/team");
  for (const email of [landlord, tenant]) {
    const row = admin.getByRole("listitem").filter({ hasText: email }).first();
    if ((await row.count()) === 0) continue;
    await removeMember(admin, row);
  }
  await logOut(admin);
});
