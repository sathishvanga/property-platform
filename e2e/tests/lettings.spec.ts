import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import {
  confirmSelfSignUp,
  deleteCognitoUser,
  logIn,
  signInOnHostedUi,
  signUpOnHostedUi,
  TEST_PASSWORD,
} from "../support/cognito";
import { env, testEmail } from "../support/env";
import { tinyPng } from "../support/image";

/**
 * Applicant-to-tenant journey (spec section 11, e2e). Operator-run against dev only; see
 * docs/runbooks/dev-setup.md section 8. Accessible names come from the frontend plan (F3-F7);
 * they are collected in UI so a wording change is a one-line fix here.
 */
const UI = {
  // F3 property form
  addPropertyHeading: "Add property",
  addressLine1: "Address line 1",
  town: "Town or city",
  postcode: "Postcode",
  bedrooms: "Bedrooms",
  furnishing: "Furnishing",
  landlordMode: "How to add the landlord",
  landlordName: "Landlord's full name",
  landlordEmail: "Landlord's email",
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
  // F7 apply and My applications
  signInToApply: "Sign in to apply",
  moveInDate: "Move-in date",
  children: "Number of children",
  fullName: "Your full name",
  employment: "Your employment status",
  income: "Your annual income (£, optional)",
  message: "Message to the agency (optional)",
  submitApplication: "Send application",
  applicationSent: "Application sent",
  viewMyApplications: "View my applications",
  myApplicationsHeading: "My applications",
  submitted: "Awaiting review",
  // F5 application detail
  recordRightToRent: (person: string) => `Record Right to Rent result for ${person}`,
  checkResult: "Result",
  passed: "Passed",
  saveResult: "Save result",
  checkRecordedToast: "Check recorded",
  approve: "Approve",
  approveConfirm: "Approve application",
  approvedToast: "Application approved",
  viewTenancy: "View draft tenancy",
  // F6 tenancy and My tenancy
  activate: "Activate tenancy",
  activateConfirm: "Activate",
  activatedToast: "Tenancy activated",
  active: "Active",
  endTenancy: "End tenancy",
  endedOn: "Last day of the tenancy",
  endReason: "Reason",
  endedToast: "Tenancy ended",
  ended: "Ended",
  myTenancyHeading: "My tenancy",
  // Profile, "Your workspaces" (agency onboarding spec 2026-12-22, section 9.7)
  workspaces: "Your workspaces",
  tenantLabel: "Tenant",
  switchTo: "Switch",
  // F3 archive
  archive: "Archive",
  archiveConfirm: "Archive property",
  archivedToast: "Property archived",
} as const;

test.describe.configure({ mode: "serial" });

const run = Date.now().toString(36);
const street = `${run} E2E Street`;
const headline = `E2E two-bed flat ${run}`;
const applicantName = "E2E Applicant";
const landlord = testEmail("lettings-landlord");
const applicant = testEmail("applicant");

/** ISO date `days` from today (UTC), for "Available from" and the move-in date. */
function isoInDays(days: number): string {
  return new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10);
}
// Today: the last test ends the tenancy on its first day, and only a day that is not in the
// future ends it at once (a later one is only scheduled, and the property cannot be archived).
const availableFrom = isoInDays(0);

let admin: Page;
let applicantPage: Page;
let propertyPath = "";
let applyPath = "";
let tenancyPath = "";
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

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

test.beforeAll(async ({ browser }) => {
  admin = await newPage(browser);
});

test.afterAll(async () => {
  const emails = [applicant, landlord];
  const results = await Promise.allSettled(emails.map((e) => deleteCognitoUser(e)));
  await Promise.allSettled(contexts.map((c) => c.close()));
  const leaked = emails.filter((_, i) => results[i].status === "rejected");
  if (leaked.length > 0) {
    console.error(`E2E cleanup failed, delete these Cognito users manually: ${leaked.join(", ")}`);
    throw new Error(`Could not delete Cognito users: ${leaked.join(", ")}`);
  }
});

test("admin adds a vacant property, inviting its landlord and delegating decisions", async () => {
  await logIn(admin, env.adminEmail, env.adminPassword);
  await admin.goto("/properties/new");
  await expect(admin.getByRole("heading", { level: 1, name: UI.addPropertyHeading })).toBeVisible();
  await admin.getByLabel(UI.addressLine1).fill(street);
  await admin.getByLabel(UI.town).fill("London");
  await admin.getByLabel(UI.postcode).fill("e14 5ab");
  await admin.getByLabel(UI.bedrooms).fill("2");
  await admin.getByLabel(UI.furnishing).selectOption("furnished");
  await admin.getByLabel(UI.landlordMode).selectOption("invite");
  await admin.getByLabel(UI.landlordName).fill("E2E Lettings Landlord");
  await admin.getByLabel(UI.landlordEmail).fill(landlord);
  // The agency decides, so the admin can approve below (decide rule, spec section 3).
  await admin.getByLabel(UI.approvalAuthority).selectOption("agency");
  await admin.getByRole("button", { name: UI.addPropertyButton }).click();

  await expect(admin.getByRole("heading", { level: 1, name: street })).toBeVisible();
  await expect(toast(admin, UI.propertyAddedToast)).toBeVisible();
  await expect(admin.getByText("Vacant", { exact: true })).toBeVisible();
  propertyPath = new URL(admin.url()).pathname;
  expect(propertyPath).toMatch(/^\/properties\/[0-9a-f-]{36}$/);
});

