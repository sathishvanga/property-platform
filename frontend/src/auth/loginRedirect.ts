export const LOGIN_URL = "/api/v1/auth/login";
const RETURN_TO = /^\/apply\/[A-Za-z0-9]{12}$/;

export function loginUrl(returnTo?: string): string {
  return returnTo && RETURN_TO.test(returnTo) ? `${LOGIN_URL}?return_to=${encodeURIComponent(returnTo)}` : LOGIN_URL;
}

export const loginRedirect = {
  go(returnTo?: string): void {
    window.location.assign(loginUrl(returnTo));
  },
};
