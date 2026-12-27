/* eslint-disable no-restricted-properties -- the rule keeps auth data out of storage; this is only the time of the last automatic redirect. */
export const LOGIN_URL = "/api/v1/auth/login";
// The same shapes the API accepts (backend `RETURN_TO_PATTERN`); anything else is dropped.
const RETURN_TO = /^(\/apply\/[A-Za-z0-9]{12}(?:#viewing)?|\/start-agency|\/start-workspace|\/join)$/;

export function loginUrl(returnTo?: string): string {
  return returnTo && RETURN_TO.test(returnTo) ? `${LOGIN_URL}?return_to=${encodeURIComponent(returnTo)}` : LOGIN_URL;
}

const SENT_KEY = "pp.sent-to-sign-in";
const JUST_SENT_MS = 10_000;

export const loginRedirect = {
  go(returnTo?: string): void {
    window.location.assign(loginUrl(returnTo));
  },
  /** Go without being asked, and remember when. */
  auto(): void {
    sessionStorage.setItem(SENT_KEY, String(Date.now()));
    loginRedirect.go();
  },
  /** Sent moments ago and back already without a session (a browser that blocks our cookie, or
   * the Back button): sending again could go round for ever, so the person is asked instead. */
  justSent(): boolean {
    return Date.now() - Number(sessionStorage.getItem(SENT_KEY)) < JUST_SENT_MS;
  },
  forget(): void {
    sessionStorage.removeItem(SENT_KEY);
  },
};