test("admin creates a listing with a photo and publishes it", async ({ request }) => {
  await admin.goto(`${propertyPath}/listing`);
  await admin.getByLabel(UI.headline).fill(headline);
  await admin.getByLabel(UI.description).fill("A bright flat used by the end-to-end test. Synthetic data.");
  await admin.getByLabel(UI.area).fill("Canary Wharf");
  await admin.getByLabel(UI.rent).fill("1450");
  await admin.getByLabel(UI.rentFrequency).selectOption("monthly");
  await admin.getByLabel(UI.availableFrom).fill(availableFrom);
  await admin.getByLabel(UI.accepting).check();
  await admin.getByRole("button", { name: UI.createListing }).click();
  await expect(toast(admin, UI.draftCreatedToast)).toBeVisible();

  // Browser -> S3 presigned POST (CSP connect-src and bucket CORS), then the API processes it.
  await admin.getByLabel(UI.addPhotos).setInputFiles({
    name: "e2e-flat.png",
    mimeType: "image/png",
    buffer: tinyPng(800, 600),
  });
  // The staff preview is a presigned private S3 URL (CSP img-src). Until the photo is ready a
  // placeholder div carries the same accessible name, so wait for the real <img>.
  const preview = admin.locator(`img[alt="${UI.photoAlt}"]`);
  await expect(preview).toBeVisible({ timeout: 60_000 });
  await expect.poll(() => preview.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);

  const status = admin.getByRole("region", { name: UI.statusRegion });
  await status.getByRole("button", { name: UI.publish }).click();
  await expect(status.getByText(UI.published, { exact: true })).toBeVisible();

  const applyLink = await status.getByLabel(UI.applyLink).inputValue();
  expect(applyLink).toMatch(new RegExp(`^${escapeRegExp(env.baseUrl)}/apply/[A-Za-z0-9]{12}$`));
  applyPath = new URL(applyLink).pathname;

  // Public payload and the CloudFront /media/* route (I1): the photo is served from public/.
  const slug = applyPath.split("/").pop()!;
  const listing = await request.get(`${env.baseUrl}/api/v1/public/listings/${slug}`);
  expect(listing.status()).toBe(200);
  const body = (await listing.json()) as { headline: string; photos: { large_url: string; thumb_url: string }[] };
  expect(body.headline).toBe(headline);
  expect(body).not.toHaveProperty("address_line1");
  expect(body.photos).toHaveLength(1);
  expect(body.photos[0].large_url.startsWith(`${env.baseUrl}/media/${slug}/`)).toBe(true);
  for (const url of [body.photos[0].large_url, body.photos[0].thumb_url]) {
    const photo = await request.get(url);
    expect(photo.status()).toBe(200);
    expect(photo.headers()["content-type"]).toBe("image/webp");
  }
});

test("applicant signs up through the Cognito page and applies", async ({ browser }) => {
  applicantPage = await newPage(browser);
  await applicantPage.goto(applyPath);
  await expect(applicantPage.getByRole("heading", { name: headline })).toBeVisible();

  await applicantPage.getByRole("button", { name: UI.signInToApply }).click();
  await signUpOnHostedUi(applicantPage, applicant, TEST_PASSWORD);
  // Stand-in for typing the emailed code; also sets email_verified, which the backend requires.
  await confirmSelfSignUp(applicant);

  await applicantPage.goto(applyPath);
  await applicantPage.getByRole("button", { name: UI.signInToApply }).click();
  await signInOnHostedUi(applicantPage, applicant, TEST_PASSWORD);
  // return_to brings the user back to the form, not to the no-access screen.
  await applicantPage.waitForURL((url) => url.pathname === applyPath);

  await applicantPage.getByLabel(UI.moveInDate).fill(availableFrom);
  await applicantPage.getByLabel(UI.children).fill("0");
  await applicantPage.getByLabel(UI.fullName).fill(applicantName);
  await applicantPage.getByLabel(UI.employment).selectOption("employed");
  await applicantPage.getByLabel(UI.income).fill("52000");
  await applicantPage.getByLabel(UI.message).fill("End-to-end test application. Synthetic data.");
  // POST /api/v1/apply/{slug} answers 201 with the full ApplicationOut.
  const applied = applicantPage.waitForResponse(
    (r) => r.url().includes("/api/v1/apply/") && r.request().method() === "POST",
  );
  await applicantPage.getByRole("button", { name: UI.submitApplication }).click();
  const appliedResponse = await applied;
  expect(appliedResponse.status()).toBe(201);
  const application = (await appliedResponse.json()) as { id: string; status: string; headline: string };
  expect(application.status).toBe("submitted");
  expect(application.headline).toBe(headline);
  await expect(applicantPage.getByRole("heading", { level: 2, name: UI.applicationSent })).toBeFocused();

  await applicantPage.getByRole("button", { name: UI.viewMyApplications }).click();
  await applicantPage.waitForURL((url) => url.pathname === "/my-applications");
  await expect(applicantPage.getByRole("heading", { level: 1, name: UI.myApplicationsHeading })).toBeVisible();
  const row = applicantPage.getByRole("listitem", { name: headline });
  await expect(row).toBeVisible();
  await expect(row.getByText(UI.submitted, { exact: true })).toBeVisible();
});

