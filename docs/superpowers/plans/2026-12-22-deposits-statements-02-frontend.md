# Deposits, landlord statements and exports (Sub-project 6c) Implementation Plan - Part 02: Frontend

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Deposit card on the tenancy page and My tenancy (record, edit, certificate files), the Finance page at `/finance` (landlord statements with deductions, printable) and the CSV exports.

**Architecture:** Three tasks in order F-1 to F-3, on the client types regenerated in B-7. New files are given in full; changes to existing files are **Edits** (`Find` exactly once, `Replace with`). Query keys and components follow the overview's Shared contracts (Frontend).

**Tech Stack:** See `2026-12-22-deposits-statements-00-overview.md`.

**Spec:** `docs/superpowers/specs/2026-12-21-rent-and-money-design.md`, part 6c. The overview's Global Constraints, Decisions (D1 to D25) and Shared contracts apply to every task here. Every shell that runs `npm` first runs `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"`; run commands from `frontend/`.

---

### Task F-1: The Deposit card - record, edit, files

The card sits on the tenancy page (active and ended tenancies, `rent.view`) and on My tenancy. It shows the record
or "No deposit recorded"; the managing side records and edits it in a dialog and adds certificate files. "Not
recorded as protected" appears only where the server sets `unprotected_notice` (D3); everyone else reads
"Protected on: Not recorded". The card always says "A deposit is a record only: it does not change the rent
balance." A failed load says so and offers Retry; it never reads as "No deposit recorded".

**Files:**

- Create: `frontend/src/pages/rent/deposit.ts`
- Create: `frontend/src/pages/rent/DepositCard.tsx`
- Modify: `frontend/src/pages/tenancies/TenancyDetail.tsx`
- Modify: `frontend/src/pages/tenancies/MyTenancy.tsx`
- Modify: `frontend/src/test/fixtures.ts`
- Modify: `frontend/src/test/handlers.ts`
- Create: `frontend/src/pages/rent/deposit.test.tsx`

**Interfaces:**

- Consumes: `DepositOut`, `DepositIn`, `EvidencePresignOut`, `FileOut` (generated); `EvidenceUploader`, `readyIds`,
  `blocking` (`pages/cases/EvidenceUploader.tsx`); `FileGallery` (`pages/cases/FileGallery.tsx`); `useAuth().can`,
  `useSelfManaged` (`auth/workspace.ts`); `formatDate`, `formatMoney`, `poundsToPence`, `penceToPounds`; `AMOUNT_MESSAGE`,
  `MAX_AMOUNT_PENCE`, `MAX_REFERENCE`, `MAX_NOTE` (`pages/rent/labels.ts`).
- Produces: `depositKey(tenancyId)` = `["tenancy", tenancyId, "deposit"]`, `useDeposit`, `HELD_BY_LABELS`,
  `heldByOptions(selfManaged)`, `TenancyDepositCard({ tenancyId })`; fixtures `depositFixture(overrides)`; the
  default handler for `GET /api/v1/tenancies/:tenancyId/deposit` (not recorded).

- [ ] **Step 1: Write the failing tests**

Edit `frontend/src/test/fixtures.ts` (statements permission, D7):

Find:

```ts
  "rent.view", "rent.manage",
];
```

Replace with:

```ts
  "rent.view", "rent.manage", "rent.statements",
];
```

Find:

```ts
    "inspections.view", "inspections.request", "inspections.respond",
    "rent.view",
  ],
```

Replace with:

```ts
    "inspections.view", "inspections.request", "inspections.respond",
    "rent.view", "rent.statements",
  ],
```

Append to the end of `frontend/src/test/fixtures.ts`:

```ts

export function depositFixture(overrides: Partial<Schemas["DepositOut"]> = {}): Schemas["DepositOut"] {
  return {
    tenancy_id: "t-riverside",
    tenancy_status: "active",
    recorded: true,
    purged: false,
    amount_pence: 120000,
    received_on: "2027-01-01",
    held_by: "scheme",
    scheme_name: "Deposit Protection",
    reference: "DP-0042",
    protected_on: null,
    note: "Paid with the first month",
    unprotected_notice: true,
    updated_by: "Emma Carter",
    updated_at: "2027-01-02T10:00:00Z",
    today: "2027-03-10",
    earliest_received_on: "2026-01-01",
    files: [],
    can_record: false,
    can_edit: true,
    can_add_files: true,
    ...overrides,
  };
}
```

Edit `frontend/src/test/handlers.ts`:

Find:

```ts
  http.get("*/api/v1/tenancies/:tenancyId/rent/entries", () => HttpResponse.json({ items: [], next_cursor: null })),
```

Replace with:

```ts
  http.get("*/api/v1/tenancies/:tenancyId/rent/entries", () => HttpResponse.json({ items: [], next_cursor: null })),
  // Deposits (6c): not recorded and read-only unless a test says otherwise.
  http.get("*/api/v1/tenancies/:tenancyId/deposit", ({ params }) =>
    HttpResponse.json({
      tenancy_id: params.tenancyId, tenancy_status: "active", recorded: false, purged: false, amount_pence: null,
      received_on: null, held_by: null, scheme_name: "", reference: "", protected_on: null, note: "",
      unprotected_notice: false, updated_by: null, updated_at: null, today: "2027-03-10",
      earliest_received_on: "2026-01-01", files: [], can_record: false, can_edit: false, can_add_files: false,
    }),
  ),
```

