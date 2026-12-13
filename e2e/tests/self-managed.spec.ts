import { expect, test, type Page } from "@playwright/test";
import {
  confirmSelfSignUp,
  deleteCognitoUser,
  freshTotp,
  logIn,
  signInOnHostedUi,
  signUpOnHostedUi,
  TEST_PASSWORD,
} from "../support/cognito";
import { env, testEmail } from "../support/env";
import { tinyPng } from "../support/image";

/**
 * Self-managing landlord journey (sub-project 3 spec sections 4.1 and 4.2). Operator-run against dev only;
 * see docs/runbooks/dev-setup.md section 8. Accessible names come from the frontend plan (S-F1, S-F2) and
 * the properties frontend plan (F3, F4); they are collected in UI so a wording change is a one-line fix.
 */
const UI = {
  // S-F1 access screen and start workspace
  manageOwn: "Manage my own properties",
  startHeading: "Start managing your properties",
  workspaceName: "Workspace name",
  publicLabel: "Name shown on listings",
  createWorkspace: "Create workspace",
  // Foundation MFA setup
  mfaHeading: "Set up two-factor sign-in",
  mfaCode: "6-digit code",
  turnOn: "Turn on",
  logInAgain: "Log in again",
  // F3 property form (S-F2 hides the landlord and approval controls)
  addPropertyHeading: "Add property",
  addressLine1: "Address line 1",
  town: "Town or city",
  postcode: "Postcode",
  bedrooms: "Bedrooms",
  furnishing: "Furnishing",
  landlordMode: "How to add the landlord",
  approvalAuthority: "Who decides applications",
  addPropertyButton: "Add property",
  propertyAddedToast: "Property added",
  // F4 listing editor
  headline: "Headline",
  description: "Description",
  area: "Area shown to applicants",
  rent: "Rent (£)",
  rentFrequency: "Rent is paid",
  availableFrom: "Available from",
  accepting: "Accepting applications",
  createListing: "Create draft listing",
  draftCreatedToast: "Draft listing created",
  addPhotos: "Add photos",
  photoAlt: "Photo 1",
  statusRegion: "Status",
  publish: "Publish listing",
  published: "Published",
  applyLink: "Apply link",
  closeListing: "Close listing",
  listingClosedToast: "Listing closed",
  // F3 archive
  archive: "Archive",
  archiveConfirm: "Archive property",
  archivedToast: "Property archived",
} as const;

test.describe.configure({ mode: "serial" });

const run = Date.now().toString(36);
const street = `${run} E2E Owner Street`;
const headline = `E2E owner flat ${run}`;
const owner = testEmail("owner");

let page: Page;
let totpSecret = "";
let propertyPath = "";

function isoInDays(days: number): string {
  return new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10);
}

/** The toast is role=status; the loading spinner is too, so always match by text. */
function toast(p: Page, text: string) {
  return p.getByRole("status").filter({ hasText: text });
}

test.beforeAll(async ({ browser }) => {
  page = await (await browser.newContext()).newPage();
});

test.afterAll(async () => {
  const result = await deleteCognitoUser(owner).then(() => null, (e: unknown) => e);
  await page.context().close();
  if (result) {
    console.error(`E2E cleanup failed, delete this Cognito user manually: ${owner}`);
    throw new Error(`Could not delete Cognito user: ${owner}`);
  }
});

test("a new user signs up, starts a workspace and sets up two-factor sign-in", async () => {
  await page.goto("/");
  await page.getByRole("button", { name: "Log in", exact: true }).click();
  await signUpOnHostedUi(page, owner, TEST_PASSWORD);
  // Stand-in for typing the emailed code; also sets email_verified, which the backend requires.
  await confirmSelfSignUp(owner);
  await page.goto("/");
  await page.getByRole("button", { name: "Log in", exact: true }).click();
  await signInOnHostedUi(page, owner, TEST_PASSWORD);

  // No membership yet: the access screen offers the self-managed route (spec 4.1 step 1).
  await page.getByRole("button", { name: UI.manageOwn }).click();
  await expect(page.getByRole("heading", { level: 1, name: UI.startHeading })).toBeVisible();
  await expect(page.getByLabel(UI.workspaceName)).toHaveValue("My properties");
  await expect(page.getByLabel(UI.publicLabel)).toHaveValue("Private landlord");
  const created = page.waitForResponse((r) => r.url().endsWith("/api/v1/workspaces") && r.request().method() === "POST");
  await page.getByRole("button", { name: UI.createWorkspace }).click();
  expect((await created).status()).toBe(201);

  // owner_landlord needs TOTP: the switch yields the MFA setup session (clarification 3).
  await expect(page.getByRole("heading", { name: UI.mfaHeading })).toBeVisible();
  const secret = page.locator("code").first();
  await expect(secret).toHaveText(/^[A-Z2-7]{16,}$/);
  totpSecret = (await secret.textContent())!.trim();
  await page.getByLabel(UI.mfaCode).fill(await freshTotp(totpSecret));
  await page.getByRole("button", { name: UI.turnOn }).click();
  await expect(page.getByRole("button", { name: UI.logInAgain })).toBeVisible();

  // Drop the hosted UI's own session cookie so Cognito shows the form and asks for the new TOTP code.
  await page.context().clearCookies();
  await logIn(page, owner, TEST_PASSWORD, totpSecret);
  const nav = page.getByRole("navigation", { name: "Main" });
  for (const label of ["Dashboard", "Properties", "Listings", "Applications", "Tenancies", "People", "Profile"]) {
    await expect(nav.getByRole("link", { name: label, exact: true })).toBeVisible();
  }
  await expect(nav.getByRole("link", { name: "Team" })).toHaveCount(0);
  await expect(page.getByText(/agency/i)).toHaveCount(0);
});

