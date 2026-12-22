# Renewals and move-out (Sub-project 9) Implementation Plan - Part 02: Frontend

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Archive and renewal state on the tenancy pages and list, the Renewal card with "Start a renewal" and the reminder settings, the Move-out card (notice, dated items, forwarding address, check-out link, archive) and the Deposit return section with deductions, on the tenancy page and on My tenancy.

**Architecture:** Four tasks in order F-1 to F-4, on the client types regenerated in B-7. New files are given in full; changes to existing files are **Edits** (`Find` exactly once, `Replace with`). Files live in `frontend/src/pages/move-out/` (overview, Shared contracts).

**Tech Stack:** See `2026-12-22-renewals-move-out-00-overview.md`.

**Spec:** `docs/superpowers/specs/2026-12-22-renewals-move-out-design.md` (D1 to D24, section 6 screens). The overview's Global Constraints and Shared contracts apply to every task here. Every shell that runs `npm` first runs `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"`; run commands from `frontend/`.

**Wording rule (all tasks):** no screen text says compliant, valid, legal, lawful, statutory or deadline; a missing record reads "Not recorded". V-1 checks this with a test over `src/pages/move-out/`.

---

### Task F-1: Foundations - permissions, labels, queries, archived state and list filter

**Files:**

- Create: `frontend/src/pages/move-out/queries.ts`
- Create: `frontend/src/pages/move-out/labels.ts`
- Modify: `frontend/src/test/fixtures.ts`
- Modify: `frontend/src/test/handlers.ts`
- Modify: `frontend/src/lib/labels.ts`
- Modify: `frontend/src/pages/tenancies/ActiveManagement.tsx`
- Modify: `frontend/src/pages/tenancies/TenancyDetail.tsx`
- Modify: `frontend/src/pages/tenancies/TenanciesList.tsx`
- Modify: `frontend/src/pages/notifications/labels.ts`
- Create: `frontend/src/pages/move-out/archive.test.tsx`

**Interfaces:**

- Consumes: generated `TenancyOut`, `TenancyListItem`, `MoveOutOut`, `RenewalSettingsOut`.
- Produces: `moveOutKey(tenancyId)` = `["tenancy", tenancyId, "move-out"]`, `useMoveOut(tenancyId, enabled?)`, `useRefreshTenancy(tenancyId)` (invalidates `["tenancy", tenancyId]` and `["tenancies"]`), `RENEWAL_SETTINGS_KEY = ["renewal-settings"]`; labels `RENEWAL_STATE_TEXT`, `GIVEN_BY_LABELS`, `givenByOptions(selfManaged)`, `DEPOSIT_RESPONSE_LABELS`, `DEDUCTION_CATEGORY_LABELS`, `READ_ONLY_TEXT`, `NO_MONEY_MOVES`; fixtures `moveOutFixture(overrides)`; default handler `GET /api/v1/tenancies/:id/move-out`.

- [ ] **Step 1: Write the failing tests**

Edit `frontend/src/test/fixtures.ts`:

Find:

```ts
  "rent.view", "rent.manage", "rent.statements",
];
```

Replace with:

```ts
  "rent.view", "rent.manage", "rent.statements",
  "move_out.view", "move_out.manage",
];
```

Find:

```ts
    "rent.view", "rent.statements",
  ],
```

Replace with:

```ts
    "rent.view", "rent.statements",
    "move_out.view",
  ],
```

Find:

```ts
    "inspections.view", "inspections.respond",
    "rent.view",
  ],
```

Replace with:

```ts
    "inspections.view", "inspections.respond",
    "rent.view",
    "move_out.view", "move_out.give_address",
  ],
```

Find:

```ts
    cancelled_at: null,
    delete_cancels: false,
    ...overrides,
  };
}
```

Replace with:

```ts
    cancelled_at: null,
    delete_cancels: false,
    renews_tenancy_id: null,
    renewal_tenancy_id: null,
    renewal_state: "none",
    archived_at: null,
    can_archive: false,
    can_renew: true,
    ...overrides,
  };
}

/** The move-out answer of `t-riverside` while it is active with no last day (B-4, B-5). */
export function moveOutFixture(overrides: Partial<Schemas["MoveOutOut"]> = {}): Schemas["MoveOutOut"] {
  return {
    tenancy_id: "t-riverside",
    tenancy_status: "active",
    archived: false,
    last_day: null,
    end_reason: null,
    open: false,
    renewed: false,
    notice: null,
    notice_period_days: 30,
    move_out_on: null,
    keys_returned_on: null,
    keys_note: "",
    meters_read_on: null,
    meter_readings: "",
    note: "",
    forwarding: null,
    check_out: null,
    deposit: null,
    updated_by: null,
    updated_at: null,
    today: "2027-03-10",
    can_edit: false,
    can_give_address: false,
    can_record_notice: true,
    can_withdraw_notice: false,
    can_archive: false,
    ...overrides,
  };
}
```

(B-7 already added the six `TenancyOut` fields if typecheck needed them; then only add `moveOutFixture` and keep one copy of the fields.)

In `TENANCY_LIST`, add `archived: false,` after each `ended_on: ...,` line of every item (each item has exactly one).

Edit `frontend/src/test/handlers.ts`: import `moveOutFixture` with the other fixtures and add to the handler list, beside the deposit handler:

```ts
  http.get("*/api/v1/tenancies/:tenancyId/move-out", () => HttpResponse.json(moveOutFixture())),
  http.get("*/api/v1/renewal-settings", () => HttpResponse.json({ enabled: true, lead_days: 60, updated_at: null })),
```

Create `frontend/src/pages/move-out/archive.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, moveOutFixture, tenancyFixture, TENANCY_LIST, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role, tenancy = tenancyFixture()) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancy)),
  );
}

test("an archived tenancy shows a badge and the read-only line, and offers no changes", async () => {
  signIn(
    "agency_staff",
    tenancyFixture({ status: "ended", ended_on: "2026-11-30", end_reason: "notice_given", renewal_state: "ended", archived_at: "2027-02-01T09:00:00Z", can_renew: false }),
  );
  server.use(
    http.get("*/api/v1/tenancies/t-riverside/move-out", () =>
      HttpResponse.json(moveOutFixture({ tenancy_status: "ended", archived: true, last_day: "2026-11-30", can_record_notice: false })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  expect(await screen.findByText("Archived")).toBeInTheDocument();
  expect(screen.getByText("This tenancy is archived. It can be read but not changed.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Archive" })).not.toBeInTheDocument();
});

test("the end form never offers the renewed reason, and the detail shows it as Renewed", async () => {
  signIn("agency_staff", tenancyFixture({ ended_on: "2027-11-30", end_reason: "renewed", renewal_state: "renewed", renewal_tenancy_id: "t-next", can_renew: false }));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  expect(await screen.findByText("Renewed")).toBeInTheDocument();
  const end = screen.queryByRole("button", { name: "Change end date" }) ?? screen.queryByRole("button", { name: "End tenancy" });
  if (end) {
    await userEvent.click(end);
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).queryByRole("option", { name: "Renewed" })).not.toBeInTheDocument();
  }
});

test("the tenancies list filters archived tenancies and marks them", async () => {
  signIn("agency_staff");
  const seen: (string | null)[] = [];
  server.use(
    http.get("*/api/v1/tenancies", ({ request }) => {
      const archived = new URL(request.url).searchParams.get("archived");
      seen.push(archived);
      const items = archived === "true" ? [{ ...TENANCY_LIST[0], status: "ended", archived: true }] : TENANCY_LIST;
      return HttpResponse.json({ items, next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies" });
  await screen.findByText(TENANCY_LIST[0].property_address);
  expect(seen[0]).toBe("false");
  await userEvent.selectOptions(screen.getByLabelText("Show"), "archived");
  expect(await screen.findByText("Archived")).toBeInTheDocument();
  expect(seen).toContain("true");
});

test("the tenancy category has its own email switch", async () => {
  signIn("tenant");
  renderWithProviders(<AppRoutes />, { route: "/notifications/settings" });
  expect(await screen.findByText("Tenancy renewals and move-out")).toBeInTheDocument();
});
```

If the notification settings route is not `/notifications/settings`, use the built one (grep `CATEGORIES` users in `pages/notifications/`).

- [ ] **Step 2: Run them and see them fail**

Run: `npx vitest run src/pages/move-out/archive.test.tsx`
Expected: FAIL (no "Archived" badge, no "Show" filter, no tenancy category).

- [ ] **Step 3: Write the code**

Create `frontend/src/pages/move-out/queries.ts`:

```ts
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import type { components } from "@/api/schema";

export type MoveOut = components["schemas"]["MoveOutOut"];
export type DepositReturn = components["schemas"]["DepositReturnOut"];
export type DepositDeduction = components["schemas"]["DepositDeductionOut"];
export type RenewalSettings = components["schemas"]["RenewalSettingsOut"];

/** Under the tenancy's key, so a tenancy change refreshes its move-out too. */
export const moveOutKey = (tenancyId: string) => ["tenancy", tenancyId, "move-out"];
export const RENEWAL_SETTINGS_KEY = ["renewal-settings"];

export function useMoveOut(tenancyId: string, enabled = true) {
  return useQuery({
    queryKey: moveOutKey(tenancyId),
    enabled: enabled && tenancyId !== "",
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/tenancies/{tenancy_id}/move-out", { params: { path: { tenancy_id: tenancyId } } })),
  });
}

/** A notice, a renewal or an archive changes the tenancy, its lists and its move-out. */
export function useRefreshTenancy(tenancyId: string) {
  const queryClient = useQueryClient();
  return async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["tenancy", tenancyId] }),
      queryClient.invalidateQueries({ queryKey: ["tenancies"] }),
    ]);
  };
}

export function useRenewalSettings(enabled = true) {
  return useQuery({
    queryKey: RENEWAL_SETTINGS_KEY,
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/renewal-settings")),
  });
}
```

Check the tenancy detail's query key in `pages/tenancies/queries.ts` (`useTenancyQuery`): if it is not `["tenancy", id]`, use its real key in `useRefreshTenancy` and keep `moveOutKey` under it.

Create `frontend/src/pages/move-out/labels.ts`:

```ts
/** Spec 9, D8: what is happening at the end of the term. Never a judgement. */
export const RENEWAL_STATE_TEXT: Record<string, string> = {
  not_fixed_term: "Periodic tenancy: no fixed end date.",
  none: "Nothing recorded yet for the end of the fixed term.",
  continuing: "The fixed term has passed and the tenancy continues.",
  in_progress: "A renewal has been started.",
  ending: "This tenancy has a last day.",
  renewed: "This tenancy was renewed.",
  ended: "This tenancy has ended.",
};

export const GIVEN_BY_LABELS: Record<string, string> = {
  tenant: "The tenant",
  landlord: "The landlord",
  agency: "The agency",
};

/** A self-managed workspace has no agency to give notice (spec D9). */
export function givenByOptions(selfManaged: boolean) {
  return [
    { value: "", label: "Choose who gave notice" },
    ...Object.entries(GIVEN_BY_LABELS)
      .filter(([value]) => !(selfManaged && value === "agency"))
      .map(([value, label]) => ({ value, label })),
  ];
}

export const DEPOSIT_RESPONSE_LABELS: Record<string, string> = {
  not_recorded: "Not recorded",
  agreed: "Agreed",
  disputed: "Disputed",
};

export const DEDUCTION_CATEGORY_LABELS: Record<string, string> = {
  cleaning: "Cleaning",
  damage: "Damage",
  rent: "Rent",
  missing_items: "Missing items",
  other: "Other",
};

export const READ_ONLY_TEXT = "This tenancy is archived. It can be read but not changed.";
export const NO_MONEY_MOVES = "This is a record only. The platform does not hold or move money.";
export const MAX_NOTE = 500;
export const MAX_KEYS_NOTE = 200;
export const MAX_METER_READINGS = 500;
export const MAX_ADDRESS = 500;
export const MAX_DESCRIPTION = 200;
```

Edit `frontend/src/lib/labels.ts`:

Find:

```ts
  created_in_error: "Created in error",
  other: "Other",
};
```

Replace with:

```ts
  created_in_error: "Created in error",
  other: "Other",
  renewed: "Renewed",
};

/** The reasons a person may choose in the end form: `renewed` is set only by a renewal. */
export const END_FORM_REASONS: Record<string, string> = Object.fromEntries(
  Object.entries(END_REASON_LABELS).filter(([value]) => value !== "renewed"),
);
```

Edit `frontend/src/pages/tenancies/ActiveManagement.tsx`: replace `import { END_REASON_LABELS, toOptions } from "@/lib/labels";` with `import { END_FORM_REASONS, toOptions } from "@/lib/labels";` and `...toOptions(END_REASON_LABELS)` with `...toOptions(END_FORM_REASONS)`.

Edit `frontend/src/pages/tenancies/TenancyDetail.tsx`:

Find:

```tsx
      <StatusBadge status={t.status} />
```

Replace with:

```tsx
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={t.status} />
        {t.archived_at && <Badge tone="grey">Archived</Badge>}
      </div>
      {t.archived_at && <p className="text-sm text-body">{READ_ONLY_TEXT}</p>}
```

Find:

```tsx
import { termText, useTenancyQuery } from "./queries";
```

Replace with:

```tsx
import { READ_ONLY_TEXT } from "../move-out/labels";
import { termText, useTenancyQuery } from "./queries";
```

(`Badge` is already imported from `@/ui`; check the tone name `grey` against `ui/Badge.tsx` and use its neutral tone.)

Edit `frontend/src/pages/tenancies/TenanciesList.tsx`:

Find:

```tsx
function TenanciesListBody() {
  const list = useCursorList<TenancyListItem>(["tenancies", "all"], async (cursor) =>
    unwrap(await api.GET("/api/v1/tenancies", { params: { query: { cursor: cursor ?? undefined, limit: 25 } } })),
  );
  return (
    <div className="space-y-4">
      <PageHeader title="Tenancies" />
```

Replace with:

```tsx
const SHOW_OPTIONS = [
  { value: "current", label: "Current and recently ended" },
  { value: "archived", label: "Archived" },
];

function TenanciesListBody() {
  const [show, setShow] = useState("current");
  const archived = show === "archived";
  const list = useCursorList<TenancyListItem>(["tenancies", "all", { archived }], async (cursor) =>
    unwrap(await api.GET("/api/v1/tenancies", { params: { query: { cursor: cursor ?? undefined, limit: 25, archived } } })),
  );
  return (
    <div className="space-y-4">
      <PageHeader title="Tenancies" />
      <SelectField label="Show" name="show" value={show} onChange={setShow} options={SHOW_OPTIONS} />
```

Find:

```tsx
                  badge={<StatusBadge status={t.status} />}
```

Replace with:

```tsx
                  badge={t.archived ? <Badge tone="grey">Archived</Badge> : <StatusBadge status={t.status} />}
```

Add `import { useState } from "react";` at the top and `Badge, SelectField` to the `@/ui` import.

Edit `frontend/src/pages/notifications/labels.ts`:

Find:

```ts
  { key: "rent", label: "Rent", hint: "Reminders before and after rent is due" },
] as const;
```

Replace with:

```ts
  { key: "rent", label: "Rent", hint: "Reminders before and after rent is due" },
  { key: "tenancy", label: "Tenancy renewals and move-out", hint: "Fixed terms ending soon, notices and deposit returns" },
] as const;
```

Find:

```ts
  "rent.arrears": "Late rent",
};
```

Replace with:

```ts
  "rent.arrears": "Late rent",
  "tenancy.renewal_due": "Fixed term ending soon",
  "tenancy.renewal_due_tenant": "Your fixed term ends soon",
  "tenancy.notice_recorded": "Notice recorded",
  "tenancy.notice_withdrawn": "Notice withdrawn",
  "tenancy.deposit_returned": "Deposit return recorded",
};
```

- [ ] **Step 4: Run the tests and the gate**

Run: `npx vitest run src/pages/move-out src/pages/tenancies src/pages/notifications`
Expected: PASS. Then the frontend gate (overview).

- [ ] **Step 5: Commit**

```bash
git add frontend/src
git commit -m "feat(web): archived state, list filter, renewed end reason and tenancy notification labels" --trailer "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task F-2: The Renewal card and the reminder settings

The card sits on the tenancy page for the managing side (`tenancies.manage`) on active tenancies and on tenancies ended by a renewal. It states the renewal state in plain words, links the renewal or the renewed tenancy, and offers "Start a renewal" when `can_renew`. The dialog asks for the new start, end, rent and frequency (prefilled: start the day after the current end, same rent) and opens the new draft. The reminder settings card sits on the Tenancies list page for `move_out.manage`.

**Files:**

- Create: `frontend/src/pages/move-out/RenewalCard.tsx`
- Create: `frontend/src/pages/move-out/RenewalSettings.tsx`
- Modify: `frontend/src/pages/tenancies/TenancyDetail.tsx`
- Modify: `frontend/src/pages/tenancies/TenanciesList.tsx`
- Create: `frontend/src/pages/move-out/renewal.test.tsx`

**Interfaces:**

- Consumes: F-1 queries and labels; `RentFrequency` labels (`RENT_FREQUENCY_LABELS` in `lib/labels.ts`); `poundsToPence`, `penceToPounds`, `formatDate`; `useNavigate`.
- Produces: `RenewalCard({ tenancy })`, `RenewalSettingsCard()`, `nextDay(isoDate)`.

- [ ] **Step 1: Write the failing tests**

Create `frontend/src/pages/move-out/renewal.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, tenancyFixture, TENANCY_LIST } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(tenancy = tenancyFixture()) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff"))),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancy)),
  );
}