New file `frontend/src/pages/rent/deposit.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { depositFixture, evidenceFixture, meFixture, tenancyFixture, TENANCY_LIST, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

/** Signs in and serves the tenancy page and My tenancy (the active tenancy `t-riverside`). */
function signIn(role: Role) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ can_manage: role.startsWith("agency") }))),
  );
}

const DEPOSIT = "*/api/v1/tenancies/t-riverside/deposit";

async function depositCard() {
  return within(await screen.findByRole("region", { name: "Deposit" }));
}

test("the managing side records a deposit; the form checks the fields before sending", async () => {
  signIn("agency_staff");
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.get(DEPOSIT, () => HttpResponse.json(depositFixture({ recorded: false, amount_pence: null, received_on: null, held_by: null, scheme_name: "", reference: "", note: "", unprotected_notice: false, updated_by: null, updated_at: null, can_record: true, can_edit: false, can_add_files: false }))),
    http.put(DEPOSIT, async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(depositFixture());
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const card = await depositCard();
  expect(card.getByText("No deposit recorded")).toBeInTheDocument();
  expect(card.getByText("A deposit is a record only: it does not change the rent balance.")).toBeInTheDocument();
  await userEvent.click(card.getByRole("button", { name: "Record the deposit" }));
  const dialog = screen.getByRole("dialog", { name: "Record the deposit" });
  expect(within(dialog).getByLabelText("Date received")).toHaveAttribute("max", "2027-03-10");
  expect(within(dialog).getByLabelText("Date received")).toHaveAttribute("min", "2026-01-01");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(within(dialog).getByText(/Enter an amount between/)).toBeInTheDocument();
  expect(within(dialog).getByText("Choose who holds the deposit", { selector: "p" })).toBeInTheDocument();
  expect(sent).toHaveLength(0);

  await userEvent.type(within(dialog).getByLabelText("Amount (£)"), "1200");
  await userEvent.selectOptions(within(dialog).getByLabelText("Who holds it"), "scheme");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(within(dialog).getByText("Enter the scheme name", { selector: "p" })).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText("Scheme name"), "Deposit Protection");
  await userEvent.type(within(dialog).getByLabelText("Reference (optional)"), " DP-0042 ");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Deposit saved")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({ amount_pence: 120000, received_on: "2027-03-10", held_by: "scheme", scheme_name: "Deposit Protection", reference: "DP-0042", protected_on: null });
});

test("only the managing side sees Not recorded as protected; others read the record", async () => {
  signIn("agency_staff");
  server.use(http.get(DEPOSIT, () => HttpResponse.json(depositFixture())));
  const view = renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  let card = await depositCard();
  expect(card.getByText("£1,200")).toBeInTheDocument();
  expect(card.getByText("Not recorded as protected")).toBeInTheDocument();
  expect(card.getByText("DP-0042")).toBeInTheDocument();
  expect(card.getByRole("button", { name: "Edit" })).toBeInTheDocument();
  view.unmount();

  signIn("landlord");
  server.use(http.get(DEPOSIT, () => HttpResponse.json(depositFixture({ unprotected_notice: false, can_edit: false, can_add_files: false }))));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  card = await depositCard();
  expect(card.queryByText("Not recorded as protected")).not.toBeInTheDocument();
  expect(card.getByText("Not recorded")).toBeInTheDocument();
  expect(card.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
  expect(card.getByText("Paid with the first month")).toBeInTheDocument();
});

test("a failed load says so and offers Retry, never No deposit recorded", async () => {
  signIn("agency_staff");
  let calls = 0;
  server.use(
    http.get(DEPOSIT, () => {
      calls += 1;
      return calls === 1
        ? HttpResponse.json({ type: "about:blank", title: "Error", status: 500, detail: "Server error" }, { status: 500 })
        : HttpResponse.json(depositFixture());
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const card = await depositCard();
  expect(await card.findByText("Server error")).toBeInTheDocument();
  expect(card.queryByText("No deposit recorded")).not.toBeInTheDocument();
  await userEvent.click(card.getByRole("button", { name: "Retry" }));
  expect(await card.findByText("£1,200")).toBeInTheDocument();
});

test("certificate files are listed and new ones are added to the deposit", async () => {
  signIn("agency_staff");
  const { s3Upload } = await import("@/pages/listings/upload");
  vi.spyOn(s3Upload, "post").mockImplementation(async (_u, _f, onProgress) => onProgress(100));
  const linked: unknown[] = [];
  const certificate = evidenceFixture({ id: "f-cert", display_filename: "certificate.pdf", content_type: "application/pdf", has_thumbnail: false, width: null, height: null });
  server.use(
    http.get(DEPOSIT, () => HttpResponse.json(depositFixture({ files: linked.length ? [certificate] : [] }))),
    http.post(`${DEPOSIT}/files/presign`, () => HttpResponse.json({ file_id: "f-cert", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 })),
    http.post("*/api/v1/evidence/:id/confirm", () => HttpResponse.json(certificate)),
    http.post(`${DEPOSIT}/files`, async ({ request }) => {
      linked.push(await request.json());
      return HttpResponse.json(depositFixture({ files: [certificate] }));
    }),
  );
  const user = userEvent.setup();
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const card = await depositCard();
  await user.upload(card.getByLabelText("Add certificate files"), new File(["%PDF"], "certificate.pdf", { type: "application/pdf" }));
  await user.click(await card.findByRole("button", { name: "Add to the deposit" }));
  expect(await card.findByRole("list", { name: "Certificate files" })).toBeInTheDocument();
  expect(linked).toEqual([{ file_ids: ["f-cert"] }]);
});

test("My tenancy shows the deposit card to the tenant", async () => {
  signIn("tenant");
  server.use(http.get(DEPOSIT, () => HttpResponse.json(depositFixture({ unprotected_notice: false, can_edit: false, can_add_files: false, updated_by: "Agent" }))));
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  const card = await depositCard();
  expect(card.getByText("£1,200")).toBeInTheDocument();
  expect(card.getByText("Not recorded")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run them and see them fail**

Run: `npx vitest run src/pages/rent/deposit.test.tsx`
Expected: FAIL (no Deposit region).

- [ ] **Step 3: Write the queries, the card and the dialog**

New file `frontend/src/pages/rent/deposit.ts`:

```ts
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import type { components } from "@/api/schema";

export type Deposit = components["schemas"]["DepositOut"];

/** Under the tenancy's key, so a tenancy change refreshes its deposit too. */
export const depositKey = (tenancyId: string) => ["tenancy", tenancyId, "deposit"];

export function useDeposit(tenancyId: string) {
  return useQuery({
    queryKey: depositKey(tenancyId),
    enabled: tenancyId !== "",
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/tenancies/{tenancy_id}/deposit", { params: { path: { tenancy_id: tenancyId } } })),
  });
}

export function useRefreshDeposit(tenancyId: string) {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: depositKey(tenancyId) });
}

export const HELD_BY_LABELS: Record<string, string> = {
  scheme: "A deposit protection scheme",
  landlord: "The landlord",
  agency: "The agency",
};

/** A self-managed workspace has no agency to hold the money (D2). */
export function heldByOptions(selfManaged: boolean) {
  return [
    { value: "", label: "Choose who holds the deposit" },
    ...Object.entries(HELD_BY_LABELS)
      .filter(([value]) => !(selfManaged && value === "agency"))
      .map(([value, label]) => ({ value, label })),
  ];
}

export const MAX_SCHEME_NAME = 100;
export const DEPOSIT_FILES_PER_BATCH = 5;
export const MAX_DEPOSIT_FILES = 10;
export const RECORD_ONLY = "A deposit is a record only: it does not change the rent balance.";
```

New file `frontend/src/pages/rent/DepositCard.tsx`:

```tsx
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { errorText, fieldErrors, unwrap } from "@/api/errors";
import { useSelfManaged } from "@/auth/workspace";
import { formatDate, formatMoney, penceToPounds, poundsToPence } from "@/lib/format";
import { Badge, Button, Card, DateField, Dialog, FormError, KeyValue, SelectField, Spinner, TextArea, TextField, useToast } from "@/ui";
import { EvidenceUploader, blocking, readyIds, type Upload } from "../cases/EvidenceUploader";
import { FileGallery } from "../cases/FileGallery";
import {
  DEPOSIT_FILES_PER_BATCH,
  HELD_BY_LABELS,
  MAX_DEPOSIT_FILES,
  MAX_SCHEME_NAME,
  RECORD_ONLY,
  heldByOptions,
  useDeposit,
  useRefreshDeposit,
  type Deposit,
} from "./deposit";
import { AMOUNT_MESSAGE, MAX_AMOUNT_PENCE, MAX_NOTE, MAX_REFERENCE } from "./labels";

type Problems = Record<string, string | undefined>;

function rows(d: Deposit) {
  const protectedValue = d.protected_on ? (
    formatDate(d.protected_on)
  ) : d.unprotected_notice ? (
    <Badge tone="amber">Not recorded as protected</Badge>
  ) : (
    "Not recorded"
  );
  return [
    { label: "Amount", value: formatMoney(d.amount_pence ?? 0) },
    { label: "Received", value: d.received_on ? formatDate(d.received_on) : "" },
    { label: "Held by", value: d.held_by ? HELD_BY_LABELS[d.held_by] : "" },
    ...(d.scheme_name ? [{ label: "Scheme", value: d.scheme_name }] : []),
    ...(d.reference ? [{ label: "Reference", value: d.reference }] : []),
    { label: "Protected on", value: protectedValue },
    ...(d.note ? [{ label: "Note", value: <span className="whitespace-pre-wrap">{d.note}</span> }] : []),
  ];
}

