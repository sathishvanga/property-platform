import { render, waitFor } from "@testing-library/react";
import { loginRedirect } from "@/auth/loginRedirect";
import App from "./App";

test("app boots to sign-in when signed out", async () => {
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => {});
  render(<App />);
  await waitFor(() => expect(go).toHaveBeenCalledTimes(1));
});