test("the managing side starts a renewal and lands on the new draft", async () => {
  signIn();
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.post("*/api/v1/tenancies/t-riverside/renewal", async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(tenancyFixture({ id: "t-next", status: "draft", renews_tenancy_id: "t-riverside", start_date: "2027-12-01" }), { status: 201 });
    }),
    http.get("*/api/v1/tenancies/t-next", () => HttpResponse.json(tenancyFixture({ id: "t-next", status: "draft", renews_tenancy_id: "t-riverside" }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const card = within(await screen.findByRole("region", { name: "Renewal" }));
  expect(card.getByText("Nothing recorded yet for the end of the fixed term.")).toBeInTheDocument();
  await userEvent.click(card.getByRole("button", { name: "Start a renewal" }));
  const dialog = screen.getByRole("dialog", { name: "Start a renewal" });
  expect(within(dialog).getByLabelText("New start date")).toHaveValue("2027-12-01");
  expect(within(dialog).getByLabelText("Rent (£)")).toHaveValue("1850.00");
  await userEvent.clear(within(dialog).getByLabelText("Rent (£)"));
  await userEvent.type(within(dialog).getByLabelText("Rent (£)"), "1900");
  await userEvent.click(within(dialog).getByRole("button", { name: "Create the renewal draft" }));
  expect(await screen.findByText("Renews an earlier tenancy")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({ start_date: "2027-12-01", rent_pence: 190000, rent_frequency: "monthly" });
});

test("a renewal in progress links the draft and cannot be started twice", async () => {
  signIn(tenancyFixture({ renewal_state: "in_progress", renewal_tenancy_id: "t-next", can_renew: false }));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const card = within(await screen.findByRole("region", { name: "Renewal" }));
  expect(card.getByText("A renewal has been started.")).toBeInTheDocument();
  expect(card.getByRole("link", { name: "Open the renewal" })).toHaveAttribute("href", "/tenancies/t-next");
  expect(card.queryByRole("button", { name: "Start a renewal" })).not.toBeInTheDocument();
});

test("the reminder settings save the lead time and check the range", async () => {
  signIn();
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.put("*/api/v1/renewal-settings", async ({ request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      sent.push(body);
      return HttpResponse.json({ ...body, updated_at: "2027-03-10T10:00:00Z" });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies" });
  const card = within(await screen.findByRole("region", { name: "Renewal reminders" }));
  const days = await card.findByLabelText("Days before the fixed term ends");
  await userEvent.clear(days);
  await userEvent.type(days, "200");
  await userEvent.click(card.getByRole("button", { name: "Save" }));
  expect(card.getByText("Choose between 14 and 180 days")).toBeInTheDocument();
  expect(sent).toHaveLength(0);
  await userEvent.clear(days);
  await userEvent.type(days, "90");
  await userEvent.click(card.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Renewal reminders saved")).toBeInTheDocument();
  expect(sent[0]).toEqual({ enabled: true, lead_days: 90 });
});
```

- [ ] **Step 2: Run them and see them fail**

Run: `npx vitest run src/pages/move-out/renewal.test.tsx`
Expected: FAIL (no Renewal card).

- [ ] **Step 3: Write the code**

Create `frontend/src/pages/move-out/RenewalCard.tsx`:

```tsx
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { formatDate, penceToPounds, poundsToPence } from "@/lib/format";
import { RENT_FREQUENCY_LABELS, toOptions } from "@/lib/labels";
import { Button, Card, DateField, Dialog, FormError, SelectField, TextField, useToast } from "@/ui";
import { AMOUNT_MESSAGE, MAX_AMOUNT_PENCE } from "../rent/labels";
import { RENEWAL_STATE_TEXT } from "./labels";
import { useRefreshTenancy } from "./queries";

type Tenancy = components["schemas"]["TenancyOut"];
type Problems = Record<string, string | undefined>;

export function nextDay(iso: string): string {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + 1);
  return d.toISOString().slice(0, 10);
}

function addYear(iso: string): string {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCFullYear(d.getUTCFullYear() + 1);
  d.setUTCDate(d.getUTCDate() - 1);
  return d.toISOString().slice(0, 10);
}

function RenewalDialog({ tenancy, onClose }: { tenancy: Tenancy; onClose: () => void }) {
  const firstDay = nextDay(tenancy.ended_on ?? tenancy.end_date ?? tenancy.start_date);
  const [start, setStart] = useState(firstDay);
  const [end, setEnd] = useState(addYear(firstDay));
  const [rent, setRent] = useState(penceToPounds(tenancy.rent_pence));
  const [frequency, setFrequency] = useState<string>(tenancy.rent_frequency);
  const [problems, setProblems] = useState<Problems>({});
  const refresh = useRefreshTenancy(tenancy.id);
  const navigate = useNavigate();
  const toast = useToast();
  const create = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/tenancies/{tenancy_id}/renewal", {
          params: { path: { tenancy_id: tenancy.id } },
          body: {
            start_date: start,
            end_date: end || null,
            rent_pence: poundsToPence(rent) ?? 0,
            rent_frequency: frequency as Tenancy["rent_frequency"],
          },
        }),
      ),
    onSuccess: async (draft) => {
      await refresh();
      toast.show("Renewal draft created");
      navigate(`/tenancies/${draft.id}`);
    },
  });
  const server = fieldErrors(create.error);
  const shown = (field: string) => problems[field] ?? server[field];
  return (
    <Dialog open title="Start a renewal" onClose={create.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const pence = poundsToPence(rent);
          const next: Problems = {
            start_date: !start
              ? "Enter the new start date"
              : start <= tenancy.start_date
                ? "The renewal must start after the current tenancy started"
                : undefined,
            end_date: end && end < start ? "The end date cannot be before the start date" : undefined,
            rent_pence: pence === null || pence < 1 || pence > MAX_AMOUNT_PENCE ? AMOUNT_MESSAGE : undefined,
          };
          setProblems(next);
          if (Object.values(next).every((v) => v === undefined)) create.mutate();
        }}
      >
        <p className="text-sm text-body">
          The renewal is a new draft tenancy with the same tenants. It needs its own agreement before it can start. When it starts, this tenancy ends the day before.
        </p>
        <DateField label="New start date" name="start_date" value={start} onChange={setStart} required error={shown("start_date")} />
        <DateField label="New end date (optional)" name="end_date" value={end} onChange={setEnd} min={start || undefined} hint="Leave empty for a periodic tenancy" error={shown("end_date")} />
        <TextField label="Rent (£)" name="rent_pence" value={rent} onChange={setRent} inputMode="decimal" required error={shown("rent_pence")} />
        <SelectField label="Rent frequency" name="rent_frequency" value={frequency} onChange={setFrequency} options={toOptions(RENT_FREQUENCY_LABELS)} required />
        <FormError error={Object.keys(server).length ? null : create.error} fallback="Could not create the renewal" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" disabled={create.isPending} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={create.isPending}>
            Create the renewal draft
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function RenewalCard({ tenancy }: { tenancy: Tenancy }) {
  const [open, setOpen] = useState(false);
  const fixedEnd = tenancy.end_date ? `Fixed term ends ${formatDate(tenancy.end_date)}.` : null;
  return (
    <Card title="Renewal">
      <div className="space-y-3">
        <p className="text-sm text-body">{RENEWAL_STATE_TEXT[tenancy.renewal_state]}</p>
        {fixedEnd && tenancy.renewal_state === "none" && <p className="text-sm text-body">{fixedEnd}</p>}
        {tenancy.renewal_tenancy_id && (
          <Link className="text-sm underline" to={`/tenancies/${tenancy.renewal_tenancy_id}`}>
            Open the renewal
          </Link>
        )}
        {tenancy.can_renew && <Button onClick={() => setOpen(true)}>Start a renewal</Button>}
        {open && <RenewalDialog tenancy={tenancy} onClose={() => setOpen(false)} />}
      </div>
    </Card>
  );
}
```

Check `RENT_FREQUENCY_LABELS` and `toOptions` names in `lib/labels.ts` (the tenancy form uses them); use the built names.

Create `frontend/src/pages/move-out/RenewalSettings.tsx`:

```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { errorText, fieldErrors, unwrap } from "@/api/errors";
import { Button, Card, CheckboxField, FormError, Spinner, TextField, useToast } from "@/ui";
import { RENEWAL_SETTINGS_KEY, useRenewalSettings, type RenewalSettings } from "./queries";

const RANGE = "Choose between 14 and 180 days";

function SettingsForm({ settings }: { settings: RenewalSettings }) {
  const [enabled, setEnabled] = useState(settings.enabled);
  const [days, setDays] = useState(String(settings.lead_days));
  const [problem, setProblem] = useState<string | undefined>();
  const queryClient = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(await api.PUT("/api/v1/renewal-settings", { body: { enabled, lead_days: Number(days.trim()) } })),
    onSuccess: (saved) => {
      queryClient.setQueryData(RENEWAL_SETTINGS_KEY, saved);
      toast.show("Renewal reminders saved");
    },
  });
  const server = fieldErrors(save.error);
  return (
    <form
      noValidate
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        const value = /^\d{1,3}$/.test(days.trim()) ? Number(days.trim()) : null;
        const next = value === null || value < 14 || value > 180 ? RANGE : undefined;
        setProblem(next);
        if (!next) save.mutate();
      }}
    >
      <p className="text-sm text-body">
        Before a fixed term ends, the managing side, the landlords and the tenants get one reminder in the app and by email. No reminder is sent once a renewal is started or a last day is recorded.
      </p>
      <CheckboxField label="Send renewal reminders" name="enabled" checked={enabled} onChange={setEnabled} />
      <TextField label="Days before the fixed term ends" name="lead_days" value={days} onChange={setDays} inputMode="numeric" error={problem ?? server.lead_days} />
      <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not save the renewal reminders" />
      <Button type="submit" loading={save.isPending}>
        Save
      </Button>
    </form>
  );
}

