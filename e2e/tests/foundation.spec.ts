import { expect, test, type Browser, type BrowserContext, type Locator, type Page } from "@playwright/test";
import { deleteCognitoUser, logIn, logOut, setPermanentPassword, TEST_PASSWORD } from "../support/cognito";
import { env, testEmail } from "../support/env";

/**
 * Sign-in, People and "Your workspaces" (agency onboarding spec 2026-12-22, sections 9.1, 9.4 and
 * 9.7, and ruling D51 of section 3.7). Operator-run against dev only; see
 * docs/runbooks/dev-setup.md section 8. The names below are the ones the spec fixes, with the menu
 * and role labels of frontend/src/layout/nav.ts; they are collected in UI so a wording change is a
 * one-line fix here.
 *
 * No toast is read. The spec does not fix every toast, and an invite's toast depends on whether
 * an email really went out, so each step waits for what the page shows afterwards: a dialog that
 * has closed, a row and its state, a menu.
 */
const UI = {
  // The menus
  agencyMenu: ["Dashboard", "Properties", "People", "Profile"],
  agencyProperties: "Properties",
  landlordProperties: "My properties",
  people: "People",
  oldTeam: "Team",
  // 9.4 People
  peopleSubtitle: /^Everyone with access to /,
  tabs: ["Team", "Landlords", "Tenants"],
  search: "Search by name or email",
  invite: "Invite",
  tenantNote: "Tenants are invited when their tenancy is made active.",
  goToTenancies: "Go to tenancies",
  stateInvited: "Invited",
  stateActive: "Active",
  // 9.4 Invite dialog
  inviteDialog: "Invite someone",
  roleStaff: "Staff",
  roleLandlord: "Landlord",
  fullName: "Full name",
  email: "Email",
  sendNow: "Send the invite now",
  sendInvite: "Send invite",
  // 9.4 The actions that take an invite, a record or access away. The question each one asks
  // has a button of the same name.
  takesAway: ["Remove access", "Cancel invite", "Remove"],
  // 9.1 and 9.7 Profile
  invitedCard: "You have been invited",
  // "{workspace} - {role}, invited {date}"
  inviteLine: / - Landlord, invited /,
  accept: /^Accept/,
  workspaces: "Your workspaces",
  staffLabel: "Agency staff",
  landlordLabel: "Landlord",
  current: "Current",
  switchTo: "Switch",
} as const;

type Tab = "team" | "landlords" | "tenants";

test.describe.configure({ mode: "serial" });

const landlord = testEmail("landlord");
const staff = testEmail("staff");
let admin: Page;

const contexts: BrowserContext[] = [];

async function newPage(browser: Browser): Promise<Page> {
  const context = await browser.newContext();
  contexts.push(context);
  return context.newPage();
}

function mainMenu(page: Page): Locator {
  return page.getByRole("navigation", { name: "Main" });
}

/**
 * Open a People tab and find one person by email. The list is in name order, 50 to a page, and
 * dev keeps people from earlier runs, so the row is looked for through the search box.
 */
async function findPerson(page: Page, tab: Tab, email: string): Promise<Locator> {
  await page.goto(`/people?tab=${tab}`);
  await expect(page.getByRole("heading", { level: 1, name: UI.people, exact: true })).toBeVisible();
  await page.getByLabel(UI.search).fill(email);
  return page.getByRole("listitem").filter({ hasText: email });
}

/** Invite someone from People. `role` is the name of the choice in the dialog. */
async function invite(page: Page, tab: Tab, role: string, fullName: string, email: string): Promise<void> {
  await page.goto(`/people?tab=${tab}`);
  // exact: a row's "Send invite" and "Resend invite" also contain the word. first: an empty
  // list repeats the button under its message.
  await page.getByRole("button", { name: UI.invite, exact: true }).first().click();
  const dialog = page.getByRole("dialog", { name: UI.inviteDialog });
  await dialog.getByRole("radio", { name: role, exact: true }).check();
  // Tenants are not a choice here: they are invited when their tenancy is made active.
  await expect(dialog.getByRole("radio", { name: /tenant/i })).toHaveCount(0);
  await expect(dialog.getByText(UI.tenantNote)).toBeVisible();
  await dialog.getByLabel(UI.fullName, { exact: true }).fill(fullName);
  await dialog.getByLabel(UI.email, { exact: true }).fill(email);
  if (role === UI.roleLandlord) await expect(dialog.getByLabel(UI.sendNow)).toBeChecked();
  await dialog.getByRole("button", { name: UI.sendInvite, exact: true }).click();
  // A refusal (the daily limit, an invite sent a moment ago) is shown inside the dialog, which
  // then stays open.
  await expect(dialog).toBeHidden();

  const row = await findPerson(page, tab, email);
  await expect(row.getByText(UI.stateInvited, { exact: true })).toBeVisible();
}

/** Take away whatever the row holds: access, an invite that is waiting, or a record never invited. */
async function takeAway(page: Page, row: Locator): Promise<void> {
  await expect(row).toBeVisible();
  for (const name of UI.takesAway) {
    const button = row.getByRole("button", { name, exact: true });
    if ((await button.count()) === 0) continue;
    await button.click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("button", { name, exact: true }).click();
    await expect(dialog).toBeHidden();
    // "All" leaves out people whose access was removed.
    await expect(row).toHaveCount(0);
    return;
  }
  throw new Error("The row offers no way to take the access away");
}

/** One row of "Your workspaces" on Profile, found by its role label. */
function workspaceRow(page: Page, roleLabel: string): Locator {
  return page
    .getByRole("region", { name: UI.workspaces })
    .getByRole("listitem")
    .filter({ has: page.getByText(roleLabel, { exact: true }) });
}

