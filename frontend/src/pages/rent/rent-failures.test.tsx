import { onlineManager } from "@tanstack/react-query";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, receiptFixture, rentAccountFixture, rentEntryFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { RENT_KEY, rentKey } from "./queries";

const RENT = "*/api/v1/tenancies/t-1/rent";
const DOWN = { type: "about:blank", title: "Error", status: 500, detail: "Server error" };
const conflict = (detail: string) => HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail }, { status: 409 });

let accountLoads = 0;
let entryLoads = 0;

beforeEach(() => {
  accountLoads = 0;
  entryLoads = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff"))),
    http.get(RENT, () => {
      accountLoads += 1;
      return HttpResponse.json(rentAccountFixture());
    }),
    http.get(`${RENT}/entries`, () => {
      entryLoads += 1;
      return HttpResponse.json({ items: [rentEntryFixture()], next_cursor: null });
    }),
  );
});

async function open(button: string) {
  const view = renderWithProviders(<AppRoutes />, { route: "/tenancies/t-1/rent" });
  await userEvent.click(await screen.findByRole("button", { name: button }));
  return { ...view, dialog: screen.getByRole("dialog") };
}

const FORMS = [
  {
    button: "Record a payment",
    path: "payments",
    submit: "Record payment",
    twice: "This payment has already been recorded",
    fill: async (dialog: HTMLElement) => {
      await userEvent.type(within(dialog).getByLabelText("Amount (£)"), "925");
      await userEvent.selectOptions(within(dialog).getByLabelText("How it was paid"), "cash");
    },
  },
  {
    button: "Add an adjustment",
    path: "adjustments",
    submit: "Add adjustment",
    twice: "This adjustment has already been recorded",
    fill: async (dialog: HTMLElement) => {
      await userEvent.selectOptions(within(dialog).getByLabelText("Type"), "credit");
      await userEvent.type(within(dialog).getByLabelText("Amount (£)"), "50");
      await userEvent.type(within(dialog).getByLabelText("Reason"), "Boiler");
    },
  },
];

