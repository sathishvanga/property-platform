/* eslint-disable no-restricted-properties -- the rule keeps auth data out of storage; this is only the public address of a listing. */
const KEY = "pp.after-sign-out";
const PAGE = /^\/apply\/[A-Za-z0-9]{12}(?:#viewing)?$/;

/** Signing out ends on the app's first page. This remembers the listing a person was on when they
 * chose to use a different account, so that page can send them back to it. Kept for this tab only. */
export const afterSignOut = {
  remember(page: string): void {
    sessionStorage.setItem(KEY, page);
  },
  page(): string | null {
    const page = sessionStorage.getItem(KEY);
    return page && PAGE.test(page) ? page : null;
  },
  forget(): void {
    sessionStorage.removeItem(KEY);
  },
};