export function RenewalSettingsCard() {
  const query = useRenewalSettings();
  return (
    <Card title="Renewal reminders">
      {query.isPending ? (
        <Spinner />
      ) : query.isError || !query.data ? (
        <div className="space-y-2">
          <p className="text-sm text-body">{errorText(query.error, "Couldn't load the renewal reminders.")}</p>
          <Button variant="secondary" onClick={() => void query.refetch()}>
            Retry
          </Button>
        </div>
      ) : (
        <SettingsForm settings={query.data} />
      )}
    </Card>
  );
}
```

Check `CheckboxField`'s props against `ui/` (ReminderSettings.tsx uses it); use the built prop names.

Edit `frontend/src/pages/tenancies/TenancyDetail.tsx`:

Find:

```tsx
        {can("rent.view") && (t.status === "active" || t.status === "ended") && <TenancyDepositCard tenancyId={t.id} />}
      </div>
```

Replace with:

```tsx
        {can("rent.view") && (t.status === "active" || t.status === "ended") && <TenancyDepositCard tenancyId={t.id} />}
        {can("tenancies.manage") && (t.status === "active" || t.end_reason === "renewed") && <RenewalCard tenancy={t} />}
      </div>
      {t.renews_tenancy_id && (
        <p className="text-sm text-body">
          Renews an earlier tenancy.{" "}
          <Link className="underline" to={`/tenancies/${t.renews_tenancy_id}`}>
            Open it
          </Link>
        </p>
      )}
```

and add `import { RenewalCard } from "../move-out/RenewalCard";` (`Link` is already imported).

Edit `frontend/src/pages/tenancies/TenanciesList.tsx`:

Find:

```tsx
      <SelectField label="Show" name="show" value={show} onChange={setShow} options={SHOW_OPTIONS} />
```

Replace with:

```tsx
      {can("move_out.manage") && <RenewalSettingsCard />}
      <SelectField label="Show" name="show" value={show} onChange={setShow} options={SHOW_OPTIONS} />
```

with `const { can } = useAuth();` as the first line of `TenanciesListBody` and `import { RenewalSettingsCard } from "../move-out/RenewalSettings";`.

- [ ] **Step 4: Run the tests and the gate**

Run: `npx vitest run src/pages/move-out src/pages/tenancies`
Expected: PASS. Then the frontend gate.

- [ ] **Step 5: Commit**

```bash
git add frontend/src
git commit -m "feat(web): renewal card with start-a-renewal, renewal reminder settings" --trailer "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task F-3: The Move-out card - notice, dated items, forwarding address, check-out, archive

The card sits on the tenancy page (`move_out.view`, active or ended tenancies) and on My tenancy. It shows the notice (who, given on, last day, note) or "No notice recorded"; the managing side records and withdraws it. Once a last day exists it lists the dated items: move-out date, keys returned (date and note), final meter readings (date and readings), forwarding address (managing side and tenants only, with "Kept until" date), the check-out inspection (link; "not shared with tenants yet" when so) and a note. "Not recorded" stands for every empty item. The managing side archives an ended tenancy after a confirmation.

**Files:**

- Create: `frontend/src/pages/move-out/MoveOutCard.tsx`
- Create: `frontend/src/pages/move-out/NoticeDialogs.tsx`
- Create: `frontend/src/pages/move-out/MoveOutDialogs.tsx`
- Modify: `frontend/src/pages/tenancies/TenancyDetail.tsx`
- Modify: `frontend/src/pages/tenancies/MyTenancy.tsx`
- Modify: `frontend/src/pages/tenancies/queries.ts`
- Create: `frontend/src/pages/move-out/move-out.test.tsx`

**Interfaces:**

- Consumes: F-1 queries and labels; `useSelfManaged`; `formatDate`, `formatDateTime`.
- Produces: `MoveOutCard({ tenancyId })`, `RecordNoticeDialog`, `WithdrawNoticeDialog`, `MoveOutDetailsDialog`, `ForwardingDialog`, `ArchiveDialog`; `useMyTenancies()` (active, and ended not archived) replacing `useMyActiveTenancies` on My tenancy.

- [ ] **Step 1: Write the failing tests**

Create `frontend/src/pages/move-out/move-out.test.tsx`:

```tsx
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, moveOutFixture, tenancyFixture, TENANCY_LIST, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const URL = "*/api/v1/tenancies/t-riverside";

function signIn(role: Role, tenancy = tenancyFixture()) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get(URL, () => HttpResponse.json(tenancy)),
  );
}

async function card() {
  const region = await screen.findByRole("region", { name: "Move-out" });
  await waitFor(() => expect(within(region).queryByText("Loading")).not.toBeInTheDocument());
  return within(region);
}

const ENDING = moveOutFixture({
  last_day: "2027-04-09",
  end_reason: "notice_given",
  open: true,
  notice: { id: "n1", given_by: "tenant", given_on: "2027-03-10", last_day: "2027-04-09", note: "Moving abroad", recorded_by: "Emma Clarke", recorded_at: "2027-03-10T10:00:00Z" },
  forwarding: { address: "", given_on: null, kept_until: "2028-04-08", blanked: false },
  can_edit: true,
  can_give_address: true,
  can_record_notice: false,
  can_withdraw_notice: true,
});

test("the managing side records a notice and the form checks it first", async () => {
  signIn("agency_staff");
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.post(`${URL}/notice`, async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(ENDING, { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const c = await card();
  expect(c.getByText("No notice recorded")).toBeInTheDocument();
  await userEvent.click(c.getByRole("button", { name: "Record a notice" }));
  const dialog = screen.getByRole("dialog", { name: "Record a notice" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(within(dialog).getByText("Choose who gave notice", { selector: "p" })).toBeInTheDocument();
  expect(sent).toHaveLength(0);
  await userEvent.selectOptions(within(dialog).getByLabelText("Given by"), "tenant");
  await userEvent.type(within(dialog).getByLabelText("Last day"), "2027-04-09");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Notice recorded")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({ given_by: "tenant", given_on: "2027-03-10", last_day: "2027-04-09" });
  expect(screen.getByText(/The app does not check whether a notice meets any requirement/)).toBeInTheDocument();
});

test("dated items show Not recorded and the managing side saves them", async () => {
  signIn("agency_staff");
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.get(`${URL}/move-out`, () => HttpResponse.json(ENDING)),
    http.put(`${URL}/move-out`, async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json({ ...ENDING, keys_returned_on: "2027-03-10", keys_note: "Two sets" });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const c = await card();
  expect(c.getAllByText("Not recorded").length).toBeGreaterThan(2);
  expect(c.queryByText(/compliant/i)).not.toBeInTheDocument();
  await userEvent.click(c.getByRole("button", { name: "Edit move-out details" }));
  const dialog = screen.getByRole("dialog", { name: "Move-out details" });
  await userEvent.type(within(dialog).getByLabelText("Keys returned on"), "2027-03-10");
  await userEvent.type(within(dialog).getByLabelText("Keys note (optional)"), "Two sets");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Move-out details saved")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({ keys_returned_on: "2027-03-10", keys_note: "Two sets", deposit_response: "not_recorded" });
});

test("a tenant gives a forwarding address on My tenancy; a landlord never sees the address row", async () => {
  signIn("tenant");
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.get(`${URL}/move-out`, () => HttpResponse.json({ ...ENDING, can_edit: false, can_withdraw_notice: false })),
    http.put(`${URL}/move-out/forwarding-address`, async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json({ ...ENDING, forwarding: { address: "9 Harbour Road", given_on: "2027-03-10", kept_until: "2028-04-08", blanked: false } });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  const c = await card();
  expect(c.queryByRole("button", { name: "Edit move-out details" })).not.toBeInTheDocument();
  await userEvent.click(c.getByRole("button", { name: "Give a forwarding address" }));
  const dialog = screen.getByRole("dialog", { name: "Forwarding address" });
  expect(within(dialog).getByText(/kept until 8 Apr 2028/i)).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText("Address"), "9 Harbour Road");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Forwarding address saved")).toBeInTheDocument();
  expect(sent[0]).toEqual({ address: "9 Harbour Road" });
});

test("the landlord reads the notice without the forwarding address", async () => {
  signIn("landlord", tenancyFixture({ can_manage: false, can_renew: false }));
  server.use(http.get(`${URL}/move-out`, () => HttpResponse.json({ ...ENDING, forwarding: null, can_edit: false, can_give_address: false, can_withdraw_notice: false })));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const c = await card();
  expect(c.getByText("Moving abroad")).toBeInTheDocument();
  expect(c.queryByText("Forwarding address")).not.toBeInTheDocument();
});

test("the check-out inspection is linked and an unshared report is flagged", async () => {
  signIn("agency_staff");
  server.use(
    http.get(`${URL}/move-out`, () =>
      HttpResponse.json({ ...ENDING, check_out: { inspection_id: "i-9", reference: "INS-0009", status: "completed", planned_on: "2027-04-08", completed_at: "2027-04-08T15:00:00Z", shared_with_tenants: false } }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const c = await card();
  expect(c.getByRole("link", { name: "INS-0009" })).toHaveAttribute("href", "/inspections/i-9");
  expect(c.getByText("Report not shared with tenants yet")).toBeInTheDocument();
});

test("the managing side archives an ended tenancy after confirming", async () => {
  signIn("agency_staff", tenancyFixture({ status: "ended", ended_on: "2026-11-30", end_reason: "notice_given", renewal_state: "ended", can_archive: true, can_renew: false }));
  let archived = false;
  server.use(
    http.get(`${URL}/move-out`, () => HttpResponse.json({ ...ENDING, tenancy_status: "ended", can_archive: true, can_withdraw_notice: false })),
    http.post(`${URL}/archive`, () => {
      archived = true;
      return HttpResponse.json(tenancyFixture({ status: "ended", archived_at: "2027-03-10T10:00:00Z" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const c = await card();
  await userEvent.click(c.getByRole("button", { name: "Archive" }));
  const dialog = screen.getByRole("dialog", { name: "Archive this tenancy?" });
  expect(within(dialog).getByText(/Tenants with no other current tenancy here lose access/)).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Archive" }));
  expect(await screen.findByText("Tenancy archived")).toBeInTheDocument();
  expect(archived).toBe(true);
});
```

