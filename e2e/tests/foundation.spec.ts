import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import { deleteCognitoUser, logIn, logOut, setPermanentPassword, TEST_PASSWORD } from "../support/cognito";
import { env, testEmail } from "../support/env";

test.describe.configure({ mode: "serial" });

const landlord = testEmail("landlord");
const tenant = testEmail("tenant");
let admin: Page;

const contexts: BrowserContext[] = [];

async function newPage(browser: Browser): Promise<Page> {
  const context = await browser.newContext();
  contexts.push(context);
  return context.newPage();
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

// Always delete the Cognito users this run created, even when a test failed, and close contexts.
test.afterAll(async () => {
  const emails = [landlord, tenant];
  const results = await Promise.allSettled(emails.map((e) => deleteCognitoUser(e))); // ignores UserNotFoundException
  await Promise.allSettled(contexts.map((c) => c.close()));
  const leaked = emails.filter((_, i) => results[i].status === "rejected");
  if (leaked.length > 0) {
    console.error(`E2E cleanup failed, delete these Cognito users manually: ${leaked.join(", ")}`);
    throw new Error(`Could not delete Cognito users: ${leaked.join(", ")}`);
  }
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
  const mainNav = page.getByRole("navigation", { name: "Main" });
  await logIn(page, tenant, TEST_PASSWORD);
  // Login activates the first membership, ordered by agency name then role id; landlord (3) sorts
  // before tenant (4), so this user starts as Landlord. Profile only lists the OTHER memberships.
  await expect(mainNav.getByRole("link", { name: "My properties" })).toBeVisible();

  const switchTo = async (label: string) => {
    await page.goto("/profile");
    await page.getByRole("button", { name: new RegExp(label) }).click();
    await expect(toast(page, `Now viewing as ${label}`)).toBeVisible();
  };
  await switchTo("Tenant");
  await expect(mainNav.getByRole("link", { name: "My tenancy" })).toBeVisible();
  await switchTo("Landlord");
  await expect(mainNav.getByRole("link", { name: "My properties" })).toBeVisible();
  // End on Tenant so the membership removed next is not the active one.
  await switchTo("Tenant");
  await expect(mainNav.getByRole("link", { name: "My tenancy" })).toBeVisible();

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