describe.each(FORMS)("$button", ({ button, path, submit, twice, fill }) => {
  test("a lost response refreshes the ledger and the balance", async () => {
    server.use(http.post(`${RENT}/${path}`, () => HttpResponse.error()));
    const { dialog } = await open(button);
    await fill(dialog);
    await userEvent.click(within(dialog).getByRole("button", { name: submit }));
    expect(await within(dialog).findByRole("alert")).toBeInTheDocument();
    await waitFor(() => expect([accountLoads, entryLoads]).toEqual([2, 2]));
    expect(within(dialog).getByRole("button", { name: submit })).toBeEnabled();
  });

  test("a duplicate says it is already recorded and offers no second attempt", async () => {
    server.use(http.post(`${RENT}/${path}`, () => conflict(twice)));
    const { dialog } = await open(button);
    await fill(dialog);
    await userEvent.click(within(dialog).getByRole("button", { name: submit }));
    expect(await within(dialog).findByText(twice)).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: submit })).not.toBeInTheDocument();
    await waitFor(() => expect([accountLoads, entryLoads]).toEqual([2, 2]));
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  test("offline, a save fails at once and keeps what was typed and the request key", async () => {
    const keys: string[] = [];
    server.use(
      http.post(`${RENT}/${path}`, async ({ request }) => {
        keys.push(((await request.json()) as { request_key: string }).request_key);
        return keys.length === 1 ? HttpResponse.error() : conflict(twice);
      }),
    );
    const { dialog } = await open(button);
    await fill(dialog);
    onlineManager.setOnline(false);
    try {
      await userEvent.click(within(dialog).getByRole("button", { name: submit }));
      expect(await within(dialog).findByRole("alert")).toBeInTheDocument();
      expect(within(dialog).getByRole("button", { name: submit })).toBeEnabled();
      expect(within(dialog).getByRole("button", { name: "Cancel" })).toBeEnabled();
      expect(within(dialog).getByLabelText("Amount (£)")).not.toHaveValue("");
    } finally {
      onlineManager.setOnline(true);
    }
    await userEvent.click(within(dialog).getByRole("button", { name: submit }));
    expect(await within(dialog).findByText(twice)).toBeInTheDocument();
    expect(keys).toHaveLength(2);
    expect(keys[1]).toBe(keys[0]);
  });

  test("cannot be closed while saving", async () => {
    server.use(http.post(`${RENT}/${path}`, async () => delay("infinite")));
    const { dialog } = await open(button);
    await fill(dialog);
    await userEvent.click(within(dialog).getByRole("button", { name: submit }));
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toBeDisabled();
    await userEvent.keyboard("{Escape}");
    fireEvent.click(dialog.parentElement!);
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});

test("a refused reversal refreshes the ledger and the balance", async () => {
  server.use(http.post("*/api/v1/rent/entries/e-1/reverse", () => conflict("This entry is already reversed")));
  const { dialog } = await open("Reverse");
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Bounced");
  await userEvent.click(within(dialog).getByRole("button", { name: "Reverse" }));
  expect(await within(dialog).findByText("This entry is already reversed")).toBeInTheDocument();
  await waitFor(() => expect([accountLoads, entryLoads]).toEqual([2, 2]));
});

test("offline, a reversal fails at once and keeps the reason", async () => {
  server.use(http.post("*/api/v1/rent/entries/e-1/reverse", () => HttpResponse.error()));
  const { dialog } = await open("Reverse");
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Bounced");
  onlineManager.setOnline(false);
  try {
    await userEvent.click(within(dialog).getByRole("button", { name: "Reverse" }));
    expect(await within(dialog).findByRole("alert")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toBeEnabled();
    expect(within(dialog).getByLabelText("Reason")).toHaveValue("Bounced");
  } finally {
    onlineManager.setOnline(true);
  }
});

test("a reversal invalidates the cached receipt", async () => {
  server.use(
    http.get("*/api/v1/rent/receipts/e-1", () => HttpResponse.json(receiptFixture())),
    http.post("*/api/v1/rent/entries/e-1/reverse", () => HttpResponse.json(rentEntryFixture({ reversed: true }))),
  );
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/rent/receipts/e-1" });
  await userEvent.click(await screen.findByRole("link", { name: "Back" }));
  const key = [...RENT_KEY, "receipt", "e-1"];
  expect(queryClient.getQueryState(key)?.isInvalidated).toBe(false);
  await userEvent.click(await screen.findByRole("button", { name: "Reverse" }));
  const dialog = screen.getByRole("dialog");
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Bounced");
  await userEvent.click(within(dialog).getByRole("button", { name: "Reverse" }));
  await waitFor(() => expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true));
});

test("the Print button is left off the printed receipt", async () => {
  server.use(http.get("*/api/v1/rent/receipts/e-1", () => HttpResponse.json(receiptFixture())));
  renderWithProviders(<AppRoutes />, { route: "/rent/receipts/e-1" });
  expect(await screen.findByRole("button", { name: "Print" })).toHaveClass("print:hidden");
});

test("a failed background refetch keeps the open form and what was typed", async () => {
  const { dialog, queryClient } = await open("Record a payment");
  await userEvent.type(within(dialog).getByLabelText("Amount (£)"), "925");
  server.use(http.get(RENT, () => HttpResponse.json(DOWN, { status: 500 })));
  await queryClient.invalidateQueries({ queryKey: rentKey("t-1"), exact: true });
  await waitFor(() => expect(queryClient.getQueryState(rentKey("t-1"))?.status).toBe("error"));
  expect(screen.getByLabelText("Amount (£)")).toHaveValue("925");
  expect(screen.queryByText("Couldn't load this rent record")).not.toBeInTheDocument();
});

test("a failed Load more keeps the entries and says so beside the button", async () => {
  server.use(
    http.get(`${RENT}/entries`, ({ request }) =>
      new URL(request.url).searchParams.get("cursor")
        ? HttpResponse.json(DOWN, { status: 500 })
        : HttpResponse.json({ items: [rentEntryFixture()], next_cursor: "c-2" }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-1/rent" });
  const ledger = await screen.findByRole("region", { name: "Ledger" });
  await userEvent.click(await within(ledger).findByRole("button", { name: "Load more" }));
  expect(await within(ledger).findByRole("alert")).toHaveTextContent("Server error");
  expect(within(ledger).getByRole("link", { name: "Receipt RCT-00012" })).toBeInTheDocument();
  expect(within(ledger).getByRole("button", { name: "Load more" })).toBeEnabled();
});

test("a failed ledger refresh keeps the entries and offers a retry", async () => {
  const { queryClient } = renderWithProviders(<AppRoutes />, { route: "/tenancies/t-1/rent" });
  const ledger = await screen.findByRole("region", { name: "Ledger" });
  await within(ledger).findByRole("link", { name: "Receipt RCT-00012" });
  server.use(http.get(`${RENT}/entries`, () => HttpResponse.json(DOWN, { status: 500 }), { once: true }));
  await queryClient.invalidateQueries({ queryKey: [...rentKey("t-1"), "entries"] });
  const retry = await within(ledger).findByRole("button", { name: "Retry" });
  expect(within(ledger).getByRole("link", { name: "Receipt RCT-00012" })).toBeInTheDocument();
  await userEvent.click(retry);
  await waitFor(() => expect(within(ledger).queryByRole("alert")).not.toBeInTheDocument());
  expect(within(ledger).getByRole("link", { name: "Receipt RCT-00012" })).toBeInTheDocument();
});