The default `meFixture` date in tests is 2027-03-10 (the 6c tests rely on it); the `today` field of the fixture says the same.

- [ ] **Step 2: Run them and see them fail**

Run: `npx vitest run src/pages/move-out/move-out.test.tsx`
Expected: FAIL (no Move-out card).

- [ ] **Step 3: Write the dialogs**

Create `frontend/src/pages/move-out/NoticeDialogs.tsx`:

```tsx
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { useSelfManaged } from "@/auth/workspace";
import { Button, DateField, Dialog, FormError, SelectField, TextArea, useToast } from "@/ui";
import { MAX_NOTE, givenByOptions } from "./labels";
import { useRefreshTenancy, type MoveOut } from "./queries";

type Problems = Record<string, string | undefined>;

export function RecordNoticeDialog({ moveOut, onClose }: { moveOut: MoveOut; onClose: () => void }) {
  const selfManaged = useSelfManaged();
  const [givenBy, setGivenBy] = useState("");
  const [givenOn, setGivenOn] = useState(moveOut.today);
  const [lastDay, setLastDay] = useState("");
  const [note, setNote] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  const refresh = useRefreshTenancy(moveOut.tenancy_id);
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/tenancies/{tenancy_id}/notice", {
          params: { path: { tenancy_id: moveOut.tenancy_id } },
          body: { given_by: givenBy, given_on: givenOn, last_day: lastDay, note: note.trim() },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Notice recorded");
      onClose();
    },
  });
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  return (
    <Dialog open title="Record a notice" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const next: Problems = {
            given_by: givenBy ? undefined : "Choose who gave notice",
            given_on: !givenOn ? "Enter the date the notice was given" : givenOn > moveOut.today ? "A notice cannot be dated in the future" : undefined,
            last_day: !lastDay ? "Enter the last day the notice gives" : givenOn && lastDay < givenOn ? "The last day cannot be before the notice was given" : undefined,
            note: note.trim().length > MAX_NOTE ? "Enter up to 500 characters" : undefined,
          };
          setProblems(next);
          if (Object.values(next).every((v) => v === undefined)) save.mutate();
        }}
      >
        <p className="text-sm text-body">
          The last day becomes the tenancy's end date. The app does not check whether a notice meets any requirement. The notice period on this tenancy is {moveOut.notice_period_days} days.
        </p>
        <SelectField label="Given by" name="given_by" value={givenBy} onChange={setGivenBy} options={givenByOptions(selfManaged)} required error={shown("given_by")} />
        <DateField label="Given on" name="given_on" value={givenOn} onChange={setGivenOn} max={moveOut.today} required error={shown("given_on")} />
        <DateField label="Last day" name="last_day" value={lastDay} onChange={setLastDay} min={givenOn || undefined} required error={shown("last_day")} />
        <TextArea label="Note (optional)" name="note" value={note} onChange={setNote} maxLength={MAX_NOTE} rows={3} hint="Tenants and landlords who can see this tenancy can read the note." error={shown("note")} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not record the notice" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" disabled={save.isPending} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={save.isPending}>
            Save
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function WithdrawNoticeDialog({ moveOut, onClose }: { moveOut: MoveOut; onClose: () => void }) {
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<string | undefined>();
  const refresh = useRefreshTenancy(moveOut.tenancy_id);
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/tenancies/{tenancy_id}/notice/withdraw", {
          params: { path: { tenancy_id: moveOut.tenancy_id } },
          body: { reason: reason.trim() },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Notice withdrawn");
      onClose();
    },
  });
  const server = fieldErrors(save.error);
  return (
    <Dialog open title="Withdraw the notice" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const next = !reason.trim() ? "Give a reason" : reason.trim().length > MAX_NOTE ? "Enter up to 500 characters" : undefined;
          setProblem(next);
          if (!next) save.mutate();
        }}
      >
        <p className="text-sm text-body">The end date this notice set is removed. The notice stays in the history.</p>
        <TextArea label="Reason" name="reason" value={reason} onChange={setReason} maxLength={MAX_NOTE} rows={3} required error={problem ?? server.reason} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not withdraw the notice" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" disabled={save.isPending} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={save.isPending}>
            Withdraw
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
```

Create `frontend/src/pages/move-out/MoveOutDialogs.tsx`:

