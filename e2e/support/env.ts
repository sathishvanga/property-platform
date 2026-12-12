function need(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`Missing environment variable ${name}`);
  return value;
}

export const env = {
  baseUrl: need("E2E_BASE_URL").replace(/\/+$/, ""),
  adminEmail: need("E2E_ADMIN_EMAIL"),
  adminPassword: need("E2E_ADMIN_PASSWORD"),
  adminTotpSecret: need("E2E_ADMIN_TOTP_SECRET"),
  inbox: need("E2E_INBOX"),
  userPoolId: need("E2E_USER_POOL_ID"),
};

const run = Date.now().toString(36);

/** Lower case: the backend lowercases invited emails, and the UI shows them as stored. */
export function testEmail(label: string): string {
  const [local, domain] = env.inbox.split("@");
  return `${local}+e2e-${run}-${label}@${domain}`.toLowerCase();
}