test("admin records Right to Rent, approves, and activates the tenancy", async () => {
  await admin.goto("/applications");
  await admin.getByRole("link", { name: new RegExp(escapeRegExp(street)) }).first().click();
  await admin.waitForURL(/\/applications\/[0-9a-f-]{36}$/);

  // England: Right to Rent is required for every adult before approval (spec 5.2).
  await admin.getByRole("button", { name: UI.recordRightToRent(applicantName) }).click();
  const checkDialog = admin.getByRole("dialog", { name: `Right to Rent: ${applicantName}` });
  // Choose the result explicitly; the dialog's default is not part of the contract.
  await checkDialog.getByLabel(UI.checkResult).selectOption({ label: UI.passed });
  await expect(checkDialog.getByLabel(UI.checkResult)).toHaveValue("passed");
  await checkDialog.getByRole("button", { name: UI.saveResult }).click();
  await expect(toast(admin, UI.checkRecordedToast)).toBeVisible();

  await admin.getByRole("button", { name: UI.approve, exact: true }).click();
  // POST .../approve answers 200 with ApproveOut, which carries the draft tenancy's id.
  const approved = admin.waitForResponse(
    (r) => /\/api\/v1\/applications\/[0-9a-f-]{36}\/approve$/.test(r.url()) && r.request().method() === "POST",
  );
  await admin.getByRole("dialog").getByRole("button", { name: UI.approveConfirm }).click();
  const approvedResponse = await approved;
  expect(approvedResponse.status()).toBe(200);
  const { tenancy_id: tenancyId } = (await approvedResponse.json()) as { tenancy_id: string };
  expect(tenancyId).toMatch(/^[0-9a-f-]{36}$/);
  await expect(toast(admin, UI.approvedToast)).toBeVisible();
  await admin.getByRole("link", { name: UI.viewTenancy }).click();
  await admin.waitForURL(/\/tenancies\/[0-9a-f-]{36}$/);
  tenancyPath = new URL(admin.url()).pathname;
  expect(tenancyPath).toBe(`/tenancies/${tenancyId}`);

  await admin.getByRole("button", { name: UI.activate }).click();
  await admin.getByRole("dialog").getByRole("button", { name: UI.activateConfirm, exact: true }).click();
  await expect(toast(admin, UI.activatedToast)).toBeVisible();
  await expect(admin.getByText(UI.active, { exact: true })).toBeVisible();
});

test("the applicant, now a tenant, sees My tenancy", async () => {
  // Activation granted a tenant membership; switch to it (or it is already active after a re-login).
  await applicantPage.goto("/profile");
  const asTenant = applicantPage
    .getByRole("region", { name: UI.workspaces })
    .getByRole("listitem")
    .filter({ has: applicantPage.getByText(UI.tenantLabel, { exact: true }) });
  await expect(asTenant).toBeVisible();
  // The row in use says "Current" and has no Switch.
  const switchToTenant = asTenant.getByRole("button", { name: UI.switchTo, exact: true });
  if ((await switchToTenant.count()) > 0) await switchToTenant.click();
  const nav = applicantPage.getByRole("navigation", { name: "Main" });
  await nav.getByRole("link", { name: "My tenancy" }).click();
  await expect(applicantPage.getByRole("heading", { level: 1, name: UI.myTenancyHeading })).toBeVisible();
  // Full address in the "Property information" card.
  await expect(applicantPage.getByText(street).first()).toBeVisible();
});

test("admin ends the tenancy and archives the property", async () => {
  await admin.goto(tenancyPath);
  await admin.getByRole("button", { name: UI.endTenancy }).click();
  const dialog = admin.getByRole("dialog");
  await dialog.getByLabel(UI.endedOn).fill(availableFrom);
  await dialog.getByLabel(UI.endReason).selectOption("created_in_error");
  await dialog.getByRole("button", { name: UI.endTenancy }).click();
  await expect(toast(admin, UI.endedToast)).toBeVisible();
  await expect(admin.getByText(UI.ended, { exact: true })).toBeVisible();

  await admin.goto(propertyPath);
  await admin.getByRole("button", { name: UI.archive, exact: true }).click();
  await admin.getByRole("dialog").getByRole("button", { name: UI.archiveConfirm }).click();
  await expect(toast(admin, UI.archivedToast)).toBeVisible();
});
