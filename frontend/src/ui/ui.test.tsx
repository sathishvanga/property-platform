import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { Badge, Button, Dialog, KeyValue, ToastProvider, useToast } from "@/ui";

test("button variants and loading state", () => {
  render(<><Button>Save</Button><Button variant="destructive" loading>Remove</Button></>);
  expect(screen.getByRole("button", { name: "Save" })).toHaveClass("bg-primary");
  const remove = screen.getByRole("button", { name: /Remove/ });
  expect(remove).toBeDisabled();
  expect(remove).toHaveAttribute("aria-busy", "true");
});

test("badge tone classes", () => {
  render(<Badge tone="amber">Awaiting</Badge>);
  expect(screen.getByText("Awaiting")).toHaveClass("bg-amber-50");
});

test("key value rows", () => {
  render(<KeyValue rows={[{ label: "Email", value: "a@b.test" }]} />);
  expect(screen.getByText("Email")).toBeInTheDocument();
  expect(screen.getByText("a@b.test")).toBeInTheDocument();
});

test("dialog closes on Escape", async () => {
  const onClose = vi.fn();
  render(<Dialog open title="Remove member" onClose={onClose}>Sure?</Dialog>);
  expect(screen.getByRole("dialog", { name: "Remove member" })).toBeInTheDocument();
  await userEvent.keyboard("{Escape}");
  expect(onClose).toHaveBeenCalled();
});

function ToastButton() {
  const toast = useToast();
  return <button onClick={() => toast.show("Invitation sent")}>go</button>;
}

test("toast shows a message", async () => {
  render(<ToastProvider><ToastButton /></ToastProvider>);
  await userEvent.click(screen.getByText("go"));
  expect(screen.getByRole("status")).toHaveTextContent("Invitation sent");
});

function DialogHarness() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>trigger</button>
      <Dialog open={open} title="Confirm" onClose={() => setOpen(false)} actions={<><button>Cancel</button><button>Confirm</button></>}>
        Body
      </Dialog>
    </>
  );
}

test("dialog moves focus in, traps Tab, and restores focus on close", async () => {
  render(<DialogHarness />);
  const trigger = screen.getByText("trigger");
  await userEvent.click(trigger);
  const dialog = screen.getByRole("dialog");
  expect(dialog).toContainElement(document.activeElement as HTMLElement);

  screen.getByText("Confirm", { selector: "button" }).focus();
  await userEvent.tab();
  expect(screen.getByText("Cancel")).toHaveFocus();
  await userEvent.tab({ shift: true });
  expect(screen.getByText("Confirm", { selector: "button" })).toHaveFocus();

  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(trigger).toHaveFocus();
});

test("error toast uses role alert", async () => {
  function ErrButton() {
    const toast = useToast();
    return <button onClick={() => toast.show("Boom", "error")}>err</button>;
  }
  render(<ToastProvider><ErrButton /></ToastProvider>);
  await userEvent.click(screen.getByText("err"));
  expect(screen.getByRole("alert")).toHaveTextContent("Boom");
});

test("a second toast is not dismissed by the first timer", () => {
  vi.useFakeTimers();
  try {
    function Two() {
      const toast = useToast();
      return (
        <>
          <button onClick={() => toast.show("first")}>a</button>
          <button onClick={() => toast.show("second")}>b</button>
        </>
      );
    }
    render(<ToastProvider><Two /></ToastProvider>);
    act(() => screen.getByText("a").click());
    act(() => { vi.advanceTimersByTime(3000); });
    act(() => screen.getByText("b").click());
    act(() => { vi.advanceTimersByTime(1000); });
    expect(screen.getByRole("status")).toHaveTextContent("second");
    act(() => { vi.advanceTimersByTime(3000); });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  } finally {
    vi.useRealTimers();
  }
});

test("dialog is drawn on the body, so a spaced parent cannot push its backdrop down", () => {
  render(
    <div className="space-y-4">
      <p>Above</p>
      <Dialog open title="Record a payment" onClose={() => {}}>Form</Dialog>
    </div>,
  );
  const backdrop = screen.getByRole("dialog").parentElement;
  expect(backdrop?.parentElement).toBe(document.body);
});

test("dialog panel stays inside the viewport and its body scrolls, with the title and actions outside the scroller", () => {
  render(<Dialog open title="Tall" onClose={() => {}} actions={<button>Save</button>}><p>Body text</p></Dialog>);
  const panel = screen.getByRole("dialog", { name: "Tall" });
  expect(panel.className).toMatch(/max-h-\[calc\(100dvh-2rem\)\]/);
  expect(panel).toHaveClass("flex", "flex-col");
  const scroller = screen.getByText("Body text").parentElement as HTMLElement;
  expect(scroller).toHaveClass("overflow-y-auto", "overscroll-contain");
  expect(scroller).not.toContainElement(screen.getByRole("button", { name: "Save" }));
  expect(scroller).not.toContainElement(screen.getByRole("heading", { name: "Tall" }));
});

test("dialog stops the page behind it from scrolling while open", () => {
  const { rerender } = render(<Dialog open title="Lock" onClose={() => {}}>x</Dialog>);
  expect(document.body.style.overflow).toBe("hidden");
  rerender(<Dialog open={false} title="Lock" onClose={() => {}}>x</Dialog>);
  expect(document.body.style.overflow).toBe("");
});

test("a refusal stays on the screen longer than good news", () => {
  vi.useFakeTimers();
  try {
    function Refused() {
      const toast = useToast();
      return <button onClick={() => toast.show("An invite was sent to this person in the last 10 minutes.", "error")}>go</button>;
    }
    render(<ToastProvider><Refused /></ToastProvider>);
    act(() => screen.getByText("go").click());
    // Good news is gone after 3.5 seconds; a sentence to read is still there.
    act(() => { vi.advanceTimersByTime(7000); });
    expect(screen.getByRole("alert")).toHaveTextContent("An invite was sent to this person in the last 10 minutes.");
    act(() => { vi.advanceTimersByTime(1500); });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  } finally {
    vi.useRealTimers();
  }
});

test("a dialog with choices to pick from opens on the choice that is made", () => {
  render(
    <Dialog open title="Invite someone" onClose={() => {}}>
      <input type="radio" name="role" value="admin" aria-label="Admin" readOnly />
      <input type="radio" name="role" value="staff" aria-label="Staff" checked readOnly />
      <input aria-label="Full name" />
    </Dialog>,
  );
  expect(screen.getByRole("radio", { name: "Staff" })).toHaveFocus();
});

test("a dialog that holds typed text is not closed by a click outside it; any other is", async () => {
  const onClose = vi.fn();
  const { rerender } = render(<Dialog open form title="Reason" onClose={onClose}><input aria-label="Reason" /></Dialog>);
  await userEvent.click(screen.getByRole("dialog").parentElement!);
  expect(onClose).not.toHaveBeenCalled();
  await userEvent.keyboard("{Escape}");
  expect(onClose).toHaveBeenCalledTimes(1);
  rerender(<Dialog open title="Sure?" onClose={onClose}>Text</Dialog>);
  await userEvent.click(screen.getByRole("dialog").parentElement!);
  expect(onClose).toHaveBeenCalledTimes(2);
});
