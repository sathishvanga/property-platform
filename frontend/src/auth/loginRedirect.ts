export const LOGIN_URL = "/api/v1/auth/login";
// The same shapes the API accepts (backend `RETURN_TO_PATTERN`); anything else is dropped.
const RETURN_TO = /^(\/apply\/[A-Za-z0-9]{12}(?:#viewing)?|\/start-agency|\/start-workspace|\/join)$/;

export function loginUrl(returnTo?: string): string {
  return returnTo && RETURN_TO.test(returnTo) ? `${LOGIN_URL}?return_to=${encodeURIComponent(returnTo)}` : LOGIN_URL;
}

export const loginRedirect = {
  go(returnTo?: string): void {
    window.location.assign(loginUrl(returnTo));
  },
};
