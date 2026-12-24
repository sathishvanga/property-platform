import { LOGIN_URL, loginUrl } from "./loginRedirect";

test("only the known paths are passed as return_to", () => {
  expect(loginUrl()).toBe(LOGIN_URL);
  expect(loginUrl("/apply/k3J9xQ2mP0aZ")).toBe("/api/v1/auth/login?return_to=%2Fapply%2Fk3J9xQ2mP0aZ");
  expect(loginUrl("/apply/k3J9xQ2mP0aZ#viewing")).toBe("/api/v1/auth/login?return_to=%2Fapply%2Fk3J9xQ2mP0aZ%23viewing");
  expect(loginUrl("/start-agency")).toBe("/api/v1/auth/login?return_to=%2Fstart-agency");
  expect(loginUrl("/join")).toBe("/api/v1/auth/login?return_to=%2Fjoin");
  const bad = [
    "https://evil.test/apply/k3J9xQ2mP0aZ", "//evil.test/apply/k3J9xQ2mP0aZ", "/apply/short", "/apply/k3J9xQ2mP0aZ/x", "/home",
    "/apply/k3J9xQ2mP0a!", "/start-agency/x", "/join?next=/home", "//evil.example", "/join\n", "x/join", "/joined",
    "/apply/k3J9xQ2mP0aZ#", "/apply/k3J9xQ2mP0aZ#other", "/apply/k3J9xQ2mP0aZ#viewing/x", "//evil.test/apply/k3J9xQ2mP0aZ#viewing", "/join#viewing",
  ];
  for (const path of bad) expect(loginUrl(path)).toBe(LOGIN_URL);
});