test("the owner adds a property with no landlord or approval step", async () => {
  await page.goto("/properties/new");
  await expect(page.getByRole("heading", { level: 1, name: UI.addPropertyHeading })).toBeVisible();
  await expect(page.getByLabel(UI.landlordMode)).toHaveCount(0);
  await expect(page.getByLabel(UI.approvalAuthority)).toHaveCount(0);
  await page.getByLabel(UI.addressLine1).fill(street);
  await page.getByLabel(UI.town).fill("London");
  await page.getByLabel(UI.postcode).fill("e14 5ab");
  await page.getByLabel(UI.bedrooms).fill("2");
  await page.getByLabel(UI.furnishing).selectOption("furnished");
  await page.getByRole("button", { name: UI.addPropertyButton }).click();

  await expect(page.getByRole("heading", { level: 1, name: street })).toBeVisible();
  await expect(toast(page, UI.propertyAddedToast)).toBeVisible();
  // The owner is the primary landlord (clarification 4).
  await expect(page.getByRole("region", { name: "Landlords" }).getByText("Primary")).toBeVisible();
  propertyPath = new URL(page.url()).pathname;
  expect(propertyPath).toMatch(/^\/properties\/[0-9a-f-]{36}$/);
  // Owners never see agency wording or controls that cannot work for them.
  await expect(page.getByText(/agency/i)).toHaveCount(0);
  const landlords = page.getByRole("region", { name: "Landlords" });
  await expect(landlords.getByRole("button", { name: /Make primary/ })).toHaveCount(0);
  await expect(landlords.getByRole("button", { name: /^Remove / })).toHaveCount(0);
});

test("the owner publishes a listing that shows the public label, not their name", async ({ request }) => {
  await page.goto(`${propertyPath}/listing`);
  await expect(page.getByText(/agency/i)).toHaveCount(0);
  await page.getByLabel(UI.headline).fill(headline);
  await page.getByLabel(UI.description).fill("A bright flat used by the end-to-end test. Synthetic data.");
  await page.getByLabel(UI.area).fill("Canary Wharf");
  await page.getByLabel(UI.rent).fill("1450");
  await page.getByLabel(UI.rentFrequency).selectOption("monthly");
  await page.getByLabel(UI.availableFrom).fill(isoInDays(14));
  await page.getByLabel(UI.accepting).check();
  await page.getByRole("button", { name: UI.createListing }).click();
  await expect(toast(page, UI.draftCreatedToast)).toBeVisible();

  await page.getByLabel(UI.addPhotos).setInputFiles({ name: "e2e-owner-flat.png", mimeType: "image/png", buffer: tinyPng(800, 600) });
  const preview = page.locator(`img[alt="${UI.photoAlt}"]`);
  await expect(preview).toBeVisible({ timeout: 60_000 });

  const status = page.getByRole("region", { name: UI.statusRegion });
  await status.getByRole("button", { name: UI.publish }).click();
  await expect(status.getByText(UI.published, { exact: true })).toBeVisible();
  const applyLink = await status.getByLabel(UI.applyLink).inputValue();
  const slug = new URL(applyLink).pathname.split("/").pop()!;

  // Clarification 2: the public agency name is the workspace's public label.
  const listing = await request.get(`${env.baseUrl}/api/v1/public/listings/${slug}`);
  expect(listing.status()).toBe(200);
  const body = (await listing.json()) as { headline: string; agency: { name: string } };
  expect(body.headline).toBe(headline);
  expect(body.agency.name).toBe("Private landlord");
  expect(JSON.stringify(body)).not.toContain(owner);
});

test("the owner closes the listing and archives the property", async () => {
  await page.goto(`${propertyPath}/listing`);
  const status = page.getByRole("region", { name: UI.statusRegion });
  await status.getByRole("button", { name: UI.closeListing }).click();
  await page.getByRole("dialog").getByRole("button", { name: UI.closeListing }).click();
  await expect(toast(page, UI.listingClosedToast)).toBeVisible();

  await page.goto(propertyPath);
  await page.getByRole("button", { name: UI.archive, exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: UI.archiveConfirm }).click();
  await expect(toast(page, UI.archivedToast)).toBeVisible();
});