```tsx
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { formatDate } from "@/lib/format";
import { toOptions } from "@/lib/labels";
import { Button, DateField, Dialog, FormError, SelectField, TextArea, TextField, useToast } from "@/ui";
import { DEPOSIT_RESPONSE_LABELS, MAX_ADDRESS, MAX_KEYS_NOTE, MAX_METER_READINGS, MAX_NOTE } from "./labels";
import { useRefreshTenancy, type MoveOut } from "./queries";

type Problems = Record<string, string | undefined>;
type Response = components["schemas"]["MoveOutIn"]["deposit_response"];

function Actions({ pending, onClose, label = "Save" }: { pending: boolean; onClose: () => void; label?: string }) {
  return (
    <div className="flex justify-end gap-2">
      <Button type="button" variant="secondary" disabled={pending} onClick={onClose}>
        Cancel
      </Button>
      <Button type="submit" loading={pending}>
        {label}
      </Button>
    </div>
  );
}

export function MoveOutDetailsDialog({ moveOut, onClose }: { moveOut: MoveOut; onClose: () => void }) {
  const [moveOutOn, setMoveOutOn] = useState(moveOut.move_out_on ?? "");
  const [keysOn, setKeysOn] = useState(moveOut.keys_returned_on ?? "");
  const [keysNote, setKeysNote] = useState(moveOut.keys_note);
  const [metersOn, setMetersOn] = useState(moveOut.meters_read_on ?? "");
  const [readings, setReadings] = useState(moveOut.meter_readings);
  const [response, setResponse] = useState<Response>(moveOut.deposit?.response ?? "not_recorded");
  const [returnedOn, setReturnedOn] = useState(moveOut.deposit?.returned_on ?? "");
  const [note, setNote] = useState(moveOut.note);
  const [problems, setProblems] = useState<Problems>({});
  const refresh = useRefreshTenancy(moveOut.tenancy_id);
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.PUT("/api/v1/tenancies/{tenancy_id}/move-out", {
          params: { path: { tenancy_id: moveOut.tenancy_id } },
          body: {
            move_out_on: moveOutOn || null,
            keys_returned_on: keysOn || null,
            keys_note: keysNote.trim(),
            meters_read_on: metersOn || null,
            meter_readings: readings.trim(),
            deposit_response: response,
            deposit_returned_on: returnedOn || null,
            note: note.trim(),
          },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Move-out details saved");
      onClose();
    },
  });
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  const future = (value: string) => (value && value > moveOut.today ? "A date cannot be in the future" : undefined);
  return (
    <Dialog open title="Move-out details" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const next: Problems = {
            keys_returned_on: future(keysOn),
            keys_note: keysNote.trim().length > MAX_KEYS_NOTE ? "Enter up to 200 characters" : undefined,
            meters_read_on: future(metersOn),
            meter_readings: readings.trim().length > MAX_METER_READINGS ? "Enter up to 500 characters" : undefined,
            deposit_returned_on: future(returnedOn) ?? (returnedOn && !moveOut.deposit?.recorded ? "Record the deposit first" : undefined),
            note: note.trim().length > MAX_NOTE ? "Enter up to 500 characters" : undefined,
          };
          setProblems(next);
          if (Object.values(next).every((v) => v === undefined)) save.mutate();
        }}
      >
        <DateField label="Move-out date (optional)" name="move_out_on" value={moveOutOn} onChange={setMoveOutOn} error={shown("move_out_on")} />
        <DateField label="Keys returned on" name="keys_returned_on" value={keysOn} onChange={setKeysOn} max={moveOut.today} error={shown("keys_returned_on")} />
        <TextField label="Keys note (optional)" name="keys_note" value={keysNote} onChange={setKeysNote} maxLength={MAX_KEYS_NOTE} hint="For example how many sets came back" error={shown("keys_note")} />
        <DateField label="Final meter readings taken on" name="meters_read_on" value={metersOn} onChange={setMetersOn} max={moveOut.today} error={shown("meters_read_on")} />
        <TextArea label="Final meter readings (optional)" name="meter_readings" value={readings} onChange={setReadings} maxLength={MAX_METER_READINGS} rows={3} error={shown("meter_readings")} />
        <SelectField label="Tenant's response to the deposit return" name="deposit_response" value={response} onChange={(v) => setResponse(v as Response)} options={toOptions(DEPOSIT_RESPONSE_LABELS)} />
        <DateField label="Deposit returned on (optional)" name="deposit_returned_on" value={returnedOn} onChange={setReturnedOn} max={moveOut.today} hint="The date the money was paid back outside the platform. Deductions are locked once it is set." error={shown("deposit_returned_on")} />
        <TextArea label="Note (optional)" name="note" value={note} onChange={setNote} maxLength={MAX_NOTE} rows={3} hint="Tenants and landlords who can see this tenancy can read the note." error={shown("note")} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not save the move-out details" />
        <Actions pending={save.isPending} onClose={onClose} />
      </form>
    </Dialog>
  );
}

export function ForwardingDialog({ moveOut, onClose }: { moveOut: MoveOut; onClose: () => void }) {
  const [address, setAddress] = useState(moveOut.forwarding?.address ?? "");
  const [problem, setProblem] = useState<string | undefined>();
  const refresh = useRefreshTenancy(moveOut.tenancy_id);
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.PUT("/api/v1/tenancies/{tenancy_id}/move-out/forwarding-address", {
          params: { path: { tenancy_id: moveOut.tenancy_id } },
          body: { address: address.trim() },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Forwarding address saved");
      onClose();
    },
  });
  const server = fieldErrors(save.error);
  const keptUntil = moveOut.forwarding?.kept_until;
  return (
    <Dialog open title="Forwarding address" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const next = !address.trim() ? "Enter the forwarding address" : address.trim().length > MAX_ADDRESS ? "Enter up to 500 characters" : undefined;
          setProblem(next);
          if (!next) save.mutate();
        }}
      >
        <p className="text-sm text-body">
          Only the managing side and the tenants of this tenancy see it. Landlords do not.
          {keptUntil ? ` It is kept until ${formatDate(keptUntil)}, then removed.` : " It is removed a year after the tenancy's last day."}
        </p>
        <TextArea label="Address" name="address" value={address} onChange={setAddress} maxLength={MAX_ADDRESS} rows={3} required error={problem ?? server.address} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not save the forwarding address" />
        <Actions pending={save.isPending} onClose={onClose} />
      </form>
    </Dialog>
  );
}

export function ArchiveDialog({ tenancyId, onClose }: { tenancyId: string; onClose: () => void }) {
  const refresh = useRefreshTenancy(tenancyId);
  const toast = useToast();
  const archive = useMutation({
    networkMode: "always",
    mutationFn: async () => unwrap(await api.POST("/api/v1/tenancies/{tenancy_id}/archive", { params: { path: { tenancy_id: tenancyId } } })),
    onSuccess: async () => {
      await refresh();
      toast.show("Tenancy archived");
      onClose();
    },
  });
  return (
    <Dialog open title="Archive this tenancy?" onClose={archive.isPending ? () => {} : onClose}>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          archive.mutate();
        }}
      >
        <p className="text-sm text-body">
          The tenancy becomes read-only and cannot be unarchived. Tenants with no other current tenancy here lose access. Records are kept for the retention period.
        </p>
        <FormError error={archive.error} fallback="Could not archive the tenancy" />
        <Actions pending={archive.isPending} onClose={onClose} label="Archive" />
      </form>
    </Dialog>
  );
}
```

- [ ] **Step 4: Write the card and wire it**

Create `frontend/src/pages/move-out/MoveOutCard.tsx`:

```tsx
import { useState } from "react";
import { Link } from "react-router-dom";
import { errorText } from "@/api/errors";
import { formatDate, formatDateTime } from "@/lib/format";
import { Badge, Button, Card, KeyValue, Spinner } from "@/ui";
import { DepositReturnSection } from "./DepositReturn";
import { GIVEN_BY_LABELS } from "./labels";
import { ArchiveDialog, ForwardingDialog, MoveOutDetailsDialog } from "./MoveOutDialogs";
import { RecordNoticeDialog, WithdrawNoticeDialog } from "./NoticeDialogs";
import { useMoveOut, type MoveOut } from "./queries";

const NOT_RECORDED = "Not recorded";
type Open = "" | "notice" | "withdraw" | "details" | "forwarding" | "archive";

function dated(date: string | null, extra: string): string {
  if (!date) return extra || NOT_RECORDED;
  return extra ? `${formatDate(date)} · ${extra}` : formatDate(date);
}

function noticeRows(m: MoveOut) {
  const n = m.notice;
  if (!n) return [];
  return [
    { label: "Given by", value: GIVEN_BY_LABELS[n.given_by] },
    { label: "Given on", value: formatDate(n.given_on) },
    { label: "Last day", value: formatDate(n.last_day) },
    ...(n.note ? [{ label: "Note", value: <span className="whitespace-pre-wrap">{n.note}</span> }] : []),
    { label: "Recorded", value: `${n.recorded_by}, ${formatDateTime(n.recorded_at)}` },
  ];
}

function itemRows(m: MoveOut) {
  const c = m.check_out;
  return [
    { label: "Last day", value: m.last_day ? formatDate(m.last_day) : NOT_RECORDED },
    { label: "Move-out date", value: m.move_out_on ? formatDate(m.move_out_on) : NOT_RECORDED },
    { label: "Keys returned", value: dated(m.keys_returned_on, m.keys_note) },
    { label: "Final meter readings", value: <span className="whitespace-pre-wrap">{dated(m.meters_read_on, m.meter_readings)}</span> },
    ...(m.forwarding
      ? [
          {
            label: "Forwarding address",
            value: m.forwarding.address ? (
              <span className="whitespace-pre-wrap">
                {m.forwarding.address}
                {m.forwarding.kept_until ? ` (kept until ${formatDate(m.forwarding.kept_until)})` : ""}
              </span>
            ) : m.forwarding.blanked ? (
              "Removed under the retention policy"
            ) : (
              NOT_RECORDED
            ),
          },
        ]
      : []),
    {
      label: "Check-out inspection",
      value: c ? (
        <span className="flex flex-wrap items-center gap-2">
          <Link className="underline" to={`/inspections/${c.inspection_id}`}>
            {c.reference}
          </Link>
          {c.completed_at ? `completed ${formatDate(c.completed_at.slice(0, 10))}` : c.planned_on ? `planned ${formatDate(c.planned_on)}` : ""}
          {c.status === "completed" && !c.shared_with_tenants && <Badge tone="amber">Report not shared with tenants yet</Badge>}
        </span>
      ) : (
        NOT_RECORDED
      ),
    },
    ...(m.note ? [{ label: "Note", value: <span className="whitespace-pre-wrap">{m.note}</span> }] : []),
  ];
}

export function MoveOutCard({ tenancyId }: { tenancyId: string }) {
  const query = useMoveOut(tenancyId);
  const [open, setOpen] = useState<Open>("");
  const m = query.data;
  const close = () => setOpen("");
  return (
    <Card title="Move-out">
      {query.isPending ? (
        <Spinner />
      ) : query.isError || !m ? (
        <div className="space-y-2">
          <p className="text-sm text-body">{errorText(query.error, "Couldn't load the move-out record.")}</p>
          <Button variant="secondary" onClick={() => void query.refetch()}>
            Retry
          </Button>
        </div>
      ) : (
        <div className="space-y-3">
          {m.renewed ? (
            <p className="text-sm text-body">This tenancy was renewed: nobody is moving out.</p>
          ) : (
            <>
              {m.notice ? <KeyValue rows={noticeRows(m)} /> : <p className="text-sm text-body">No notice recorded</p>}
              {(m.open || m.archived) && <KeyValue rows={itemRows(m)} />}
              {m.updated_by && m.updated_at && (
                <p className="text-xs text-body">
                  Last changed by {m.updated_by}, {formatDateTime(m.updated_at)}
                </p>
              )}
              {m.deposit && <DepositReturnSection moveOut={m} />}
            </>
          )}
          <div className="flex flex-wrap gap-2">
            {m.can_record_notice && <Button onClick={() => setOpen("notice")}>Record a notice</Button>}
            {m.can_withdraw_notice && (
              <Button variant="secondary" onClick={() => setOpen("withdraw")}>
                Withdraw the notice
              </Button>
            )}
            {m.can_edit && (
              <Button variant="secondary" onClick={() => setOpen("details")}>
                Edit move-out details
              </Button>
            )}
            {m.can_give_address && (
              <Button variant="secondary" onClick={() => setOpen("forwarding")}>
                {m.forwarding?.address ? "Change the forwarding address" : "Give a forwarding address"}
              </Button>
            )}
            {m.can_archive && (
              <Button variant="secondary" onClick={() => setOpen("archive")}>
                Archive
              </Button>
            )}
          </div>
          {open === "notice" && <RecordNoticeDialog moveOut={m} onClose={close} />}
          {open === "withdraw" && <WithdrawNoticeDialog moveOut={m} onClose={close} />}
          {open === "details" && <MoveOutDetailsDialog moveOut={m} onClose={close} />}
          {open === "forwarding" && <ForwardingDialog moveOut={m} onClose={close} />}
          {open === "archive" && <ArchiveDialog tenancyId={m.tenancy_id} onClose={close} />}
        </div>
      )}
    </Card>
  );
}
```

