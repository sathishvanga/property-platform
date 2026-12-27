import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { ApiError } from "@/api/errors";
import { LinkRow, LoadError, PageHeader, StatusBadge, statusLabel } from "@/ui";

test("status badge labels and tones for staff", () => {
  render(<><StatusBadge status="occupied" /><StatusBadge status="vacant" /><StatusBadge status="submitted" /><StatusBadge status="something_new" /></>);
  expect(screen.getByText("Occupied")).toHaveClass("bg-green-50");
  expect(screen.getByText("Vacant")).toHaveClass("bg-amber-50");
  expect(screen.getByText("Awaiting review")).toBeInTheDocument();
  expect(screen.getByText("Something new")).toHaveClass("bg-gray-100");
});

test("applicants see plain outcome words", () => {
  expect(statusLabel("approved", "applicant")).toBe("Successful");
  expect(statusLabel("rejected", "applicant")).toBe("Unsuccessful");
  // Same words and colours as the landlord's view while it waits, so both sides describe it alike.
  expect(statusLabel("submitted", "applicant")).toBe("Awaiting review");
  expect(statusLabel("submitted", "applicant")).toBe(statusLabel("submitted"));
  expect(statusLabel("under_review", "applicant")).toBe(statusLabel("under_review"));
  expect(statusLabel("approved")).toBe("Approved");
});

test("load error distinguishes not found from other failures", () => {
  const { rerender } = render(
    <MemoryRouter><LoadError error={new ApiError({ type: "not-found", title: "Not found", status: 404 })} thing="property" /></MemoryRouter>,
  );
  expect(screen.getByText("Property not found")).toBeInTheDocument();
  rerender(<MemoryRouter><LoadError error={new ApiError({ type: "internal-error", title: "Something went wrong", status: 500 })} thing="property" /></MemoryRouter>);
  expect(screen.getByText("Couldn't load this property")).toBeInTheDocument();
  expect(screen.getByText("Something went wrong on our side. Please try again in a moment.")).toBeInTheDocument();
});

test("page header with back link and list row link", () => {
  render(
    <MemoryRouter>
      <PageHeader title="Applications" subtitle="All properties" back="/properties" />
      <ul>
        <li><LinkRow to="/properties/p1" icon="building" title="15 Alder Court" lines={["London E14 9XY", "No tenant"]} badge={<StatusBadge status="vacant" />} /></li>
      </ul>
    </MemoryRouter>,
  );
  expect(screen.getByRole("heading", { level: 1, name: "Applications" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Back" })).toHaveAttribute("href", "/properties");
  const row = screen.getByRole("link", { name: /15 Alder Court/ });
  expect(row).toHaveAttribute("href", "/properties/p1");
  expect(row).toHaveTextContent("No tenant");
  expect(row).toHaveTextContent("Vacant");
});

test("link row renders duplicate lines", () => {
  const spy = vi.spyOn(console, "error").mockImplementation(() => {});
  render(<MemoryRouter><LinkRow to="/x" icon="building" title="T" lines={["same", "same"]} /></MemoryRouter>);
  expect(screen.getAllByText("same")).toHaveLength(2);
  expect(spy).not.toHaveBeenCalled();
  spy.mockRestore();
});