/** Mounted only while open, so its fields start from the record each time. */
function DepositDialog({ deposit, onClose }: { deposit: Deposit; onClose: () => void }) {
  const selfManaged = useSelfManaged();
  const [amount, setAmount] = useState(deposit.amount_pence ? penceToPounds(deposit.amount_pence) : "");
  const [receivedOn, setReceivedOn] = useState(deposit.received_on ?? deposit.today);
  const [heldBy, setHeldBy] = useState<string>(deposit.held_by ?? "");
  const [scheme, setScheme] = useState(deposit.scheme_name);
  const [reference, setReference] = useState(deposit.reference);
  const [protectedOn, setProtectedOn] = useState(deposit.protected_on ?? "");
  const [note, setNote] = useState(deposit.note);
  const [problems, setProblems] = useState<Problems>({});
  const refresh = useRefreshDeposit(deposit.tenancy_id);
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.PUT("/api/v1/tenancies/{tenancy_id}/deposit", {
          params: { path: { tenancy_id: deposit.tenancy_id } },
          body: {
            amount_pence: poundsToPence(amount),
            received_on: receivedOn,
            held_by: heldBy,
            scheme_name: scheme.trim(),
            reference: reference.trim(),
            protected_on: protectedOn || null,
            note: note.trim(),
          },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Deposit saved");
      onClose();
    },
  });
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  const title = deposit.recorded ? "Edit the deposit" : "Record the deposit";
  return (
    <Dialog open title={title} onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const pence = poundsToPence(amount);
          const next: Problems = {
            amount_pence: pence === null || pence < 1 || pence > MAX_AMOUNT_PENCE ? AMOUNT_MESSAGE : undefined,
            received_on: !receivedOn
              ? "Enter the date the deposit was received"
              : receivedOn > deposit.today
                ? "A deposit cannot be dated in the future"
                : receivedOn < deposit.earliest_received_on
                  ? `Enter a date on or after ${formatDate(deposit.earliest_received_on)}`
                  : undefined,
            held_by: heldBy ? undefined : "Choose who holds the deposit",
            scheme_name: heldBy === "scheme" && !scheme.trim() ? "Enter the scheme name" : scheme.trim().length > MAX_SCHEME_NAME ? "Enter up to 100 characters" : undefined,
            reference: reference.trim().length > MAX_REFERENCE ? "Enter up to 100 characters" : undefined,
            protected_on: !protectedOn
              ? undefined
              : protectedOn > deposit.today
                ? "A protection date cannot be in the future"
                : receivedOn && protectedOn < receivedOn
                  ? "The protection date cannot be before the deposit was received"
                  : undefined,
            note: note.trim().length > MAX_NOTE ? "Enter up to 500 characters" : undefined,
          };
          setProblems(next);
          if (Object.values(next).every((v) => v === undefined)) save.mutate();
        }}
      >
        <TextField label="Amount (£)" name="amount_pence" value={amount} onChange={setAmount} inputMode="decimal" required error={shown("amount_pence")} />
        <DateField label="Date received" name="received_on" value={receivedOn} onChange={setReceivedOn} min={deposit.earliest_received_on} max={deposit.today} required error={shown("received_on")} />
        <SelectField label="Who holds it" name="held_by" value={heldBy} onChange={setHeldBy} options={heldByOptions(selfManaged)} required error={shown("held_by")} />
        <TextField
          label="Scheme name"
          name="scheme_name"
          value={scheme}
          onChange={setScheme}
          maxLength={MAX_SCHEME_NAME}
          hint="Required when a scheme holds it. Also for an insured scheme when the landlord or agency holds the money."
          error={shown("scheme_name")}
        />
        <TextField label="Reference (optional)" name="reference" value={reference} onChange={setReference} maxLength={MAX_REFERENCE} hint="For example the scheme's certificate number" error={shown("reference")} />
        <DateField label="Protected on (optional)" name="protected_on" value={protectedOn} onChange={setProtectedOn} min={receivedOn || undefined} max={deposit.today} error={shown("protected_on")} />
        <TextArea label="Note (optional)" name="note" value={note} onChange={setNote} maxLength={MAX_NOTE} rows={3} hint="Tenants and landlords who can see this tenancy can read the note." error={shown("note")} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not save the deposit" />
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

/** Certificate files: uploaded (cleaned and checked), then added to the deposit in one call. */
function DepositFiles({ deposit }: { deposit: Deposit }) {
  const [uploads, setUploads] = useState<Upload[]>([]);
  const refresh = useRefreshDeposit(deposit.tenancy_id);
  const toast = useToast();
  const room = Math.min(DEPOSIT_FILES_PER_BATCH, MAX_DEPOSIT_FILES - deposit.files.length);
  const attach = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/tenancies/{tenancy_id}/deposit/files", {
          params: { path: { tenancy_id: deposit.tenancy_id } },
          body: { file_ids: readyIds(uploads) },
        }),
      ),
    onSuccess: async () => {
      setUploads([]);
      await refresh();
      toast.show("Files added to the deposit");
    },
  });
  const ready = readyIds(uploads).length > 0 && !blocking(uploads);
  return (
    <div className="space-y-2">
      <EvidenceUploader
        label="Add certificate files"
        hint="Photos or PDFs, up to 5 at a time and 10 in all."
        uploads={uploads}
        onChange={(change) => setUploads(change)}
        maxFiles={room}
        batchMessage="You can add up to 5 files at a time"
        presign={async (file) =>
          unwrap(
            await api.POST("/api/v1/tenancies/{tenancy_id}/deposit/files/presign", {
              params: { path: { tenancy_id: deposit.tenancy_id } },
              body: { filename: file.name, size_bytes: file.size },
            }),
          )
        }
      />
      {uploads.length > 0 && (
        <Button variant="secondary" disabled={!ready} loading={attach.isPending} onClick={() => attach.mutate()}>
          Add to the deposit
        </Button>
      )}
      <FormError error={attach.error} fallback="Could not add the files" />
    </div>
  );
}

/** The deposit card on a tenancy page and on My tenancy. A failed load says so; it never reads as
 * "No deposit recorded". */
export function TenancyDepositCard({ tenancyId }: { tenancyId: string }) {
  const query = useDeposit(tenancyId);
  const [editing, setEditing] = useState(false);
  const d = query.data;
  return (
    <Card title="Deposit">
      {query.isPending ? (
        <Spinner />
      ) : query.isError || !d ? (
        <div className="space-y-2">
          <p className="text-sm text-body">{errorText(query.error, "Couldn't load the deposit record.")}</p>
          <Button variant="secondary" onClick={() => void query.refetch()}>
            Retry
          </Button>
        </div>
      ) : (
        <div className="space-y-3">
          {d.purged ? (
            <p className="text-sm text-body">This deposit record was removed under the retention policy. The amount and dates are kept.</p>
          ) : null}
          {d.recorded ? <KeyValue rows={rows(d)} /> : <p className="text-sm text-body">No deposit recorded</p>}
          {d.files.length > 0 && <FileGallery files={d.files} label="Certificate files" />}
          <p className="text-xs text-body">{RECORD_ONLY}</p>
          <div className="flex flex-wrap gap-2">
            {d.can_record && <Button onClick={() => setEditing(true)}>Record the deposit</Button>}
            {d.can_edit && (
              <Button variant="secondary" onClick={() => setEditing(true)}>
                Edit
              </Button>
            )}
          </div>
          {d.can_add_files && <DepositFiles deposit={d} />}
          {editing && <DepositDialog deposit={d} onClose={() => setEditing(false)} />}
        </div>
      )}
    </Card>
  );
}
```

Edit `frontend/src/pages/tenancies/TenancyDetail.tsx`:

Find:

```tsx
import { TenancyRentCard } from "../rent/RentCards";
```

Replace with:

```tsx
import { TenancyDepositCard } from "../rent/DepositCard";
import { TenancyRentCard } from "../rent/RentCards";
```

Find:

```tsx
        {can("rent.view") && (t.status === "active" || t.status === "ended") && <TenancyRentCard tenancyId={t.id} />}
```

Replace with:

```tsx
        {can("rent.view") && (t.status === "active" || t.status === "ended") && <TenancyRentCard tenancyId={t.id} />}
        {can("rent.view") && (t.status === "active" || t.status === "ended") && <TenancyDepositCard tenancyId={t.id} />}
```

Edit `frontend/src/pages/tenancies/MyTenancy.tsx`:

Find:

```tsx
import { TenancyRentCard } from "../rent/RentCards";
```

Replace with:

```tsx
import { TenancyDepositCard } from "../rent/DepositCard";
import { TenancyRentCard } from "../rent/RentCards";
```

Find:

```tsx
          {can("rent.view") && <TenancyRentCard tenancyId={t.id} />}
```

Replace with:

```tsx
          {can("rent.view") && <TenancyRentCard tenancyId={t.id} />}
          {can("rent.view") && <TenancyDepositCard tenancyId={t.id} />}
