import { render, screen } from "@testing-library/react";
import App from "./App";

test("app boots to the welcome screen when signed out", async () => {
  render(<App />);
  expect(await screen.findByRole("button", { name: "Log in" })).toBeInTheDocument();
});