Until F-4 adds `DepositReturn.tsx`, create it with a stub that F-4 replaces in full:

```tsx
import type { MoveOut } from "./queries";

/** Replaced in F-4. */
export function DepositReturnSection(_: { moveOut: MoveOut }) {
  return null;
}
```

Check `formatDateTime` exists in `lib/format.ts`; if the built name differs (for example `formatTimestamp`), use it.

Edit `frontend/src/pages/tenancies/TenancyDetail.tsx`:

Find:

```tsx
        {can("tenancies.manage") && (t.status === "active" || t.end_reason === "renewed") && <RenewalCard tenancy={t} />}
```

Replace with:

```tsx
        {can("tenancies.manage") && (t.status === "active" || t.end_reason === "renewed") && <RenewalCard tenancy={t} />}
        {can("move_out.view") && (t.status === "active" || t.status === "ended") && <MoveOutCard tenancyId={t.id} />}
```

with `import { MoveOutCard } from "../move-out/MoveOutCard";`.

Edit `frontend/src/pages/tenancies/queries.ts`:

Find:

```ts
export function useMyActiveTenancies() {
```

Replace with:

```ts
/** My tenancy (spec 9, D12): active tenancies first, then ended ones not yet archived. */
export function useMyTenancies() {
  return useQuery({
    queryKey: ["tenancies", { mine: true, archived: false }],
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/tenancies", { params: { query: { archived: false, limit: 25 } } }));
      const shown = page.items.filter((t) => t.status === "active" || t.status === "ended");
      const rank = (s: string) => (s === "active" ? 0 : 1);
      return shown.sort((a, b) => rank(a.status) - rank(b.status) || a.start_date.localeCompare(b.start_date));
    },
  });
}

export function useMyActiveTenancies() {
```

Edit `frontend/src/pages/tenancies/MyTenancy.tsx`: replace `useMyActiveTenancies` with `useMyTenancies` in the import and the call; in the select's options use `label: i.status === "ended" ? \`${i.property_address} (ended)\` : i.property_address`; change the empty-state title to "You don't have a current tenancy"; add `{can("move_out.view") && <MoveOutCard tenancyId={t.id} />}` beside the deposit card in its grid (the line that renders `<TenancyDepositCard`), and `import { MoveOutCard } from "../move-out/MoveOutCard";`. Check `my-tenancy.test.tsx`: tests that serve `?status=active` keep passing because the handler ignores the query; update any assertion on the old empty-state text.

- [ ] **Step 5: Run the tests and the gate**

Run: `npx vitest run src/pages/move-out src/pages/tenancies`
Expected: PASS. Then the frontend gate.

- [ ] **Step 6: Commit**

```bash
git add frontend/src
git commit -m "feat(web): move-out card with notice, dated items, forwarding address, check-out link and archive" --trailer "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task F-4: The Deposit return section - summary and deductions

Inside the Move-out card once a last day exists: deposit amount and who holds it, the deduction lines (category, description, amount, reversed ones struck through with the reason), the total, the balance, the tenant's response, the return date and, for information, rent due and not recorded as received. The managing side adds and reverses deductions until a return date is recorded. Always says: "This is a record only. The platform does not hold or move money."

**Files:**

- Replace: `frontend/src/pages/move-out/DepositReturn.tsx` (the F-3 stub)
- Create: `frontend/src/pages/move-out/deposit-return.test.tsx`

**Interfaces:**

- Consumes: `MoveOut`, `DepositReturn`, `DepositDeduction` (F-1); `newRequestKey` (`pages/rent/requestKey.ts`); `HELD_BY_LABELS` (`pages/rent/deposit.ts`); `AMOUNT_MESSAGE`, `MAX_AMOUNT_PENCE`; `formatMoney`, `poundsToPence`.
- Produces: `DepositReturnSection({ moveOut })`, `AddDeductionDialog`, `ReverseDeductionDialog`.

- [ ] **Step 1: Write the failing tests**

Create `frontend/src/pages/move-out/deposit-return.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, moveOutFixture, tenancyFixture, TENANCY_LIST, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const URL = "*/api/v1/tenancies/t-riverside";
const LINE = {
  id: "d1",
  category: "cleaning" as const,
  description: "Oven clean",
  amount_pence: 15000,
  recorded_by: "Emma Clarke",
  recorded_at: "2027-03-10T10:00:00Z",
  reversed: false,
  reversed_at: null,
  reversal_reason: "",
  can_reverse: true,
};
const DEPOSIT = {
  recorded: true,
  carried_over_to_renewal: false,
  carried_from_tenancy_id: null,
  amount_pence: 120000,
  held_by: "scheme",
  scheme_name: "Deposit Protection",
  deductions: [LINE],
  deductions_pence: 15000,
  balance_pence: 105000,
  response: "not_recorded" as const,
  returned_on: null,
  rent_unpaid_pence: 0,
  can_add_deduction: true,
};
const ENDED = moveOutFixture({ tenancy_status: "ended", last_day: "2027-03-01", open: true, can_edit: true, can_record_notice: false, deposit: DEPOSIT });

function signIn(role: Role, moveOut = ENDED) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get(URL, () => HttpResponse.json(tenancyFixture({ status: "ended", ended_on: "2027-03-01", end_reason: "notice_given", renewal_state: "ended", can_renew: false }))),
    http.get(`${URL}/move-out`, () => HttpResponse.json(moveOut)),
  );
}

async function section() {
  return within(await screen.findByRole("region", { name: "Deposit return" }));
}

test("the summary shows the deposit, the lines, the balance and says no money moves", async () => {
  signIn("agency_staff");
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const s = await section();
  expect(s.getByText("£1,200.00")).toBeInTheDocument();
  expect(s.getByText("Oven clean")).toBeInTheDocument();
  expect(s.getByText("£1,050.00")).toBeInTheDocument();
  expect(s.getByText("This is a record only. The platform does not hold or move money.")).toBeInTheDocument();
  expect(s.getByText("Tenant's response")).toBeInTheDocument();
  expect(s.getAllByText("Not recorded").length).toBeGreaterThan(0);
});