```

- [ ] **Step 4: Run the tests and the gate**

Run: `npx vitest run src/pages/rent/deposit.test.tsx src/pages/tenancies` then the frontend gate
(`npm run lint && npm run typecheck && npm test`).
Expected: PASS. If an existing tenancy test counts cards or regions, it now also sees "Deposit": update that
expectation in the same commit (the default handler answers "not recorded").

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/rent/deposit.ts frontend/src/pages/rent/DepositCard.tsx frontend/src/pages/rent/deposit.test.tsx frontend/src/pages/tenancies/TenancyDetail.tsx frontend/src/pages/tenancies/MyTenancy.tsx frontend/src/test/fixtures.ts frontend/src/test/handlers.ts
git commit -m "feat(rent): deposit card on the tenancy page and My tenancy" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task F-2: The Finance page - landlord statements and deductions

`/finance` replaces "Coming soon" (D20). Holders of `rent.statements` choose a landlord (the managing side picks
from every linked landlord; a landlord sees only themselves) and a period (by default the first of this month to
today, D11); the statement shows each property with the rent received, the deductions and the net, reversed lines
listed and marked, shared properties marked, when it was produced, and "This statement is a record. It does not
mean money has been sent." It prints through the browser. The managing side adds and reverses deductions from the
statement. The Rent page links to it; the sidebars and the landlord's tab reach it with `rent.statements`.

**Files:**

- Create: `frontend/src/pages/rent/statements.ts`
- Create: `frontend/src/pages/rent/DeductionDialogs.tsx`
- Create: `frontend/src/pages/rent/FinancePage.tsx`
- Modify: `frontend/src/routes.tsx`
- Modify: `frontend/src/layout/nav.ts`
- Modify: `frontend/src/layout/layout.test.tsx`
- Modify: `frontend/src/pages/rent/RentList.tsx`
- Modify: `frontend/src/test/fixtures.ts`
- Create: `frontend/src/pages/rent/finance.test.tsx`

**Interfaces:**

- Consumes: `StatementOut`, `LandlordOut`, `DeductionOut`, `DeductionIn` (generated); `newRequestKey`; `todayIso`,
  `formatDate`, `formatDateTime`, `formatMoney`, `poundsToPence`; `METHOD_LABELS`.
- Produces: `statementKey(landlord, from, to)` = `["rent", "statement", landlord, from, to]`, `LANDLORDS_KEY` =
  `["rent", "landlords"]`, `useLandlords`, `useStatement`, `monthStart(iso)`, `periodProblems(from, to, today)`,
  `CATEGORY_LABELS`, `DeductionDialog`, `ReverseDeductionDialog`, `FinancePage`; fixtures `statementFixture`,
  `landlordFixture`.

- [ ] **Step 1: Write the failing tests**

Append to the end of `frontend/src/test/fixtures.ts`:

```ts

export function deductionFixture(overrides: Partial<Schemas["DeductionOut"]> = {}): Schemas["DeductionOut"] {
  return {
    id: "d-1",
    property_id: "p-1",
    dated_on: "2027-03-05",
    category: "management_fee",
    description: "Management fee March",
    amount_pence: 18500,
    recorded_by: "Emma Carter",
    recorded_at: "2027-03-05T10:00:00Z",
    reversed: false,
    reversed_at: null,
    reversed_by: null,
    reversal_reason: "",
    can_reverse: true,
    ...overrides,
  };
}

export function statementFixture(overrides: Partial<Schemas["StatementOut"]> = {}): Schemas["StatementOut"] {
  return {
    landlord_id: "u-lorna",
    landlord_name: "Lorna Landlord",
    workspace_name: "Prime Property Management",
    period_from: "2027-03-01",
    period_to: "2027-03-10",
    produced_at: "2027-03-10T09:30:00Z",
    properties: [
      {
        property_id: "p-1",
        address: "1 High Street, London E1 1AA",
        shared: true,
        payments: [
          { id: "e-1", tenancy_id: "t-1", received_on: "2027-03-01", receipt_number: "RCT-00012", method: "bank_transfer", lead_tenant_name: "Tom Tenant", amount_pence: 185000, reversed: false },
          { id: "e-2", tenancy_id: "t-1", received_on: "2027-03-02", receipt_number: "RCT-00013", method: "cash", lead_tenant_name: "Tom Tenant", amount_pence: 5000, reversed: true },
        ],
        deductions: [deductionFixture()],
        received_pence: 185000,
        deductions_pence: 18500,
        net_pence: 166500,
      },
    ],
    received_pence: 185000,
    deductions_pence: 18500,
    net_pence: 166500,
    can_add_deduction: true,
    ...overrides,
  };
}

