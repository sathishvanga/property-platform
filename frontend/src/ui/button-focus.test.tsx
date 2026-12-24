import { render, screen } from "@testing-library/react";
import { useRef } from "react";
import { Button } from "./Button";

/** A browser drops focus to the page body when the focused button is disabled; jsdom does not. */
function asBrowser() {
  const other = document.body.appendChild(document.createElement("input"));
  other.focus();
  other.remove(); // jsdom will not blur a disabled button, but focus on an element that goes falls to the body
}

test("a button that was pressed has focus again once its request has settled", () => {
  const { rerender } = render(<Button>Save</Button>);
  const button = screen.getByRole("button", { name: "Save" });
  button.focus();
  rerender(<Button loading>Save</Button>);
  asBrowser();
  expect(document.body).toHaveFocus();
  rerender(<Button>Save</Button>);
  expect(button).toHaveFocus();
});

test("focus that has moved on, or never was on the button, is left alone", () => {
  const page = (loading: boolean) => (
    <>
      <Button loading={loading}>Save</Button>
      <input aria-label="Name" />
    </>
  );
  const { rerender } = render(page(false));
  screen.getByRole("button", { name: "Save" }).focus();
  rerender(page(true));
  screen.getByLabelText("Name").focus();
  rerender(page(false));
  expect(screen.getByLabelText("Name")).toHaveFocus();
  // Sent from the keyboard in a field: the button did not have focus and does not take it.
  asBrowser();
  rerender(page(true));
  rerender(page(false));
  expect(document.body).toHaveFocus();
});

test("a ref still reaches the button", () => {
  let seen: HTMLButtonElement | null = null;
  function Page() {
    const ref = useRef<HTMLButtonElement>(null);
    return <Button ref={ref} onClick={() => (seen = ref.current)}>Menu</Button>;
  }
  render(<Page />);
  screen.getByRole("button", { name: "Menu" }).click();
  expect(seen).toBe(screen.getByRole("button", { name: "Menu" }));
});
