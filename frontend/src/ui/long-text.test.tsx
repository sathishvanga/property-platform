import { screen } from "@testing-library/react";
import { Card } from "./Card";
import { Dialog } from "./Dialog";
import { PageHeader } from "./PageHeader";
import { renderWithProviders } from "@/test/render";

// jsdom has no layout, so these pin the classes that stop a long word or web address from
// pushing the page sideways.
const LONG = "A".repeat(80);

test("a page title and subtitle wrap anywhere", () => {
  renderWithProviders(<PageHeader title={LONG} subtitle={`About ${LONG}`} />);
  for (const text of [screen.getByRole("heading", { name: LONG }), screen.getByText(`About ${LONG}`)]) {
    expect(text).toHaveClass("[overflow-wrap:anywhere]");
  }
});

test("a card can shrink inside a grid and wraps long text", () => {
  renderWithProviders(<Card title="Details">{LONG}</Card>);
  expect(screen.getByRole("region", { name: "Details" })).toHaveClass("min-w-0", "[overflow-wrap:anywhere]");
});

test("the title of a dialog wraps", () => {
  renderWithProviders(<Dialog open title={`Suspend ${LONG}?`} onClose={() => {}}>Why?</Dialog>);
  expect(screen.getByRole("heading", { name: `Suspend ${LONG}?` })).toHaveClass("[overflow-wrap:anywhere]");
});