export function landlordFixture(overrides: Partial<Schemas["LandlordOut"]> = {}): Schemas["LandlordOut"] {
  return { user_id: "u-lorna", name: "Lorna Landlord", properties: 1, ...overrides };
}
```

New file `frontend/src/pages/rent/finance.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { deductionFixture, landlordFixture, meFixture, statementFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { periodProblems } from "./statements";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

test("period rules match the server", () => {
  expect(periodProblems("2027-03-01", "2027-03-11", "2027-03-10")).toEqual({ to: "Choose an end date on or before today" });
  expect(periodProblems("2027-03-05", "2027-03-01", "2027-03-10")).toEqual({ from: "The start date must be on or before the end date" });
  expect(periodProblems("2025-01-31", "2027-01-31", "2027-03-10")).toEqual({ to: "Choose a period of up to 24 months" });
  expect(periodProblems("2025-01-31", "2027-01-30", "2027-03-10")).toEqual({});
});

test("the managing side opens a landlord's statement with totals, marks and the record notice", async () => {
  signIn("agency_staff");
  const asked: string[] = [];
  server.use(
    http.get("*/api/v1/rent/landlords", () => HttpResponse.json([landlordFixture(), landlordFixture({ user_id: "u-sam", name: "Sam Second" })])),
    http.get("*/api/v1/rent/statements/:id", ({ request, params }) => {
      asked.push(`${String(params.id)}?${new URL(request.url).searchParams.toString()}`);
      return HttpResponse.json(statementFixture());
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  expect(await screen.findByRole("heading", { name: "Finance" })).toBeInTheDocument();
  expect(await screen.findByText("This statement is a record. It does not mean money has been sent.")).toBeInTheDocument();
  expect(asked[0]).toMatch(/^u-lorna\?from=\d{4}-\d{2}-01&to=\d{4}-\d{2}-\d{2}$/);
  const property = screen.getByRole("region", { name: "1 High Street, London E1 1AA" });
  expect(within(property).getByText("Shared with other landlords")).toBeInTheDocument();
  expect(within(property).getByText("RCT-00013")).toBeInTheDocument();
  expect(within(property).getAllByText("Reversed").length).toBeGreaterThan(0);
  expect(within(property).getByText("£1,665")).toBeInTheDocument();
  expect(screen.getByText(/Produced/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Print" })).toBeInTheDocument();

  await userEvent.selectOptions(screen.getByLabelText("Landlord"), "u-sam");
  await vi.waitFor(() => expect(asked.some((a) => a.startsWith("u-sam?"))).toBe(true));
});

test("a landlord sees only their own statement and cannot add deductions", async () => {
  signIn("landlord");
  server.use(
    http.get("*/api/v1/rent/landlords", () => HttpResponse.json([landlordFixture({ user_id: "00000000-0000-0000-0000-0000000000u1", name: "Emma Carter" })])),
    http.get("*/api/v1/rent/statements/:id", () =>
      HttpResponse.json(statementFixture({ can_add_deduction: false, properties: [{ ...statementFixture().properties[0], deductions: [deductionFixture({ can_reverse: false })] }] })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  expect(await screen.findByText("This statement is a record. It does not mean money has been sent.")).toBeInTheDocument();
  expect(screen.queryByLabelText("Landlord")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Add a deduction" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Reverse/ })).not.toBeInTheDocument();
});

test("a deduction is added with a request key and reversed with a reason", async () => {
  signIn("agency_staff");
  const sent: Record<string, unknown>[] = [];
  const reversed: Record<string, unknown>[] = [];
  server.use(
    http.get("*/api/v1/rent/landlords", () => HttpResponse.json([landlordFixture()])),
    http.get("*/api/v1/rent/statements/:id", () => HttpResponse.json(statementFixture())),
    http.post("*/api/v1/properties/p-1/rent-deductions", async ({ request }) => {
      sent.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(deductionFixture({ id: "d-2" }), { status: 201 });
    }),
    http.post("*/api/v1/rent-deductions/d-1/reverse", async ({ request }) => {
      reversed.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(deductionFixture({ reversed: true }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  await userEvent.click(await screen.findByRole("button", { name: "Add a deduction" }));
  const dialog = screen.getByRole("dialog", { name: "Add a deduction" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Add deduction" }));
  expect(within(dialog).getByText("Choose what the deduction is for", { selector: "p" })).toBeInTheDocument();
  expect(within(dialog).getByText("Describe the deduction", { selector: "p" })).toBeInTheDocument();
  await userEvent.selectOptions(within(dialog).getByLabelText("For"), "repair");
  await userEvent.type(within(dialog).getByLabelText("Amount (£)"), "95");
  await userEvent.type(within(dialog).getByLabelText("Description"), "New tap");
  await userEvent.click(within(dialog).getByRole("button", { name: "Add deduction" }));
  expect(await screen.findByText("Deduction of £95 added")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({ category: "repair", amount_pence: 9500, description: "New tap" });
  expect(String(sent[0].request_key)).toMatch(/^[0-9a-f-]{36}$/);

  await userEvent.click(screen.getByRole("button", { name: "Reverse deduction Management fee March" }));
  const reverse = screen.getByRole("dialog", { name: "Reverse this deduction?" });
  await userEvent.type(within(reverse).getByLabelText("Reason"), "Duplicate");
  await userEvent.click(within(reverse).getByRole("button", { name: "Reverse" }));
  expect(await screen.findByText("Deduction reversed")).toBeInTheDocument();
  expect(reversed).toEqual([{ reason: "Duplicate" }]);
});

test("tenants have no Finance page and never ask for statements", async () => {
  signIn("tenant");
  let asked = 0;
  server.use(http.get("*/api/v1/rent/landlords", () => {
    asked += 1;
    return HttpResponse.json([]);
  }));
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
  expect(asked).toBe(0);
});

test("the Rent page links to landlord statements and exports", async () => {
  signIn("agency_staff");
  renderWithProviders(<AppRoutes />, { route: "/rent" });
  expect(await screen.findByRole("link", { name: "Landlord statements and exports" })).toHaveAttribute("href", "/finance");
});
```

Edit `frontend/src/layout/layout.test.tsx` (Finance is built now; Documents is still to come):

Find:

```tsx
test("unbuilt sections show Coming soon", async () => {
  signIn("landlord");
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  expect(await screen.findByRole("heading", { name: "Finance" })).toBeInTheDocument();
```

Replace with:

```tsx
test("unbuilt sections show Coming soon", async () => {
  signIn("landlord");
  renderWithProviders(<AppRoutes />, { route: "/documents" });
  expect(await screen.findByRole("heading", { name: "Documents" })).toBeInTheDocument();
```

- [ ] **Step 2: Run them and see them fail**

Run: `npx vitest run src/pages/rent/finance.test.tsx src/layout/layout.test.tsx`
Expected: FAIL (`./statements` does not exist; `/finance` shows Coming soon).

- [ ] **Step 3: Write the queries, the dialogs and the page**

New file `frontend/src/pages/rent/statements.ts`:

```ts
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import type { components } from "@/api/schema";

export type Statement = components["schemas"]["StatementOut"];
export type StatementProperty = components["schemas"]["StatementPropertyOut"];
export type Deduction = components["schemas"]["DeductionOut"];
export type Landlord = components["schemas"]["LandlordOut"];

export const LANDLORDS_KEY = ["rent", "landlords"];
export const statementKey = (landlord: string, from: string, to: string) => ["rent", "statement", landlord, from, to];

export const CATEGORY_LABELS: Record<string, string> = {
  management_fee: "Management fee",
  repair: "Repair",
  other: "Other",
};
export const CATEGORY_OPTIONS = [
  { value: "", label: "Choose what the deduction is for" },
  ...Object.entries(CATEGORY_LABELS).map(([value, label]) => ({ value, label })),
];
export const MAX_DESCRIPTION = 200;
export const RECORD_NOTICE = "This statement is a record. It does not mean money has been sent.";

export function useLandlords(enabled: boolean) {
  return useQuery({
    queryKey: LANDLORDS_KEY,
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/rent/landlords")),
  });
}

export function useStatement(landlord: string, from: string, to: string, enabled: boolean) {
  return useQuery({
    queryKey: statementKey(landlord, from, to),
    enabled: enabled && landlord !== "",
    queryFn: async () =>
      unwrap(
        await api.GET("/api/v1/rent/statements/{landlord_id}", {
          params: { path: { landlord_id: landlord }, query: { from, to } },
        }),
      ),
  });
}

export function useRefreshStatements() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: ["rent", "statement"] });
}

export function monthStart(iso: string): string {
  return `${iso.slice(0, 8)}01`;
}

/** The same month arithmetic as the server's rent schedule: the same day `months` later, or the
 * last day of a shorter month. */
export function addMonths(iso: string, months: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const index = m - 1 + months;
  const year = y + Math.floor(index / 12);
  const month = ((index % 12) + 12) % 12;
  const last = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
  return `${year}-${String(month + 1).padStart(2, "0")}-${String(Math.min(d, last)).padStart(2, "0")}`;
}

/** D11, checked before asking: ISO dates compare as text. */
export function periodProblems(from: string, to: string, today: string): { from?: string; to?: string } {
  if (!to || to > today) return { to: "Choose an end date on or before today" };
  if (!from || from > to) return { from: "The start date must be on or before the end date" };
  if (to >= addMonths(from, 24)) return { to: "Choose a period of up to 24 months" };
  return {};
}
```

New file `frontend/src/pages/rent/DeductionDialogs.tsx`:

```tsx
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { formatDate, formatMoney, poundsToPence } from "@/lib/format";
import { Button, DateField, Dialog, FormError, SelectField, TextArea, TextField, useToast } from "@/ui";
import { AMOUNT_MESSAGE, MAX_AMOUNT_PENCE, MAX_NOTE } from "./labels";
import { newRequestKey } from "./requestKey";
import { CATEGORY_LABELS, CATEGORY_OPTIONS, MAX_DESCRIPTION, useRefreshStatements, type Deduction } from "./statements";

type Problems = Record<string, string | undefined>;

function Actions({ saving, label, onClose }: { saving: boolean; label: string; onClose: () => void }) {
  return (
    <div className="flex justify-end gap-2">
      <Button type="button" variant="secondary" disabled={saving} onClick={onClose}>
        Cancel
      </Button>
      <Button type="submit" loading={saving}>
        {label}
      </Button>
    </div>
  );
}

/** Mounted only while open: a fresh request key each time, kept for a retry. */
export function DeductionDialog({ propertyId, address, today, earliest, onClose }: { propertyId: string; address: string; today: string; earliest: string; onClose: () => void }) {
  const [requestKey] = useState(newRequestKey);
  const [category, setCategory] = useState("");
  const [amount, setAmount] = useState("");
  const [datedOn, setDatedOn] = useState(today);
  const [description, setDescription] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  const refresh = useRefreshStatements();
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/properties/{property_id}/rent-deductions", {
          params: { path: { property_id: propertyId } },
          body: { request_key: requestKey, category, amount_pence: poundsToPence(amount), dated_on: datedOn, description: description.trim() },
        }),
      ),
    onSuccess: async (d) => {
      await refresh();
      toast.show(`Deduction of ${formatMoney(d.amount_pence)} added`);
      onClose();
    },
    onError: () => void refresh(),
  });
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  return (
    <Dialog open title="Add a deduction" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const pence = poundsToPence(amount);
          const length = description.trim().length;
          const next: Problems = {
            category: category ? undefined : "Choose what the deduction is for",
            amount_pence: pence === null || pence < 1 || pence > MAX_AMOUNT_PENCE ? AMOUNT_MESSAGE : undefined,
            dated_on: !datedOn ? "Choose a date" : datedOn > today ? "A deduction cannot be dated in the future" : datedOn < earliest ? `Enter a date on or after ${formatDate(earliest)}` : undefined,
            description: length === 0 ? "Describe the deduction" : length > MAX_DESCRIPTION ? "Enter up to 200 characters" : undefined,
          };
          setProblems(next);
          if (Object.values(next).every((v) => v === undefined)) save.mutate();
        }}
      >
        <p className="text-sm text-body">{address}</p>
        <SelectField label="For" name="category" value={category} onChange={setCategory} options={CATEGORY_OPTIONS} required error={shown("category")} />
        <TextField label="Amount (£)" name="amount_pence" value={amount} onChange={setAmount} inputMode="decimal" required error={shown("amount_pence")} />
        <DateField label="Date" name="dated_on" value={datedOn} onChange={setDatedOn} min={earliest} max={today} required error={shown("dated_on")} />
        <TextField label="Description" name="description" value={description} onChange={setDescription} maxLength={MAX_DESCRIPTION} required error={shown("description")} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not add the deduction" />
        <Actions saving={save.isPending} label="Add deduction" onClose={onClose} />
      </form>
    </Dialog>
  );
}

export function ReverseDeductionDialog({ deduction, onClose }: { deduction: Deduction; onClose: () => void }) {
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<string | undefined>();
  const refresh = useRefreshStatements();
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/rent-deductions/{deduction_id}/reverse", {
          params: { path: { deduction_id: deduction.id } },
          body: { reason: reason.trim() },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Deduction reversed");
      onClose();
    },
    onError: () => void refresh(),
  });
  const server = fieldErrors(save.error).reason;
  return (
    <Dialog open title="Reverse this deduction?" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const length = reason.trim().length;
          const next = length === 0 ? "Give a reason" : length > MAX_NOTE ? "Enter up to 500 characters" : undefined;
          setProblem(next);
          if (!next) save.mutate();
        }}
      >
        <p className="text-sm text-body">
          {CATEGORY_LABELS[deduction.category]} of {formatMoney(deduction.amount_pence)} stays on statements, marked reversed, and no longer counts.
        </p>
        <TextArea label="Reason" name="reason" value={reason} onChange={setReason} maxLength={MAX_NOTE} rows={3} required error={problem ?? server} />
        <FormError error={server ? null : save.error} fallback="Could not reverse the deduction" />
        <Actions saving={save.isPending} label="Reverse" onClose={onClose} />
      </form>
    </Dialog>
  );
}
```

New file `frontend/src/pages/rent/FinancePage.tsx`:

```tsx
import { useEffect, useState } from "react";
import { errorText } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatDateTime, formatMoney, todayIso } from "@/lib/format";
import { Forbidden } from "@/pages/Forbidden";
import { Badge, Button, Card, DateField, EmptyState, KeyValue, PageHeader, SelectField, Spinner } from "@/ui";
import { DeductionDialog, ReverseDeductionDialog } from "./DeductionDialogs";
import { METHOD_LABELS } from "./labels";
import {
  CATEGORY_LABELS,
  RECORD_NOTICE,
  addMonths,
  monthStart,
  periodProblems,
  useLandlords,
  useStatement,
  type Deduction,
  type Statement,
  type StatementProperty,
} from "./statements";

function Totals({ received, deductions, net }: { received: number; deductions: number; net: number }) {
  return (
    <KeyValue
      rows={[
        { label: "Rent received", value: formatMoney(received) },
        { label: "Deductions", value: formatMoney(deductions) },
        { label: "Net", value: net < 0 ? `-${formatMoney(-net)}` : formatMoney(net) },
      ]}
    />
  );
}

function PropertySection({ p, today, canAdd, onReverse }: { p: StatementProperty; today: string; canAdd: boolean; onReverse: (d: Deduction) => void }) {
  const [adding, setAdding] = useState(false);
  return (
    <Card title={p.address}>
      <div className="space-y-3">
        {p.shared && <Badge tone="blue">Shared with other landlords</Badge>}
        <h3 className="text-sm font-semibold text-navy">Rent received</h3>
        {p.payments.length === 0 ? (
          <p className="text-sm text-body">No payments recorded in this period</p>
        ) : (
          <ul aria-label={`Rent received at ${p.address}`} className="space-y-1 text-sm">
            {p.payments.map((x) => (
              <li key={x.id} className="flex flex-wrap items-center justify-between gap-2">
                <span>
                  {formatDate(x.received_on)} · <span>{x.receipt_number}</span> · {METHOD_LABELS[x.method]}
                  {x.lead_tenant_name ? ` · ${x.lead_tenant_name}` : ""}
                </span>
                <span className="flex items-center gap-2">
                  {x.reversed && <Badge tone="red">Reversed</Badge>}
                  <span className={x.reversed ? "line-through" : ""}>{formatMoney(x.amount_pence)}</span>
                </span>
              </li>
            ))}
          </ul>
        )}
        <h3 className="text-sm font-semibold text-navy">Deductions</h3>
        {p.deductions.length === 0 ? (
          <p className="text-sm text-body">No deductions in this period</p>
        ) : (
          <ul aria-label={`Deductions at ${p.address}`} className="space-y-1 text-sm">
            {p.deductions.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-2">
                <span>
                  {formatDate(d.dated_on)} · {CATEGORY_LABELS[d.category]}
                  {d.description ? `: ${d.description}` : ""}
                  {d.reversed && d.reversal_reason ? ` (reversed: ${d.reversal_reason})` : ""}
                </span>
                <span className="flex items-center gap-2">
                  {d.reversed && <Badge tone="red">Reversed</Badge>}
                  <span className={d.reversed ? "line-through" : ""}>{formatMoney(d.amount_pence)}</span>
                  {d.can_reverse && (
                    <Button variant="secondary" aria-label={`Reverse deduction ${d.description || CATEGORY_LABELS[d.category]}`} onClick={() => onReverse(d)}>
                      Reverse
                    </Button>
                  )}
                </span>
              </li>
            ))}
          </ul>
        )}
        <Totals received={p.received_pence} deductions={p.deductions_pence} net={p.net_pence} />
        {canAdd && (
          <Button variant="secondary" onClick={() => setAdding(true)}>
            Add a deduction
          </Button>
        )}
        {adding && <DeductionDialog propertyId={p.property_id} address={p.address} today={today} earliest={addMonths(today, -72)} onClose={() => setAdding(false)} />}
      </div>
    </Card>
  );
}

function StatementView({ s, today, onDownload }: { s: Statement; today: string; onDownload?: () => void }) {
  const [reversing, setReversing] = useState<Deduction | null>(null);
  return (
    <div className="space-y-4">
      <Card>
        <div className="space-y-2">
          <p className="text-sm font-semibold text-navy">
            {s.landlord_name} · {s.workspace_name}
          </p>
          <p className="text-sm text-body">
            {formatDate(s.period_from)} to {formatDate(s.period_to)}. Produced {formatDateTime(s.produced_at)}.
          </p>
          <p className="text-sm font-medium text-navy">{RECORD_NOTICE}</p>
          <div className="flex flex-wrap gap-2 print:hidden">
            <Button variant="secondary" onClick={() => window.print()}>
              Print
            </Button>
            {onDownload && (
              <Button variant="secondary" onClick={onDownload}>
                Download as CSV
              </Button>
            )}
          </div>
        </div>
      </Card>
      {s.properties.map((p) => (
        <PropertySection key={p.property_id} p={p} today={today} canAdd={s.can_add_deduction} onReverse={setReversing} />
      ))}
      <Card title="All properties">
        <Totals received={s.received_pence} deductions={s.deductions_pence} net={s.net_pence} />
      </Card>
      {reversing && <ReverseDeductionDialog deduction={reversing} onClose={() => setReversing(null)} />}
    </div>
  );
}

/** Landlord statements (spec 6.2), worked out when opened and printed through the browser. The
 * exports card is added in F-3. */
export function FinancePage() {
  const { can } = useAuth();
  // Checked before the page mounts, so a user without the permission never asks for a statement.
  return can("rent.statements") ? <FinanceContent /> : <Forbidden />;
}

function FinanceContent() {
  const { can } = useAuth();
  const today = todayIso();
  const [landlord, setLandlord] = useState("");
  const [from, setFrom] = useState(monthStart(today));
  const [to, setTo] = useState(today);
  const landlords = useLandlords(true);
  const problems = periodProblems(from, to, today);
  const valid = Object.keys(problems).length === 0;
  const statement = useStatement(landlord, from, to, valid);
  useEffect(() => {
    if (!landlord && landlords.data && landlords.data.length > 0) setLandlord(landlords.data[0].user_id);
  }, [landlord, landlords.data]);
  return (
    <div className="space-y-4">
      <PageHeader title="Finance" subtitle="Landlord statements and exports, as recorded. The app never takes, holds or sends money." />
      {landlords.isPending ? (
        <Spinner />
      ) : landlords.isError ? (
        <div className="space-y-2">
          <p role="alert" className="text-sm text-body">{errorText(landlords.error, "Couldn't load the landlords.")}</p>
          <Button variant="secondary" onClick={() => void landlords.refetch()}>
            Retry
          </Button>
        </div>
      ) : landlords.data.length === 0 ? (
        <EmptyState title="No landlords yet" text="Statements appear once a landlord is linked to a property." />
      ) : (
        <>
          <Card title="Statement">
            <div className="grid gap-3 sm:grid-cols-3 print:hidden">
              {can("rent.manage") && (
                <SelectField
                  label="Landlord"
                  name="landlord"
                  value={landlord}
                  onChange={setLandlord}
                  options={landlords.data.map((l) => ({ value: l.user_id, label: `${l.name} (${l.properties} ${l.properties === 1 ? "property" : "properties"})` }))}
                />
              )}
              <DateField label="From" name="from" value={from} onChange={setFrom} max={today} error={problems.from} />
              <DateField label="To" name="to" value={to} onChange={setTo} max={today} error={problems.to} />
            </div>
          </Card>
          {!valid ? null : statement.isPending ? (
            <Spinner />
          ) : statement.isError ? (
            <div className="space-y-2">
              <p role="alert" className="text-sm text-body">{errorText(statement.error, "Couldn't load the statement.")}</p>
              <Button variant="secondary" onClick={() => void statement.refetch()}>
                Retry
              </Button>
            </div>
          ) : (
            <StatementView s={statement.data} today={today} />
          )}
        </>
      )}
    </div>
  );
}
```

Edit `frontend/src/routes.tsx`:

Find:

```tsx
import { ReceiptPage } from "@/pages/rent/ReceiptPage";
```

Replace with:

```tsx
import { FinancePage } from "@/pages/rent/FinancePage";
import { ReceiptPage } from "@/pages/rent/ReceiptPage";
```

Find:

```tsx
        <Route path="/rent" element={<RentList />} />
```

Replace with:

```tsx
        <Route path="/rent" element={<RentList />} />
        <Route path="/finance" element={<FinancePage />} />
```

Edits to `frontend/src/layout/nav.ts`:

Find:

```ts
    { label: "Finance", to: "/finance", icon: "wallet" },
    { label: "Activity", to: "/activity", icon: "activity" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
  tenant: [
```

Replace with:

```ts
    { label: "Finance", to: "/finance", icon: "wallet", permission: "rent.statements" },
    { label: "Activity", to: "/activity", icon: "activity" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
  tenant: [
```

Find:

```ts
    { label: "Rent", to: "/rent", icon: "wallet", permission: "rent.manage" },
    { label: "Finance", to: "/finance", icon: "wallet" },
```

Replace with:

```ts
    { label: "Rent", to: "/rent", icon: "wallet", permission: "rent.manage" },
    { label: "Finance", to: "/finance", icon: "wallet", permission: "rent.statements" },
```

Find:

```ts
    { label: "Tenancies", to: "/tenancies", icon: "file" },
    { label: "Rent", to: "/rent", icon: "wallet", permission: "rent.manage" },
```

Replace with:

```ts
    { label: "Tenancies", to: "/tenancies", icon: "file" },
    { label: "Rent", to: "/rent", icon: "wallet", permission: "rent.manage" },
    { label: "Finance", to: "/finance", icon: "wallet", permission: "rent.statements" },
```

Find:

```ts
    { label: "Agreements", to: "/agreements", icon: "file" },
    { label: "Finance", to: "/finance", icon: "wallet" },
    { label: "Inspections", to: "/inspections", icon: "clip", permission: "inspections.view" },
    { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" },
    { label: "Complaints", to: "/complaints", icon: "flag", permission: "complaints.view" },
    { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
    { label: "Activity", to: "/activity", icon: "activity" },
```

Replace with:

```ts
    { label: "Agreements", to: "/agreements", icon: "file" },
    { label: "Finance", to: "/finance", icon: "wallet", permission: "rent.statements" },
    { label: "Inspections", to: "/inspections", icon: "clip", permission: "inspections.view" },
    { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" },
    { label: "Complaints", to: "/complaints", icon: "flag", permission: "complaints.view" },
    { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
    { label: "Activity", to: "/activity", icon: "activity" },
```

Find:

```ts
export const COMING_SOON_ROUTES = [
  { path: "/finance", title: "Finance" },
  { path: "/documents", title: "Documents" },
```

Replace with:

```ts
export const COMING_SOON_ROUTES = [
  { path: "/documents", title: "Documents" },
```

Edit `frontend/src/pages/rent/RentList.tsx`:

Find:

```tsx
      <PageHeader title="Rent" subtitle="Rent due and received, as recorded. The app never takes or holds money." />
```

Replace with:

```tsx
      <PageHeader title="Rent" subtitle="Rent due and received, as recorded. The app never takes or holds money." />
      {can("rent.statements") && (
        <Link className="text-sm font-semibold text-primary" to="/finance">
          Landlord statements and exports
        </Link>
      )}
```

Find:

```tsx
function RentListPage() {
  const [params, setParams] = useSearchParams();
```

Replace with:

```tsx
function RentListPage() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
```

(`Link` and `useAuth` are already imported in `RentList.tsx`.)

- [ ] **Step 4: Run the tests and the gate**

Run: `npx vitest run src/pages/rent src/layout` then the frontend gate.
Expected: PASS. A layout test that counts sidebar entries for a role without `rent.statements` is unchanged; one for
the owner gains "Finance": update that expectation in the same commit.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/rent/statements.ts frontend/src/pages/rent/DeductionDialogs.tsx frontend/src/pages/rent/FinancePage.tsx frontend/src/pages/rent/finance.test.tsx frontend/src/pages/rent/RentList.tsx frontend/src/routes.tsx frontend/src/layout/nav.ts frontend/src/layout/layout.test.tsx frontend/src/test/fixtures.ts
git commit -m "feat(rent): Finance page with landlord statements and deductions" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task F-3: Exports on the Finance page

The Finance page gains the **Exports** card (charges, payments for a period; arrears on a date) and the statement's
"Download as CSV". Files are fetched with the session (openapi-fetch, `parseAs: "blob"`), named from the server's
`Content-Disposition`, and saved through a temporary link. A refused export (period, 50,000 rows) shows the
server's message.

**Files:**

- Create: `frontend/src/lib/download.ts`
- Create: `frontend/src/pages/rent/ExportsCard.tsx`
- Modify: `frontend/src/pages/rent/FinancePage.tsx`
- Create: `frontend/src/pages/rent/exports.test.tsx`

**Interfaces:**

- Consumes: F-2's `FinancePage`, `periodProblems`, `monthStart`; the generated export paths.
- Produces: `download.save(blob, filename)` (an object, so tests can spy on it), `filenameOf(response, fallback)`,
  `problemMessage(error, fallback)`, `ExportsCard`, `StatementDownload`.

- [ ] **Step 1: Write the failing tests**

New file `frontend/src/pages/rent/exports.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { download, filenameOf } from "@/lib/download";
import { AppRoutes } from "@/routes";
import { landlordFixture, meFixture, statementFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/rent/landlords", () => HttpResponse.json([landlordFixture()])),
    http.get("*/api/v1/rent/statements/:id", () => HttpResponse.json(statementFixture())),
  );
}

function csv(name: string) {
  return new HttpResponse("\ufeffDate received\r\n", {
    headers: { "Content-Type": "text/csv; charset=utf-8", "Content-Disposition": `attachment; filename="${name}"; filename*=UTF-8''${name}` },
  });
}

test("the file name comes from Content-Disposition", () => {
  const r = new Response("", { headers: { "Content-Disposition": "attachment; filename=\"a.csv\"; filename*=UTF-8''b%20c.csv" } });
  expect(filenameOf(r, "x.csv")).toBe("b c.csv");
  expect(filenameOf(new Response(""), "x.csv")).toBe("x.csv");
});

test("payments are exported for the chosen period and saved with the server's name", async () => {
  signIn("agency_staff");
  const save = vi.spyOn(download, "save").mockImplementation(() => {});
  const asked: string[] = [];
  server.use(
    http.get("*/api/v1/rent/exports/payments", ({ request }) => {
      asked.push(new URL(request.url).searchParams.toString());
      return csv("rent-payments-2027-03-01-to-2027-03-10.csv");
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  const card = within(await screen.findByRole("region", { name: "Exports" }));
  await userEvent.selectOptions(card.getByLabelText("What to export"), "payments");
  await userEvent.click(card.getByRole("button", { name: "Download CSV" }));
  await vi.waitFor(() => expect(save).toHaveBeenCalledTimes(1));
  expect(save.mock.calls[0][1]).toBe("rent-payments-2027-03-01-to-2027-03-10.csv");
  expect(asked[0]).toMatch(/^from=\d{4}-\d{2}-01&to=\d{4}-\d{2}-\d{2}$/);
});

test("arrears take one date and a refused export shows the server's message", async () => {
  signIn("agency_staff");
  vi.spyOn(download, "save").mockImplementation(() => {});
  server.use(
    http.get("*/api/v1/rent/exports/arrears", () =>
      HttpResponse.json(
        { type: "validation-error", title: "Invalid", status: 422, errors: [{ loc: ["query", "on"], msg: "This export has more than 50,000 rows. Choose a shorter period." }] },
        { status: 422 },
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  const card = within(await screen.findByRole("region", { name: "Exports" }));
  await userEvent.selectOptions(card.getByLabelText("What to export"), "arrears");
  expect(card.getByLabelText("On")).toBeInTheDocument();
  expect(card.queryByLabelText("From")).not.toBeInTheDocument();
  await userEvent.click(card.getByRole("button", { name: "Download CSV" }));
  expect(await card.findByText("This export has more than 50,000 rows. Choose a shorter period.")).toBeInTheDocument();
});

test("the statement downloads as CSV for its landlord and period", async () => {
  signIn("landlord");
  const save = vi.spyOn(download, "save").mockImplementation(() => {});
  server.use(http.get("*/api/v1/rent/statements/:id/export", () => csv("landlord-statement-2027-03-01-to-2027-03-10.csv")));
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  await userEvent.click(await screen.findByRole("button", { name: "Download as CSV" }));
  await vi.waitFor(() => expect(save).toHaveBeenCalledTimes(1));
  expect(save.mock.calls[0][1]).toBe("landlord-statement-2027-03-01-to-2027-03-10.csv");
});
```

- [ ] **Step 2: Run them and see them fail**

Run: `npx vitest run src/pages/rent/exports.test.tsx`
Expected: FAIL (`@/lib/download` does not exist).

- [ ] **Step 3: Write the helper, the card and the wiring**

New file `frontend/src/lib/download.ts`:

```ts
import { ApiError } from "@/api/errors";

/** Saving a file through the browser. An object, so tests can replace `save`. */
export const download = {
  save(blob: Blob, filename: string): void {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  },
};

/** The file name a Content-Disposition header gives (the UTF-8 form first), or the fallback. */
export function filenameOf(response: Response, fallback: string): string {
  const header = response.headers.get("Content-Disposition") ?? "";
  const utf8 = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (utf8) {
    try {
      return decodeURIComponent(utf8[1]);
    } catch {
      // a malformed name: try the plain one
    }
  }
  const plain = /filename="([^"]+)"/i.exec(header);
  return plain ? plain[1] : fallback;
}

/** The first validation message (exports refuse in the query), else the problem's text. */
export function problemMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError) return error.problem.errors?.[0]?.msg ?? error.message;
  return fallback;
}
```

New file `frontend/src/pages/rent/ExportsCard.tsx`:

```tsx
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { download, filenameOf, problemMessage } from "@/lib/download";
import { todayIso } from "@/lib/format";
import { Button, Card, DateField, SelectField, useToast } from "@/ui";
import { monthStart, periodProblems } from "./statements";

type Kind = "charges" | "payments" | "arrears";

const KINDS = [
  { value: "charges", label: "Charges (rent due and extra charges)" },
  { value: "payments", label: "Payments received" },
  { value: "arrears", label: "Arrears on a date" },
];

async function fetchExport(kind: Kind, from: string, to: string, on: string) {
  const options = { parseAs: "blob" as const };
  if (kind === "arrears") {
    const r = await api.GET("/api/v1/rent/exports/arrears", { params: { query: { on } }, ...options });
    return { blob: unwrap(r) as unknown as Blob, name: filenameOf(r.response, `rent-arrears-${on}.csv`) };
  }
  if (kind === "charges") {
    const r = await api.GET("/api/v1/rent/exports/charges", { params: { query: { from, to } }, ...options });
    return { blob: unwrap(r) as unknown as Blob, name: filenameOf(r.response, `rent-charges-${from}-to-${to}.csv`) };
  }
  const r = await api.GET("/api/v1/rent/exports/payments", { params: { query: { from, to } }, ...options });
  return { blob: unwrap(r) as unknown as Blob, name: filenameOf(r.response, `rent-payments-${from}-to-${to}.csv`) };
}

/** CSV files of what the caller can already see (spec 6.3): the workspace, or a landlord's own
 * properties. Each download is audited by the server. */
export function ExportsCard() {
  const today = todayIso();
  const [kind, setKind] = useState<Kind>("charges");
  const [from, setFrom] = useState(monthStart(today));
  const [to, setTo] = useState(today);
  const [on, setOn] = useState(today);
  const toast = useToast();
  const run = useMutation({
    networkMode: "always",
    mutationFn: () => fetchExport(kind, from, to, on),
    onSuccess: ({ blob, name }) => {
      download.save(blob, name);
      toast.show("Export downloaded");
    },
  });
  const problems = kind === "arrears" ? (on > today ? { on: "Choose a date on or before today" } : {}) : periodProblems(from, to, today);
  return (
    <Card title="Exports">
      <div className="space-y-3">
        <SelectField label="What to export" name="kind" value={kind} onChange={(v) => setKind(v as Kind)} options={KINDS} />
        {kind === "arrears" ? (
          <DateField label="On" name="on" value={on} onChange={setOn} max={today} error={"on" in problems ? problems.on : undefined} />
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            <DateField label="From" name="export_from" value={from} onChange={setFrom} max={today} error={"from" in problems ? problems.from : undefined} />
            <DateField label="To" name="export_to" value={to} onChange={setTo} max={today} error={"to" in problems ? problems.to : undefined} />
          </div>
        )}
        <p className="text-xs text-body">Up to 24 months and 50,000 rows. Amounts are in pounds; the file opens in any spreadsheet.</p>
        {run.isError && (
          <p role="alert" className="text-sm font-medium text-red-700">
            {problemMessage(run.error, "Could not make the export")}
          </p>
        )}
        <Button loading={run.isPending} disabled={Object.keys(problems).length > 0} onClick={() => run.mutate()}>
          Download CSV
        </Button>
      </div>
    </Card>
  );
}

/** The statement's own CSV (its landlord and period). */
export function useStatementDownload(landlord: string, from: string, to: string) {
  return useMutation({
    networkMode: "always",
    mutationFn: async () => {
      const r = await api.GET("/api/v1/rent/statements/{landlord_id}/export", {
        params: { path: { landlord_id: landlord }, query: { from, to } },
        parseAs: "blob",
      });
      return { blob: unwrap(r) as unknown as Blob, name: filenameOf(r.response, `landlord-statement-${from}-to-${to}.csv`) };
    },
    onSuccess: ({ blob, name }) => download.save(blob, name),
  });
}
```

Edits to `frontend/src/pages/rent/FinancePage.tsx`:

Find:

```tsx
import { DeductionDialog, ReverseDeductionDialog } from "./DeductionDialogs";
```

Replace with:

```tsx
import { problemMessage } from "@/lib/download";
import { DeductionDialog, ReverseDeductionDialog } from "./DeductionDialogs";
import { ExportsCard, useStatementDownload } from "./ExportsCard";
```

Find:

```tsx
            <StatementView s={statement.data} today={today} />
          )}
        </>
```

Replace with:

```tsx
            <StatementWithDownload s={statement.data} today={today} landlord={landlord} from={from} to={to} />
          )}
          <ExportsCard />
        </>
```

Find:

```tsx
/** Landlord statements (spec 6.2), worked out when opened and printed through the browser. The
 * exports card is added in F-3. */
```

Replace with:

```tsx
function StatementWithDownload({ s, today, landlord, from, to }: { s: Statement; today: string; landlord: string; from: string; to: string }) {
  const csv = useStatementDownload(landlord, from, to);
  return (
    <div className="space-y-2">
      <StatementView s={s} today={today} onDownload={() => csv.mutate()} />
      {csv.isError && (
        <p role="alert" className="text-sm font-medium text-red-700">
          {problemMessage(csv.error, "Could not download the statement")}
        </p>
      )}
    </div>
  );
}

/** Landlord statements (spec 6.2), worked out when opened and printed through the browser, and
 * the CSV exports (spec 6.3). */
```

The `routes.tsx` entry from F-2 stays as it is (`<FinancePage />`).

- [ ] **Step 4: Run the tests and the gate**

Run: `npx vitest run src/pages/rent` then the frontend gate.
Expected: PASS. If `npm run typecheck` reports that `unwrap(r)` is already a `Blob` (openapi-fetch 0.13 types the
`parseAs: "blob"` data as `Blob`), remove the `as unknown as Blob` casts; lint must not flag an unnecessary cast.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/download.ts frontend/src/pages/rent/ExportsCard.tsx frontend/src/pages/rent/FinancePage.tsx frontend/src/pages/rent/exports.test.tsx
git commit -m "feat(rent): CSV exports and the statement download on the Finance page" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```
