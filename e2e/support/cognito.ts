import {
  AdminDeleteUserCommand,
  AdminSetUserPasswordCommand,
  CognitoIdentityProviderClient,
} from "@aws-sdk/client-cognito-identity-provider";
import { expect, type Page } from "@playwright/test";
import { authenticator } from "otplib";
import { env } from "./env";

const client = new CognitoIdentityProviderClient({ region: "eu-west-2" });

export const TEST_PASSWORD = `E2e-${Date.now()}-Aa1!`;

/** Skip the emailed temporary password: make the invited user's password permanent. */
export async function setPermanentPassword(email: string): Promise<void> {
  await client.send(new AdminSetUserPasswordCommand({
    UserPoolId: env.userPoolId, Username: email, Password: TEST_PASSWORD, Permanent: true,
  }));
}

export async function deleteCognitoUser(email: string): Promise<void> {
  await client.send(new AdminDeleteUserCommand({ UserPoolId: env.userPoolId, Username: email }))
    .catch((e: { name?: string }) => { if (e.name !== "UserNotFoundException") throw e; });
}

let lastTotp = "";

/** A TOTP code that is valid for at least a few more seconds and differs from the previous one used. */
async function freshTotp(secret: string): Promise<string> {
  for (;;) {
    const remainingMs = authenticator.timeRemaining() * 1000;
    if (remainingMs < 3000) {
      await new Promise((r) => setTimeout(r, remainingMs + 500));
      continue;
    }
    const code = authenticator.generate(secret);
    if (code !== lastTotp) {
      lastTotp = code;
      return code;
    }
    await new Promise((r) => setTimeout(r, remainingMs + 500));
  }
}

function isAppRoot(url: URL): boolean {
  return url.origin === new URL(env.baseUrl).origin;
}

/**
 * Log in from the app's welcome screen through the Cognito hosted UI.
 * Selectors match the Cognito classic hosted UI (the default for domains created by AuthStack).
 * The classic UI renders the sign-in form twice (desktop and mobile); `:visible` picks the shown one.
 * These selectors can only be confirmed on the first real run.
 */
export async function logIn(page: Page, email: string, password: string, totpSecret?: string): Promise<void> {
  await page.goto("/");
  await page.getByRole("button", { name: "Log in", exact: true }).click();
  await page.waitForURL(/amazoncognito\.com/);
  await page.locator('input[name="username"]:visible').fill(email);
  await page.locator('input[name="password"]:visible').fill(password);
  await page.locator('input[name="signInSubmitButton"]:visible').click();
  if (totpSecret) {
    const code = page.locator('input[name="totpCode"]:visible, input#totpCode:visible').first();
    await code.waitFor();
    await code.fill(await freshTotp(totpSecret));
    await page.locator('button[type="submit"]:visible, input[type="submit"]:visible').first().click();
  }
  await page.waitForURL(isAppRoot);
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
}

export async function logOut(page: Page): Promise<void> {
  await page.goto("/profile");
  await page.getByRole("button", { name: "Log out", exact: true }).click();
  // The app redirects to the Cognito logout endpoint, which returns to the app root.
  await page.waitForURL((url) => isAppRoot(url) && url.pathname === "/");
  await expect(page.getByRole("button", { name: "Log in", exact: true })).toBeVisible();
}
