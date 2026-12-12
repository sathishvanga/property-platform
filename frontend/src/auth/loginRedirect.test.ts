import { LOGIN_URL, loginUrl } from "./loginRedirect";

test("only apply paths are passed as return_to", () => {
  expect(loginUrl()).toBe(LOGIN_URL);
  expect(loginUrl("/apply/k3J9xQ2mP0aZ")).toBe("/api/v1/auth/login?return_to=%2Fapply%2Fk3J9xQ2mP0aZ");
  for (const bad of ["https://evil.test/apply/k3J9xQ2mP0aZ", "//evil.test/apply/k3J9xQ2mP0aZ", "/apply/short", "/apply/k3J9xQ2mP0aZ/x", "/home", "/apply/k3J9xQ2mP0a!"]) {
    expect(loginUrl(bad)).toBe(LOGIN_URL);
  }
});
