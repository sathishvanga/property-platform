import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState, type FormEvent } from "react";
import { ApiError } from "@/api/errors";
import { CheckboxField, DateField, FormError, SelectField, TextArea, TextField, useFocusFirstError } from "./Field";

test("text field links its label, hint and error", () => {
  render(<TextField label="Headline" name="headline" value="" onChange={() => {}} hint="Shown at the top of the listing" error="Enter a headline" required />);
  const input = screen.getByLabelText("Headline");
  expect(input).toHaveAttribute("aria-invalid", "true");
  expect(input).toBeRequired();
  expect(input).toHaveAccessibleDescription("Shown at the top of the listing Enter a headline");
});

test("a valid field has no aria-invalid and no description", () => {
  render(<TextField label="Town" name="town" value="London" onChange={() => {}} />);
  const input = screen.getByLabelText("Town");
  expect(input).not.toHaveAttribute("aria-invalid");
  expect(input).not.toHaveAttribute("aria-describedby");
});

test("text area shows a character count when it has a limit", async () => {
  function H() {
    const [v, setV] = useState("");
    return <TextArea label="Message" name="message" value={v} onChange={setV} maxLength={2000} />;
  }
  render(<H />);
  await userEvent.type(screen.getByLabelText("Message"), "Hello");
  expect(screen.getByLabelText("Message")).toHaveAccessibleDescription("5 of 2000 characters");
});

test("select, date and checkbox fields are labelled and report changes", async () => {
  const onSelect = vi.fn();
  const onCheck = vi.fn();
  render(
    <>
      <SelectField label="Furnishing" name="furnishing" value="furnished" onChange={onSelect} options={[{ value: "furnished", label: "Furnished" }, { value: "unfurnished", label: "Unfurnished" }]} />
      <DateField label="Available from" name="available_from" value="2027-01-15" onChange={() => {}} min="2026-12-12" error="Choose a date" />
      <CheckboxField label="Accepting applications" name="accepting" checked={false} onChange={onCheck} />
    </>,
  );
  await userEvent.selectOptions(screen.getByLabelText("Furnishing"), "unfurnished");
  expect(onSelect).toHaveBeenCalledWith("unfurnished");
  expect(screen.getByLabelText("Available from")).toHaveAttribute("min", "2026-12-12");
  expect(screen.getByLabelText("Available from")).toHaveAccessibleDescription("Choose a date");
  await userEvent.click(screen.getByLabelText("Accepting applications"));
  expect(onCheck).toHaveBeenCalledWith(true);
});

test("the whole row of a checkbox ticks it, and its words are still its name", async () => {
  const onCheck = vi.fn();
  render(<CheckboxField label="Send the invite now" name="send_invite" checked onChange={onCheck} hint="Untick to add the landlord without giving them access yet." />);
  const box = screen.getByRole("checkbox", { name: "Send the invite now" });
  expect(box).toHaveAccessibleDescription("Untick to add the landlord without giving them access yet.");
  // The label holds the box and fills a row of at least 44 pixels: a press anywhere on it counts.
  const row = box.closest("label")!;
  expect(row).toHaveClass("min-h-11");
  await userEvent.click(row);
  expect(onCheck).toHaveBeenCalledWith(false);
});

function FocusHarness() {
  const ref = useRef<HTMLFormElement>(null);
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState<string | undefined>();
  useFocusFirstError(ref, attempt);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setError("Enter a town");
    setAttempt((a) => a + 1);
  };
  return (
    <form ref={ref} onSubmit={submit} noValidate>
      <TextField label="Address" name="a" value="1 High Street" onChange={() => {}} />
      <TextField label="Town" name="t" value="" onChange={() => {}} error={error} />
      <button type="submit">Save</button>
    </form>
  );
}

test("focus moves to the first invalid field after a failed submit", async () => {
  render(<FocusHarness />);
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(screen.getByLabelText("Town")).toHaveFocus();
});

test("FormError shows the problem detail, or a field hint for 422s, or nothing", () => {
  const { rerender } = render(<FormError error={null} fallback="Could not save" />);
  expect(screen.queryByRole("alert")).toBeNull();
  rerender(<FormError error={new ApiError({ type: "conflict", title: "Conflict", status: 409, detail: "listing already published" })} fallback="Could not save" />);
  expect(screen.getByRole("alert")).toHaveTextContent("listing already published");
  rerender(<FormError error={new ApiError({ type: "validation-error", title: "Invalid request", status: 422, errors: [{ loc: ["body", "town"], msg: "bad" }] })} fallback="Could not save" />);
  expect(screen.getByRole("alert")).toHaveTextContent("Check the highlighted fields and try again.");
});

test("FormError lists body-level validation messages instead of the generic title", () => {
  render(<FormError error={new ApiError({ type: "validation-error", title: "Invalid request", status: 422, errors: [{ loc: ["body"], msg: "The move-in date cannot be in the past" }] })} fallback="Could not save" />);
  expect(screen.getByRole("alert")).toHaveTextContent("The move-in date cannot be in the past");
});