test("the managing side adds a deduction with a request key and the form checks it", async () => {
  signIn("agency_staff");
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.post(`${URL}/deposit/deductions`, async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(ENDED, { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const s = await section();
  await userEvent.click(s.getByRole("button", { name: "Add a deduction" }));
  const dialog = screen.getByRole("dialog", { name: "Add a deduction" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(within(dialog).getByText("Choose what the deduction is for", { selector: "p" })).toBeInTheDocument();
  await userEvent.selectOptions(within(dialog).getByLabelText("For"), "damage");
  await userEvent.type(within(dialog).getByLabelText("Description"), "Broken shelf");
  await userEvent.type(within(dialog).getByLabelText("Amount (£)"), "1100");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(within(dialog).getByText("Deductions cannot be more than the deposit recorded", { selector: "p" })).toBeInTheDocument();
  await userEvent.clear(within(dialog).getByLabelText("Amount (£)"));
  await userEvent.type(within(dialog).getByLabelText("Amount (£)"), "45");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Deduction recorded")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({ category: "damage", description: "Broken shelf", amount_pence: 4500 });
  expect(typeof sent[0].request_key).toBe("string");
});

test("the managing side reverses a deduction with a reason", async () => {
  signIn("agency_staff");
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.post("*/api/v1/deposit-deductions/d1/reverse", async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(ENDED);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const s = await section();
  await userEvent.click(s.getByRole("button", { name: "Reverse" }));
  const dialog = screen.getByRole("dialog", { name: "Reverse this deduction" });
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Typed twice");
  await userEvent.click(within(dialog).getByRole("button", { name: "Reverse" }));
  expect(await screen.findByText("Deduction reversed")).toBeInTheDocument();
  expect(sent[0]).toEqual({ reason: "Typed twice" });
});

test("tenants read the summary without any change buttons; a carried deposit says so", async () => {
  signIn("tenant", {
    ...ENDED,
    can_edit: false,
    deposit: { ...DEPOSIT, can_add_deduction: false, deductions: [{ ...LINE, can_reverse: false }] },
  });
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  const s = await section();
  expect(s.queryByRole("button", { name: "Add a deduction" })).not.toBeInTheDocument();
  expect(s.queryByRole("button", { name: "Reverse" })).not.toBeInTheDocument();
});

test("a deposit carried over to a renewal shows a line instead of the summary", async () => {
  signIn("agency_staff", { ...ENDED, deposit: { ...DEPOSIT, carried_over_to_renewal: true, deductions: [], can_add_deduction: false } });
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const s = await section();
  expect(s.getByText("The deposit was carried over to the renewal.")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run them and see them fail**

Run: `npx vitest run src/pages/move-out/deposit-return.test.tsx`
Expected: FAIL (the stub renders nothing).

- [ ] **Step 3: Write the section and dialogs**

Replace `frontend/src/pages/move-out/DepositReturn.tsx` with:

```tsx
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { formatDate, formatMoney, poundsToPence } from "@/lib/format";
import { toOptions } from "@/lib/labels";
import { Button, Card, Dialog, FormError, KeyValue, SelectField, TextArea, TextField, useToast } from "@/ui";
import { HELD_BY_LABELS } from "../rent/deposit";
import { AMOUNT_MESSAGE, MAX_AMOUNT_PENCE } from "../rent/labels";
import { newRequestKey } from "../rent/requestKey";
import { DEDUCTION_CATEGORY_LABELS, DEPOSIT_RESPONSE_LABELS, MAX_DESCRIPTION, MAX_NOTE, NO_MONEY_MOVES } from "./labels";
import { useRefreshTenancy, type DepositDeduction, type DepositReturn, type MoveOut } from "./queries";

type Category = components["schemas"]["DeductionIn"]["category"];
type Problems = Record<string, string | undefined>;
const ABOVE = "Deductions cannot be more than the deposit recorded";

function AddDeductionDialog({ moveOut, deposit, onClose }: { moveOut: MoveOut; deposit: DepositReturn; onClose: () => void }) {
  const [category, setCategory] = useState("");
  const [description, setDescription] = useState("");
  const [amount, setAmount] = useState("");
  const [requestKey] = useState(newRequestKey);
  const [problems, setProblems] = useState<Problems>({});
  const refresh = useRefreshTenancy(moveOut.tenancy_id);
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/tenancies/{tenancy_id}/deposit/deductions", {
          params: { path: { tenancy_id: moveOut.tenancy_id } },
          body: { request_key: requestKey, category: category as Category, description: description.trim(), amount_pence: poundsToPence(amount) },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Deduction recorded");
      onClose();
    },
  });
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  const room = (deposit.amount_pence ?? 0) - deposit.deductions_pence;
  return (
    <Dialog open title="Add a deduction" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const pence = poundsToPence(amount);
          const next: Problems = {
            category: category ? undefined : "Choose what the deduction is for",
            description: !description.trim() ? "Describe the deduction" : description.trim().length > MAX_DESCRIPTION ? "Enter up to 200 characters" : undefined,
            amount_pence: pence === null || pence < 1 || pence > MAX_AMOUNT_PENCE ? AMOUNT_MESSAGE : pence > room ? ABOVE : undefined,
          };
          setProblems(next);
          if (Object.values(next).every((v) => v === undefined)) save.mutate();
        }}
      >
        <p className="text-sm text-body">A deduction is what you propose to keep from the deposit. A rent deduction does not change the rent balance.</p>
        <SelectField label="For" name="category" value={category} onChange={setCategory} options={[{ value: "", label: "Choose what the deduction is for" }, ...toOptions(DEDUCTION_CATEGORY_LABELS)]} required error={shown("category")} />
        <TextField label="Description" name="description" value={description} onChange={setDescription} maxLength={MAX_DESCRIPTION} required error={shown("description")} />
        <TextField label="Amount (£)" name="amount_pence" value={amount} onChange={setAmount} inputMode="decimal" required hint={`Up to ${formatMoney(room)} is left`} error={shown("amount_pence")} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not record the deduction" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" disabled={save.isPending} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={save.isPending}>
            Save
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function ReverseDeductionDialog({ moveOut, line, onClose }: { moveOut: MoveOut; line: DepositDeduction; onClose: () => void }) {
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<string | undefined>();
  const refresh = useRefreshTenancy(moveOut.tenancy_id);
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/deposit-deductions/{deduction_id}/reverse", { params: { path: { deduction_id: line.id } }, body: { reason: reason.trim() } })),
    onSuccess: async () => {
      await refresh();
      toast.show("Deduction reversed");
      onClose();
    },
  });
  const server = fieldErrors(save.error);
  return (
    <Dialog open title="Reverse this deduction" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const next = !reason.trim() ? "Give a reason" : reason.trim().length > MAX_NOTE ? "Enter up to 500 characters" : undefined;
          setProblem(next);
          if (!next) save.mutate();
        }}
      >
        <p className="text-sm text-body">
          {line.description}, {formatMoney(line.amount_pence)}. The line stays in the history, struck through.
        </p>
        <TextArea label="Reason" name="reason" value={reason} onChange={setReason} maxLength={MAX_NOTE} rows={3} required error={problem ?? server.reason} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not reverse the deduction" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" disabled={save.isPending} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={save.isPending}>
            Reverse
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Lines({ moveOut, lines }: { moveOut: MoveOut; lines: DepositDeduction[] }) {
  const [reversing, setReversing] = useState<DepositDeduction | null>(null);
  if (lines.length === 0) return <p className="text-sm text-body">No deductions recorded</p>;
  return (
    <>
      <ul className="divide-y divide-surface text-sm">
        {lines.map((d) => (
          <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <span className={d.reversed ? "line-through" : undefined}>
              {DEDUCTION_CATEGORY_LABELS[d.category]}: {d.description}
            </span>
            <span className="flex items-center gap-2">
              <span className={d.reversed ? "line-through" : undefined}>{formatMoney(d.amount_pence)}</span>
              {d.can_reverse && (
                <Button variant="secondary" onClick={() => setReversing(d)}>
                  Reverse
                </Button>
              )}
            </span>
            {d.reversed && d.reversal_reason && <span className="w-full text-xs text-body">Reversed: {d.reversal_reason}</span>}
          </li>
        ))}
      </ul>
      {reversing && <ReverseDeductionDialog moveOut={moveOut} line={reversing} onClose={() => setReversing(null)} />}
    </>
  );
}

export function DepositReturnSection({ moveOut }: { moveOut: MoveOut }) {
  const [adding, setAdding] = useState(false);
  const d = moveOut.deposit;
  if (!d) return null;
  return (
    <Card title="Deposit return">
      <div className="space-y-3">
        {d.carried_over_to_renewal ? (
          <p className="text-sm text-body">The deposit was carried over to the renewal.</p>
        ) : !d.recorded ? (
          <p className="text-sm text-body">No deposit recorded</p>
        ) : (
          <>
            <KeyValue
              rows={[
                { label: "Deposit", value: formatMoney(d.amount_pence ?? 0) },
                { label: "Held by", value: d.held_by ? HELD_BY_LABELS[d.held_by] : "Not recorded" },
                ...(d.scheme_name ? [{ label: "Scheme", value: d.scheme_name }] : []),
              ]}
            />
            <Lines moveOut={moveOut} lines={d.deductions} />
            <KeyValue
              rows={[
                { label: "Deductions", value: formatMoney(d.deductions_pence) },
                { label: "Balance", value: formatMoney(d.balance_pence ?? 0) },
                { label: "Tenant's response", value: DEPOSIT_RESPONSE_LABELS[d.response] },
                { label: "Returned on", value: d.returned_on ? formatDate(d.returned_on) : "Not recorded" },
                ...(d.rent_unpaid_pence !== null ? [{ label: "Rent due and not recorded as received", value: formatMoney(d.rent_unpaid_pence) }] : []),
              ]}
            />
          </>
        )}
        <p className="text-xs text-body">{NO_MONEY_MOVES}</p>
        {d.can_add_deduction && <Button onClick={() => setAdding(true)}>Add a deduction</Button>}
        {adding && <AddDeductionDialog moveOut={moveOut} deposit={d} onClose={() => setAdding(false)} />}
      </div>
    </Card>
  );
}
```

`Card` inside `Card` renders a nested region named "Deposit return"; if the nested card looks wrong, use a `section` with `aria-labelledby` and an `h3` instead, keeping the accessible name "Deposit return" the tests use.

- [ ] **Step 4: Run the tests and the gate**

Run: `npx vitest run src/pages/move-out`
Expected: PASS. Then the frontend gate.

- [ ] **Step 5: Commit**

```bash
git add frontend/src
git commit -m "feat(web): deposit return summary with deductions in the move-out card" --trailer "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```
