import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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
