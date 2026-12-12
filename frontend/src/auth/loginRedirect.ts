export const LOGIN_URL = "/api/v1/auth/login";

export const loginRedirect = {
  go(): void {
    window.location.assign(LOGIN_URL);
  },
};