test.beforeAll(async ({ browser }) => {
  admin = await newPage(browser);
});

// Always delete the Cognito users this run created, even when a test failed, and close contexts.
test.afterAll(async () => {
  const emails = [landlord, staff];
  const results = await Promise.allSettled(emails.map((e) => deleteCognitoUser(e))); // ignores UserNotFoundException
  await Promise.allSettled(contexts.map((c) => c.close()));
  const leaked = emails.filter((_, i) => results[i].status === "rejected");
  if (leaked.length > 0) {
    console.error(`E2E cleanup failed, delete these Cognito users manually: ${leaked.join(", ")}`);
    throw new Error(`Could not delete Cognito users: ${leaked.join(", ")}`);
  }
});

test("agency admin logs in and sees the agency layout", async () => {
  await logIn(admin, env.adminEmail, env.adminPassword);
  const menu = mainMenu(admin);
  for (const item of UI.agencyMenu) {
    await expect(menu.getByRole("link", { name: item, exact: true })).toBeVisible();
  }
  await expect(menu.getByRole("link", { name: UI.oldTeam, exact: true })).toHaveCount(0);
});

test("People replaces the Team page, and tenants are not invited from it", async () => {
  // The old address still works: it opens the Team tab of People.
  await admin.goto("/team");
  await expect(admin).toHaveURL(/\/people\?tab=team$/);
  await expect(admin.getByRole("heading", { level: 1, name: UI.people, exact: true })).toBeVisible();
  await expect(admin.getByText(UI.peopleSubtitle)).toBeVisible();
  for (const tab of UI.tabs) {
    await expect(admin.getByRole("link", { name: tab, exact: true })).toBeVisible();
  }

  await admin.goto("/people?tab=tenants");
  await expect(admin.getByText(UI.tenantNote)).toBeVisible();
  await expect(admin.getByRole("link", { name: UI.goToTenancies })).toBeVisible();
  await expect(admin.getByRole("button", { name: UI.invite, exact: true })).toHaveCount(0);
});

test("admin invites a member of staff and a landlord", async () => {
  await invite(admin, "team", UI.roleStaff, "E2E Staff", staff);
  await invite(admin, "landlords", UI.roleLandlord, "E2E Landlord", landlord);
});

test("landlord signs in for the first time and sees the landlord layout", async ({ browser }) => {
  await setPermanentPassword(landlord);
  const page = await newPage(browser);
  // A first ever sign-in with one invite waiting accepts it (D51): no Accept step.
  await logIn(page, landlord, TEST_PASSWORD);
  const menu = mainMenu(page);
  await expect(menu.getByRole("link", { name: UI.landlordProperties, exact: true })).toBeVisible();
  await expect(menu.getByRole("link", { name: UI.people, exact: true })).toHaveCount(0);
  await logOut(page);

  // The agency now reads the person as active.
  const row = await findPerson(admin, "landlords", landlord);
  await expect(row.getByText(UI.stateActive, { exact: true })).toBeVisible();
});

test("a person with a second invite accepts it, switches between the two, and removal takes effect", async ({ browser }) => {
  await setPermanentPassword(staff);
  const page = await newPage(browser);
  const menu = mainMenu(page);
  await logIn(page, staff, TEST_PASSWORD);
  await expect(menu.getByRole("link", { name: UI.agencyProperties, exact: true })).toBeVisible();

  // The same person is invited as a landlord. They have signed in before, so nothing is accepted
  // for them (D51): the invite waits until they choose Accept.
  await invite(admin, "landlords", UI.roleLandlord, "E2E Staff", staff);

  await page.goto("/profile");
  await expect(page.getByRole("heading", { name: UI.invitedCard })).toBeVisible();
  await expect(page.getByText(UI.inviteLine)).toBeVisible();
  // One invite is waiting, so the first Accept on the page is its own.
  await page.getByRole("button", { name: UI.accept }).first().click();
  await expect(page.getByRole("heading", { name: UI.invitedCard })).toHaveCount(0);

  // Both kinds of access are listed; the one in use says so and the other can be switched to.
  const asStaff = workspaceRow(page, UI.staffLabel);
  const asLandlord = workspaceRow(page, UI.landlordLabel);
  await expect(asStaff.getByText(UI.current, { exact: true })).toBeVisible();
  await asLandlord.getByRole("button", { name: UI.switchTo, exact: true }).click();
  await expect(menu.getByRole("link", { name: UI.landlordProperties, exact: true })).toBeVisible();

  await page.goto("/profile");
  await expect(asLandlord.getByText(UI.current, { exact: true })).toBeVisible();
  // End as staff, so the access removed next is not the one in use.
  await asStaff.getByRole("button", { name: UI.switchTo, exact: true }).click();
  await expect(menu.getByRole("link", { name: UI.agencyProperties, exact: true })).toBeVisible();

  // The admin removes the landlord access; the person's next page no longer offers it.
  const row = await findPerson(admin, "landlords", staff);
  await expect(row.getByText(UI.stateActive, { exact: true })).toBeVisible();
  await takeAway(admin, row);

  await page.goto("/profile");
  await expect(asStaff.getByText(UI.current, { exact: true })).toBeVisible();
  await expect(asLandlord).toHaveCount(0);
  await expect(page.getByRole("button", { name: UI.switchTo, exact: true })).toHaveCount(0);
  await logOut(page);
});

test("admin removes the test people", async () => {
  await takeAway(admin, await findPerson(admin, "team", staff));
  await takeAway(admin, await findPerson(admin, "landlords", landlord));
  await logOut(admin);
});
