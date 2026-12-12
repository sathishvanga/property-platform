# Properties and Tenancies Plan 2 - Frontend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The agency, landlord, tenant and applicant screens for sub-project 2: properties list and detail, property and landlord management, listing editor with photo upload, applications with checks and decisions, tenancies with activation and ending, the tenant's My tenancy page, the public apply page with sign-in return, My applications, and the person record with personal-data erasure.

**Architecture:** Pages under `frontend/src/pages/<area>/` talk to the backend only through the typed `openapi-fetch` client (`api`) and `unwrap`, with TanStack Query for server state. Shared building blocks arrive first (F1): money/date formatting, cursor lists, labelled form fields with linked errors, status badges, page headers and list rows. Every request and response type is `components["schemas"]["<Name>"]` from `src/api/schema.d.ts`, using the exact OpenAPI component names in the overview's "API schemas" table. The UI hides what a user cannot do (permission keys from `/me` and the `can_*` flags the API returns); the backend still enforces everything. Tests render `AppRoutes` with MSW handlers returning typed fixtures, so they run before the backend exists.

**Tech Stack:** As the Foundation frontend: Node 20, React 18.3, TypeScript 5.6, Vite 5.4, Tailwind CSS 3.4, React Router 7 (`react-router-dom` 7.18.7, already installed), TanStack Query 5, openapi-fetch / openapi-typescript, Vitest 2, Testing Library, MSW 2. No new npm dependencies.

**Spec:** `docs/superpowers/specs/2026-12-12-properties-tenancies-design.md` (sections 4, 5, 10, 11), overview `docs/superpowers/plans/2026-12-12-properties-00-overview.md`.

## Global Constraints

See the overview (and through it the Foundation overview). Frontend-specific, in addition to the Foundation frontend plan's constraints (prototype colours and Inter font, bottom tab bar below `md`, sidebar from `md`, no `window.alert/confirm/prompt`, nothing in `localStorage`/`sessionStorage`):

- Money is integer pence everywhere in code. Users type pounds; `poundsToPence` converts. Displayed as `£1,850` (or `£1,850.50`) with `formatMoney`/`formatRent`.
- Dates on the wire are `YYYY-MM-DD`; displayed as `01 Dec 2026` with `formatDate`. Date inputs are `<input type="date">`.
- Every form uses `noValidate` and validates on submit with the same limits as the API; errors appear under the field, linked with `aria-describedby`, the field gets `aria-invalid="true"`, and focus moves to the first invalid field. API problem details are shown: 422 field errors under the matching field, other errors as a `role="alert"` message.
- Confirmations and secondary forms use `ui/Dialog` (focus trap, Escape, focus restore). Every control is reachable and operable by keyboard; icon-only buttons have an `aria-label`; touch targets are at least 44 px (`h-11`).
- Layouts work at 390 px (single column, full-width primary buttons) and at 1280 px (`md:` two-column form grids, inline buttons).
- No company names; plain British English in copy; no em dashes in any file.
- Personal data (names, emails, incomes) is never logged to the console.

## Conventions for every task

- Run commands from `frontend/` unless stated.
- Tests live next to code as `*.test.tsx` / `*.test.ts`, render `<AppRoutes />` through `renderWithProviders` and mock the API with MSW (`server.use(...)` per test). Unhandled requests fail the test (`onUnhandledRequest: "error"`), so every test declares the requests it expects.
- Typed fixtures live in `src/test/fixtures.ts`, typed with the schema names (`Schemas["PropertyOut"]` etc.). Each task appends its own block.
- **Regenerating API types:** a task that depends on a backend task starts by regenerating `src/api/schema.d.ts` from the merged backend:
  ```bash
  cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json && cd ../frontend && npm run gen:api
  ```
  Then `npm run typecheck`. If a field name, enum value, path parameter name or response type in the generated file differs from this plan, **the generated file wins**: rename in the page, the test and the fixture to match, and keep the behaviour this plan describes. Align client-side `maxLength` values with the `maxLength` in `openapi.json` where they differ.
- Gate for every task: `npm test && npm run lint && npm run typecheck && npm run build` - all pass.
- Commits: `git add` explicit paths, Conventional Commits, message ends with the line `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Contract additions

Names this plan adds beyond the overview's frontend contract (all produced in F1 unless stated):

- `src/api/errors.ts`: `type FieldIssue = { loc: (string | number)[]; msg: string }`; `Problem.errors?: FieldIssue[]`; `type FieldErrors = Record<string, string>`; `errorText(error: unknown, fallback: string): string`; `fieldErrors(error: unknown): FieldErrors` (key = `loc` without the leading `"body"`, joined with `.`, e.g. `lead.full_name`, `joint_applicants.0.email`).
- `src/lib/format.ts`: `penceToPounds(pence: number): string` (`185050 -> "1850.50"`), `todayIso(now?: Date): string`.
- `src/lib/labels.ts`: `Option`, `toOptions`, `label`, and label maps `JURISDICTION_LABELS`, `PROPERTY_TYPE_LABELS`, `FURNISHING_LABELS`, `APPROVAL_AUTHORITY_LABELS`, `RENT_FREQUENCY_LABELS`, `END_REASON_LABELS`, `EMPLOYMENT_STATUS_LABELS`, `PERSON_KIND_LABELS`.
- `src/lib/validation.ts`: `isEmail`, `isUkPostcode`, `normalisePostcode`.
- `src/ui/Field.tsx`: optional props `hint`, `required`, `inputMode`, `autoComplete` (TextField), `hint`, `required` (TextArea, SelectField, DateField), `max` (DateField), `hint` (CheckboxField); `useFocusFirstError(container: RefObject<HTMLElement>, attempt: number): void`; `FormError({ error, fallback }): JSX.Element | null`.
- `src/ui/StatusBadge.tsx`: optional prop `audience?: "staff" | "applicant"`; `statusLabel(status: string, audience?: "staff" | "applicant"): string`.
- `src/ui/PageHeader.tsx`: `PageHeader({ title, subtitle?, back?, actions? })`.
- `src/ui/LinkRow.tsx`: `LinkRow({ to, icon, title, lines, badge? })`.
- `src/ui/LoadError.tsx`: `LoadError({ error, thing })`; `src/api/errors.ts`: `isNotFound(error)`.
- `src/pages/properties/queries.ts` (F2): `usePropertyQuery(propertyId: string)` (query key `["property", propertyId]`), `usePropertyOptions()` (query key `["properties", "options"]`).
- `src/layout/Icon.tsx`: icons `chevronLeft`, `chevronRight`, `search`, `shield`, `photo`.
- `src/layout/nav.ts`: `ROLE_LABELS.applicant = "Applicant"`, `homePath(group: RoleGroup): string`, applicant entries in `MOBILE_TABS` and `SIDEBAR`.
- `src/test/fixtures.ts`: `export type Role`, `export type Schemas = components["schemas"]`; `meFixture` accepts `"applicant"`.
- `src/auth/loginRedirect.ts` (F7): `loginUrl(returnTo?: string): string`; `loginRedirect.go(returnTo?: string)`.
- `src/pages/listings/upload.ts` (F4): `s3Upload.post(upload: Schemas["PresignedPostOut"], file: File, onProgress: (percent: number) => void): Promise<void>`, `UploadError`.
- `src/pages/properties/LandlordPicker.tsx` (F3): `LandlordChoice`, `landlordBody`, `validateLandlord`, `LandlordPicker`.
- `src/pages/tenancies/TenantsEditor.tsx` (F6): `TenantRow`, `newTenantRow`, `rowsFromTenancy`, `toTenantIn`, `validateTenants`, `TenantsEditor`; `src/pages/tenancies/queries.ts` (F6): `useTenancyQuery(tenancyId, enabled?)`, `useMembers()`, `termText(t, formatDate)`.
- `src/pages/listings/queries.ts` (F4): `usePropertyListing(propertyId)`.
- `src/pages/apply/ApplyForm.tsx` (F7): `ApplyValues`, `validateApplication(v, { today, myEmail })`, `MAX_PEOPLE`.
- `src/ui/Card.tsx` (F2): a titled card is a named region (`aria-labelledby` on its `section`).
- Default MSW handlers in `src/test/handlers.ts` returning empty pages: `GET /listings` (F4), `GET /tenancies` (F6), `GET /applications` (F7), so pages that gain cards do not break earlier tests.
- `AppRoutes` (F7) matches `/apply/:slug` first and renders the previous branching in `MainRoutes` for every other path.

## Decisions made while planning

1. **Path parameter names** follow the Foundation style `{<resource>_id}`: `/properties/{property_id}`, `/properties/{property_id}/landlords/{user_id}`, `/tenancies/{tenancy_id}`, `/listings/{listing_id}`, `/listings/{listing_id}/photos/{photo_id}`, `/applications/{application_id}/people/{person_id}/checks/{check_type_key}`, `/people/{user_id}`, `/public/listings/{slug}`, `/apply/{slug}`. Confirmed by the backend planner (part A); the regenerated types still win if anything drifts.
2. **`GET /listings?property_id=`** is read as `Page[ListingOut]`; the listing editor works on the property's one non-closed listing (the DB allows at most one) or offers to create one.
3. **After applying from a user-only session** the user has a new `applicant` membership but no active one. "View my applications" refetches `/me`, switches (`POST /auth/switch-membership`, which accepts membership-less sessions) to the applicant membership whose `agency_name` matches the listing's agency (else the first applicant membership), then navigates to `/my-applications`. The access-changed screen also offers "My applications" when the user has any applicant membership (spec section 4).
4. **Applicant navigation:** sidebar and tabs are "My applications" and "Profile"; `/` sends applicants to `/my-applications` (`homePath`), everyone else to `/home`.
5. **Route skeleton:** F1 adds `/my-applications` to `COMING_SOON_ROUTES`; each later task removes its own paths (`/properties` F2, `/tenancy` F6, `/applications` F5, `/my-applications` F7) from `COMING_SOON_ROUTES` and registers the real page, so no nav link ever leads to "Page not found".
6. **Tenant route** is `/tenancy` (overview clarification 3).
7. **Landlord and tenant pickers** read `GET /members?limit=100` (requires `staff.view`, which both agency roles hold) and filter by role client-side, because the members endpoint has no role filter. "Invite a new person" is always available as the fallback, so agencies with more than 100 members are not blocked.
8. **`archived` filter:** the "Show archived only" checkbox sends `archived=true`; unchecked sends nothing.
9. **Field limits the spec does not state** (reference 40, address lines 200, town 100, person full name 200) are client-side defaults; implementers align them with `maxLength` in the regenerated `openapi.json`.
10. **Photo upload** uses `XMLHttpRequest` multipart POST (for progress), presigned fields first, `Content-Type` added from the file if the presigned fields lack it, the file last. Photos are reordered with "Move up"/"Move down" buttons (keyboard and screen-reader friendly) instead of drag and drop.
11. **Statuses for applicants** are shown as Submitted, Under review, Successful, Unsuccessful, Withdrawn (`StatusBadge audience="applicant"`); staff see Awaiting review, Under review, Approved, Rejected, Withdrawn.
12. **My tenancy** shows the tenant's active tenancies (`GET /tenancies?status=active`); with more than one, a "Tenancy" selector chooses which; the earliest start date is the default.
13. **After approval** the application detail refetches and shows a "View draft tenancy" link (agency) instead of navigating away, so landlords (who cannot open tenancy management) get the same flow.
14. **Erase confirmation** enables the Erase button only when the typed name equals the person's current full name after trimming (case-sensitive); the server re-checks it.
15. **Validation error keys** use the full API `loc` path without `body` (e.g. `joint_applicants.0.email`), so client-side and server-side errors land on the same field.
16. **`/apply/:slug` sits outside the sign-in branches** (F7): the top-level `Routes` matches it before checking `/me`, so the page works signed out and without memberships, and stays mounted (keeping its "Application sent" state) when `/me` changes after submitting.
17. **Cards inside pages never use `Spinner`** (which has `role="status"`), so tests and screen readers can treat `role="status"` as the toast.
18. **Landlord sidebar** keeps the prototype items (no "Applications" item); landlords reach applications from a property's detail page, and `/applications` accepts them.

---
### Task F1: Shared format, form and list helpers, applicant navigation, route skeleton

**Depends on:** -

**Files:**
- Create: `frontend/src/lib/format.ts`, `frontend/src/lib/format.test.ts`, `frontend/src/lib/labels.ts`, `frontend/src/ui/LoadError.tsx`, `frontend/src/lib/validation.ts`, `frontend/src/lib/validation.test.ts`, `frontend/src/lib/useCursorList.ts`, `frontend/src/lib/useCursorList.test.tsx`, `frontend/src/ui/Field.tsx`, `frontend/src/ui/Field.test.tsx`, `frontend/src/ui/StatusBadge.tsx`, `frontend/src/ui/PageHeader.tsx`, `frontend/src/ui/LinkRow.tsx`, `frontend/src/ui/shared.test.tsx`, `frontend/src/api/errors.test.ts`
- Modify: `frontend/src/api/errors.ts`, `frontend/src/ui/index.ts`, `frontend/src/layout/Icon.tsx`, `frontend/src/layout/nav.ts`, `frontend/src/routes.tsx`, `frontend/src/test/fixtures.ts`, `frontend/src/layout/layout.test.tsx`

**Interfaces:**
- Consumes: existing `api`, `unwrap`, `ApiError`, `useAuth`, `@/ui` components, `Icon`, `COMING_SOON_ROUTES`.
- Produces (exact, from the overview contract):
  ```ts
  // src/lib/format.ts
  export function formatMoney(pence: number): string;
  export function formatRent(pence: number, frequency: "monthly" | "weekly"): string;
  export function formatDate(iso: string): string;
  export function poundsToPence(input: string): number | null;
  export function penceToPounds(pence: number): string;          // addition
  export function todayIso(now?: Date): string;                   // addition
  // src/lib/useCursorList.ts
  export function useCursorList<T>(key: unknown[], fetchPage: (cursor: string | null) => Promise<{ items: T[]; next_cursor: string | null }>): {
    items: T[]; isLoading: boolean; error: unknown; hasMore: boolean; loadMore: () => void; isLoadingMore: boolean;
  };
  // src/ui/Field.tsx
  export function TextField(props: { label: string; name: string; value: string; onChange: (v: string) => void; error?: string; type?: string; required?: boolean; maxLength?: number; hint?: string; inputMode?: "text" | "decimal" | "numeric" | "email"; autoComplete?: string }): JSX.Element;
  export function TextArea(props: { label: string; name: string; value: string; onChange: (v: string) => void; error?: string; maxLength?: number; rows?: number; hint?: string; required?: boolean }): JSX.Element;
  export function SelectField(props: { label: string; name: string; value: string; onChange: (v: string) => void; options: { value: string; label: string }[]; error?: string; hint?: string; required?: boolean }): JSX.Element;
  export function DateField(props: { label: string; name: string; value: string; onChange: (v: string) => void; error?: string; min?: string; max?: string; hint?: string; required?: boolean }): JSX.Element;
  export function CheckboxField(props: { label: string; name: string; checked: boolean; onChange: (v: boolean) => void; hint?: string }): JSX.Element;
  export function useFocusFirstError(container: RefObject<HTMLElement>, attempt: number): void;
  export function FormError(props: { error: unknown; fallback: string }): JSX.Element | null;
  // src/ui/StatusBadge.tsx
  export function StatusBadge(props: { status: string; audience?: "staff" | "applicant" }): JSX.Element;
  export function statusLabel(status: string, audience?: "staff" | "applicant"): string;
  // src/ui/PageHeader.tsx, src/ui/LinkRow.tsx
  export function PageHeader(props: { title: string; subtitle?: string; back?: string; actions?: ReactNode }): JSX.Element;
  export function LinkRow(props: { to: string; icon: IconName; title: string; lines: string[]; badge?: ReactNode }): JSX.Element;
  // src/layout/nav.ts
  export type RoleGroup = "agency" | "landlord" | "tenant" | "applicant";
  export function homePath(group: RoleGroup): string;
  // src/api/errors.ts
  export type FieldIssue = { loc: (string | number)[]; msg: string };
  export type FieldErrors = Record<string, string>;
  export function errorText(error: unknown, fallback: string): string;
  export function fieldErrors(error: unknown): FieldErrors;
  export function isNotFound(error: unknown): boolean;
  // src/ui/LoadError.tsx
  export function LoadError(props: { error: unknown; thing: string }): JSX.Element;
  ```

- [ ] **Step 1: Write the failing tests**

`frontend/src/lib/format.test.ts`:
```ts
import { formatDate, formatMoney, formatRent, penceToPounds, poundsToPence, todayIso } from "./format";

test("formatMoney drops pence only when whole pounds", () => {
  expect(formatMoney(185000)).toBe("£1,850");
  expect(formatMoney(185050)).toBe("£1,850.50");
  expect(formatMoney(5)).toBe("£0.05");
  expect(formatMoney(240000000)).toBe("£2,400,000");
});

test("formatRent adds the frequency", () => {
  expect(formatRent(185000, "monthly")).toBe("£1,850 / month");
  expect(formatRent(42500, "weekly")).toBe("£425 / week");
});

test("formatDate formats date-only values without timezone drift", () => {
  expect(formatDate("2026-12-01")).toBe("01 Dec 2026");
  expect(formatDate("2027-09-30")).toBe("30 Sep 2027");
});

test("formatDate shows timestamps in London time", () => {
  // 23:30 UTC on 5 Sep 2026 is 00:30 BST on 6 Sep 2026
  expect(formatDate("2026-09-05T23:30:00Z")).toBe("06 Sep 2026");
  expect(formatDate("2026-12-05T23:30:00Z")).toBe("05 Dec 2026");
  expect(formatDate("not a date")).toBe("not a date");
});

test.each([
  ["1850", 185000],
  ["1,850.50", 185050],
  ["£1,850.5", 185050],
  [" 0.05 ", 5],
  ["425", 42500],
])("poundsToPence(%s) = %s", (input, pence) => {
  expect(poundsToPence(input)).toBe(pence);
});

test.each(["", "abc", "1.234", "-5", "1e3", "12.", "1234567890"])("poundsToPence rejects %s", (input) => {
  expect(poundsToPence(input)).toBeNull();
});

test("penceToPounds is the inverse for form prefill", () => {
  expect(penceToPounds(185000)).toBe("1850");
  expect(penceToPounds(185050)).toBe("1850.50");
  expect(penceToPounds(5)).toBe("0.05");
});

test("todayIso uses the local calendar date", () => {
  expect(todayIso(new Date(2026, 11, 5, 23, 59))).toBe("2026-12-05");
  expect(todayIso(new Date(2027, 0, 9))).toBe("2027-01-09");
});
```

`frontend/src/lib/validation.test.ts`:
```ts
import { isEmail, isUkPostcode, normalisePostcode } from "./validation";

test("isEmail accepts plain addresses only", () => {
  expect(isEmail("sam@example.test")).toBe(true);
  expect(isEmail(" sam@example.test ")).toBe(true);
  expect(isEmail("sam@example")).toBe(false);
  expect(isEmail("sam example@x.test")).toBe(false);
  expect(isEmail("")).toBe(false);
});

test("UK postcodes", () => {
  for (const ok of ["E14 5AB", "e145ab", "SW1A 1AA", "W8 4PT", "M1 1AE", "B33 8TH", "CR2 6XH", "DN55 1PT"]) {
    expect(isUkPostcode(ok)).toBe(true);
  }
  for (const bad of ["", "E14", "12345", "E14 5A", "ZZZZ 1AA"]) {
    expect(isUkPostcode(bad)).toBe(false);
  }
  expect(normalisePostcode("  e14   5ab ")).toBe("E14 5AB");
  expect(normalisePostcode("sw1a1aa")).toBe("SW1A 1AA");
});
```

`frontend/src/api/errors.test.ts`:
```ts
import { ApiError, errorText, fieldErrors, isNotFound } from "./errors";

const validation = new ApiError({
  type: "validation-error",
  title: "Invalid request",
  status: 422,
  errors: [
    { loc: ["body", "lead", "full_name"], msg: "String should have at least 1 character" },
    { loc: ["body", "joint_applicants", 0, "email"], msg: "value is not a valid email address" },
    { loc: ["body", "joint_applicants", 0, "email"], msg: "second message is ignored" },
    { loc: ["query", "limit"], msg: "Input should be less than or equal to 100" },
  ],
});

test("fieldErrors maps loc paths without the body prefix", () => {
  expect(fieldErrors(validation)).toEqual({
    "lead.full_name": "String should have at least 1 character",
    "joint_applicants.0.email": "value is not a valid email address",
    "query.limit": "Input should be less than or equal to 100",
  });
  expect(fieldErrors(new Error("x"))).toEqual({});
  expect(fieldErrors(null)).toEqual({});
});

test("isNotFound only for 404 problems", () => {
  expect(isNotFound(new ApiError({ type: "not-found", title: "Not found", status: 404 }))).toBe(true);
  expect(isNotFound(new ApiError({ type: "forbidden", title: "Forbidden", status: 403 }))).toBe(false);
  expect(isNotFound(new Error("x"))).toBe(false);
});

test("errorText prefers the problem detail and falls back otherwise", () => {
  const conflict = new ApiError({ type: "conflict", title: "Conflict", status: 409, detail: "the last landlord cannot be removed" });
  expect(errorText(conflict, "fallback")).toBe("the last landlord cannot be removed");
  expect(errorText(new Error("boom"), "Could not save")).toBe("Could not save");
});
```

`frontend/src/lib/useCursorList.test.tsx`:
```tsx
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useCursorList } from "./useCursorList";

function Harness({ fetchPage }: { fetchPage: (cursor: string | null) => Promise<{ items: string[]; next_cursor: string | null }> }) {
  const list = useCursorList<string>(["harness"], fetchPage);
  if (list.isLoading) return <p>loading</p>;
  return (
    <div>
      <ul>{list.items.map((i) => <li key={i}>{i}</li>)}</ul>
      {list.hasMore && <button onClick={list.loadMore}>Load more</button>}
    </div>
  );
}

test("loads pages by cursor and stops when next_cursor is null", async () => {
  const seen: (string | null)[] = [];
  const fetchPage = async (cursor: string | null) => {
    seen.push(cursor);
    return cursor === null ? { items: ["a", "b"], next_cursor: "c2" } : { items: ["c"], next_cursor: null };
  };
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Harness fetchPage={fetchPage} />
    </QueryClientProvider>,
  );
  expect(await screen.findByText("a")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Load more" }));
  expect(await screen.findByText("c")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
  expect(seen).toEqual([null, "c2"]);
});
```

`frontend/src/ui/Field.test.tsx`:
```tsx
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
```

`frontend/src/ui/shared.test.tsx`:
```tsx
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
  expect(statusLabel("submitted", "applicant")).toBe("Submitted");
  expect(statusLabel("approved")).toBe("Approved");
});

test("load error distinguishes not found from other failures", () => {
  const { rerender } = render(
    <MemoryRouter><LoadError error={new ApiError({ type: "not-found", title: "Not found", status: 404 })} thing="property" /></MemoryRouter>,
  );
  expect(screen.getByText("Property not found")).toBeInTheDocument();
  rerender(<MemoryRouter><LoadError error={new ApiError({ type: "internal-error", title: "Something went wrong", status: 500 })} thing="property" /></MemoryRouter>);
  expect(screen.getByText("Couldn't load this property")).toBeInTheDocument();
  expect(screen.getByText("Something went wrong")).toBeInTheDocument();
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
```

Append to `frontend/src/layout/layout.test.tsx`:
```tsx
test("applicants get their own navigation and land on My applications", async () => {
  signIn("applicant");
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { name: "My applications" })).toBeInTheDocument();
  const main = screen.getByRole("navigation", { name: "Main" });
  expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual(["My applications", "Profile"]);
  const tabs = screen.getByRole("navigation", { name: "Tabs" });
  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["My applications", "Profile"]);
});

test("other roles still land on home", async () => {
  signIn("landlord");
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { name: /Emma/ })).toBeInTheDocument();
  expect(roleGroup("applicant")).toBe("applicant");
  expect(homePath("applicant")).toBe("/my-applications");
  expect(homePath("agency")).toBe("/home");
});
```
and change its import line to `import { homePath, initials, roleGroup } from "./nav";`.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `npm test`
Expected: FAIL - `Cannot find module './format'`, `'./validation'`, `'./useCursorList'`, `'./Field'`; `errorText`/`fieldErrors` not exported; `StatusBadge`, `PageHeader`, `LinkRow` not exported from `@/ui`; `meFixture("applicant")` is a type error and the applicant test finds no "My applications" heading.

- [ ] **Step 3: Implement**

`frontend/src/api/errors.ts` (replace the file):
```ts
export type FieldIssue = { loc: (string | number)[]; msg: string };
export type FieldErrors = Record<string, string>;

export type Problem = {
  type: string;
  title: string;
  status: number;
  detail?: string | null;
  request_id?: string | null;
  errors?: FieldIssue[];
};

export class ApiError extends Error {
  constructor(public readonly problem: Problem) {
    super(problem.detail || problem.title);
    this.name = "ApiError";
  }
}

function toProblem(error: unknown, response: Response): Problem {
  if (error && typeof error === "object" && "type" in error) {
    const p = error as Partial<Problem>;
    return {
      type: String(p.type),
      title: p.title ?? "Request failed",
      status: p.status ?? response.status,
      detail: p.detail,
      request_id: p.request_id,
      errors: Array.isArray(p.errors) ? p.errors : undefined,
    };
  }
  return { type: "http-error", title: "Request failed", status: response.status };
}

export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.error !== undefined || !result.response.ok) {
    throw new ApiError(toProblem(result.error, result.response));
  }
  return result.data as T;
}

export function errorText(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.problem.status === 404;
}

export function fieldErrors(error: unknown): FieldErrors {
  if (!(error instanceof ApiError) || !error.problem.errors) return {};
  const out: FieldErrors = {};
  for (const issue of error.problem.errors) {
    const path = issue.loc.filter((part, i) => !(i === 0 && part === "body")).join(".");
    if (path && !(path in out)) out[path] = issue.msg;
  }
  return out;
}
```

`frontend/src/lib/format.ts`:
```ts
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WHOLE = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP", minimumFractionDigits: 0, maximumFractionDigits: 0 });
const WITH_PENCE = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP", minimumFractionDigits: 2, maximumFractionDigits: 2 });
const LONDON = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/London", year: "numeric", month: "2-digit", day: "2-digit" });
const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;
const POUNDS = /^(\d{1,9})(?:\.(\d{1,2}))?$/;

export function formatMoney(pence: number): string {
  return pence % 100 === 0 ? WHOLE.format(pence / 100) : WITH_PENCE.format(pence / 100);
}

export function formatRent(pence: number, frequency: "monthly" | "weekly"): string {
  return `${formatMoney(pence)} / ${frequency === "weekly" ? "week" : "month"}`;
}

export function formatDate(iso: string): string {
  let year: number;
  let month: number;
  let day: number;
  const dateOnly = DATE_ONLY.exec(iso);
  if (dateOnly) {
    year = Number(dateOnly[1]);
    month = Number(dateOnly[2]);
    day = Number(dateOnly[3]);
  } else {
    const when = new Date(iso);
    if (Number.isNaN(when.getTime())) return iso;
    const parts = Object.fromEntries(LONDON.formatToParts(when).map((p) => [p.type, p.value]));
    year = Number(parts.year);
    month = Number(parts.month);
    day = Number(parts.day);
  }
  return `${String(day).padStart(2, "0")} ${MONTHS[month - 1]} ${year}`;
}

export function poundsToPence(input: string): number | null {
  const match = POUNDS.exec(input.replace(/[£,\s]/g, ""));
  if (!match) return null;
  return Number(match[1]) * 100 + Number((match[2] ?? "").padEnd(2, "0"));
}

export function penceToPounds(pence: number): string {
  const pounds = Math.floor(pence / 100);
  const rest = pence % 100;
  return rest === 0 ? String(pounds) : `${pounds}.${String(rest).padStart(2, "0")}`;
}

export function todayIso(now: Date = new Date()): string {
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${now.getFullYear()}-${m}-${d}`;
}
```

`frontend/src/lib/labels.ts`:
```ts
export type Option = { value: string; label: string };

export const toOptions = (labels: Record<string, string>): Option[] =>
  Object.entries(labels).map(([value, text]) => ({ value, label: text }));

export function label(labels: Record<string, string>, key: string | null | undefined): string {
  if (!key) return "-";
  return labels[key] ?? key;
}

export const JURISDICTION_LABELS: Record<string, string> = {
  england: "England",
  wales: "Wales",
  scotland: "Scotland",
  northern_ireland: "Northern Ireland",
};

export const PROPERTY_TYPE_LABELS: Record<string, string> = {
  flat: "Flat",
  house: "House",
  maisonette: "Maisonette",
  bungalow: "Bungalow",
  studio: "Studio",
  room: "Room",
  other: "Other",
};

export const FURNISHING_LABELS: Record<string, string> = {
  furnished: "Furnished",
  part_furnished: "Part furnished",
  unfurnished: "Unfurnished",
};

export const APPROVAL_AUTHORITY_LABELS: Record<string, string> = {
  landlord: "Landlord decides applications",
  agency: "Agency decides applications (delegated by the landlord)",
};

export const RENT_FREQUENCY_LABELS: Record<string, string> = { monthly: "Monthly", weekly: "Weekly" };

export const END_REASON_LABELS: Record<string, string> = {
  notice_given: "Notice given",
  fixed_term_ended: "Fixed term ended",
  surrender: "Surrender",
  eviction: "Eviction",
  created_in_error: "Created in error",
  other: "Other",
};

export const EMPLOYMENT_STATUS_LABELS: Record<string, string> = {
  employed: "Employed",
  self_employed: "Self-employed",
  student: "Student",
  retired: "Retired",
  unemployed: "Unemployed",
  other: "Other",
};

export const PERSON_KIND_LABELS: Record<string, string> = {
  lead: "Lead applicant",
  joint_applicant: "Joint applicant",
  occupier: "Adult occupier",
};
```

`frontend/src/lib/validation.ts`:
```ts
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const POSTCODE = /^[A-Z]{1,2}[0-9][A-Z0-9]?[0-9][A-Z]{2}$/;

export function isEmail(value: string): boolean {
  return EMAIL.test(value.trim());
}

export function isUkPostcode(value: string): boolean {
  return POSTCODE.test(value.replace(/\s+/g, "").toUpperCase());
}

export function normalisePostcode(value: string): string {
  const compact = value.replace(/\s+/g, "").toUpperCase();
  return compact.length > 3 ? `${compact.slice(0, -3)} ${compact.slice(-3)}` : compact;
}
```

`frontend/src/lib/useCursorList.ts`:
```ts
import { useInfiniteQuery } from "@tanstack/react-query";

export function useCursorList<T>(
  key: unknown[],
  fetchPage: (cursor: string | null) => Promise<{ items: T[]; next_cursor: string | null }>,
): { items: T[]; isLoading: boolean; error: unknown; hasMore: boolean; loadMore: () => void; isLoadingMore: boolean } {
  const query = useInfiniteQuery({
    queryKey: key,
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => fetchPage(pageParam),
    getNextPageParam: (last) => last.next_cursor ?? null,
  });
  return {
    items: (query.data?.pages ?? []).flatMap((p) => p.items),
    isLoading: query.isPending,
    error: query.error,
    hasMore: query.hasNextPage,
    loadMore: () => void query.fetchNextPage(),
    isLoadingMore: query.isFetchingNextPage,
  };
}
```

`frontend/src/ui/Field.tsx`:
```tsx
import { useEffect, useId, type RefObject } from "react";
import { ApiError, errorText, fieldErrors } from "@/api/errors";

const LABEL = "block text-sm font-semibold text-navy";
const CONTROL = "mt-1 w-full rounded-xl border bg-white px-3 text-sm text-navy focus:outline-none focus:ring-2 focus:ring-primary/40";
const border = (error?: string) => (error ? "border-red-600" : "border-line");

function describe(base: string, hint?: string, error?: string) {
  const hintId = hint ? `${base}-hint` : undefined;
  const errorId = error ? `${base}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(" ") || undefined;
  return { hintId, errorId, describedBy };
}

function Messages({ hint, hintId, error, errorId }: { hint?: string; hintId?: string; error?: string; errorId?: string }) {
  return (
    <>
      {hint && <p id={hintId} className="mt-1 text-xs text-body">{hint}</p>}
      {error && <p id={errorId} className="mt-1 text-xs font-semibold text-red-700">{error}</p>}
    </>
  );
}

type Common = { label: string; name: string; error?: string; hint?: string; required?: boolean };

export function TextField({
  label, name, value, onChange, error, hint, required, type = "text", maxLength, inputMode, autoComplete,
}: Common & { value: string; onChange: (v: string) => void; type?: string; maxLength?: number; inputMode?: "text" | "decimal" | "numeric" | "email"; autoComplete?: string }) {
  const id = useId();
  const { hintId, errorId, describedBy } = describe(id, hint, error);
  return (
    <div>
      <label htmlFor={id} className={LABEL}>{label}</label>
      <input
        id={id}
        name={name}
        type={type}
        value={value}
        required={required}
        maxLength={maxLength}
        inputMode={inputMode}
        autoComplete={autoComplete}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        onChange={(e) => onChange(e.target.value)}
        className={`${CONTROL} h-11 ${border(error)}`}
      />
      <Messages hint={hint} hintId={hintId} error={error} errorId={errorId} />
    </div>
  );
}

export function TextArea({
  label, name, value, onChange, error, hint, required, maxLength, rows = 4,
}: Common & { value: string; onChange: (v: string) => void; maxLength?: number; rows?: number }) {
  const id = useId();
  const shownHint = hint ?? (maxLength ? `${value.length} of ${maxLength} characters` : undefined);
  const { hintId, errorId, describedBy } = describe(id, shownHint, error);
  return (
    <div>
      <label htmlFor={id} className={LABEL}>{label}</label>
      <textarea
        id={id}
        name={name}
        value={value}
        rows={rows}
        required={required}
        maxLength={maxLength}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        onChange={(e) => onChange(e.target.value)}
        className={`${CONTROL} py-2 ${border(error)}`}
      />
      <Messages hint={shownHint} hintId={hintId} error={error} errorId={errorId} />
    </div>
  );
}

export function SelectField({
  label, name, value, onChange, options, error, hint, required,
}: Common & { value: string; onChange: (v: string) => void; options: { value: string; label: string }[] }) {
  const id = useId();
  const { hintId, errorId, describedBy } = describe(id, hint, error);
  return (
    <div>
      <label htmlFor={id} className={LABEL}>{label}</label>
      <select
        id={id}
        name={name}
        value={value}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        onChange={(e) => onChange(e.target.value)}
        className={`${CONTROL} h-11 ${border(error)}`}
      >
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      <Messages hint={hint} hintId={hintId} error={error} errorId={errorId} />
    </div>
  );
}

export function DateField({
  label, name, value, onChange, error, hint, required, min, max,
}: Common & { value: string; onChange: (v: string) => void; min?: string; max?: string }) {
  const id = useId();
  const { hintId, errorId, describedBy } = describe(id, hint, error);
  return (
    <div>
      <label htmlFor={id} className={LABEL}>{label}</label>
      <input
        id={id}
        name={name}
        type="date"
        value={value}
        min={min}
        max={max}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        onChange={(e) => onChange(e.target.value)}
        className={`${CONTROL} h-11 ${border(error)}`}
      />
      <Messages hint={hint} hintId={hintId} error={error} errorId={errorId} />
    </div>
  );
}

export function CheckboxField({ label, name, checked, onChange, hint }: { label: string; name: string; checked: boolean; onChange: (v: boolean) => void; hint?: string }) {
  const id = useId();
  const hintId = hint ? `${id}-hint` : undefined;
  return (
    <div className="flex min-h-11 items-start gap-3 py-2">
      <input
        id={id}
        name={name}
        type="checkbox"
        checked={checked}
        aria-describedby={hintId}
        onChange={(e) => onChange(e.target.checked)}
        className="mt-0.5 h-5 w-5 shrink-0 rounded border-line text-primary focus:ring-2 focus:ring-primary/40"
      />
      <div>
        <label htmlFor={id} className="text-sm font-semibold text-navy">{label}</label>
        {hint && <p id={hintId} className="text-xs text-body">{hint}</p>}
      </div>
    </div>
  );
}

export function useFocusFirstError(container: RefObject<HTMLElement>, attempt: number): void {
  useEffect(() => {
    if (attempt === 0) return;
    container.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  }, [attempt, container]);
}

export function FormError({ error, fallback }: { error: unknown; fallback: string }) {
  if (!error) return null;
  const hasFieldErrors = error instanceof ApiError && Object.keys(fieldErrors(error)).length > 0;
  return (
    <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">
      {hasFieldErrors ? "Check the highlighted fields and try again." : errorText(error, fallback)}
    </p>
  );
}
```

`frontend/src/ui/StatusBadge.tsx`:
```tsx
import { Badge, type BadgeTone } from "./Badge";

type Audience = "staff" | "applicant";

const STAFF: Record<string, [string, BadgeTone]> = {
  occupied: ["Occupied", "green"],
  vacant: ["Vacant", "amber"],
  archived: ["Archived", "gray"],
  draft: ["Draft", "gray"],
  active: ["Active", "green"],
  ended: ["Ended", "gray"],
  published: ["Published", "green"],
  closed: ["Closed", "gray"],
  submitted: ["Awaiting review", "amber"],
  under_review: ["Under review", "blue"],
  approved: ["Approved", "green"],
  rejected: ["Rejected", "red"],
  withdrawn: ["Withdrawn", "gray"],
  pending: ["Pending", "amber"],
  passed: ["Passed", "green"],
  failed: ["Failed", "red"],
  not_required: ["Not required", "gray"],
  ready: ["Ready", "green"],
  removed: ["Removed", "gray"],
};

const APPLICANT: Record<string, [string, BadgeTone]> = {
  submitted: ["Submitted", "blue"],
  under_review: ["Under review", "amber"],
  approved: ["Successful", "green"],
  rejected: ["Unsuccessful", "gray"],
  withdrawn: ["Withdrawn", "gray"],
};

function lookup(status: string, audience: Audience): [string, BadgeTone] {
  const entry = (audience === "applicant" ? APPLICANT[status] : undefined) ?? STAFF[status];
  if (entry) return entry;
  const words = status.replace(/_/g, " ");
  return [words.charAt(0).toUpperCase() + words.slice(1), "gray"];
}

export function statusLabel(status: string, audience: Audience = "staff"): string {
  return lookup(status, audience)[0];
}

export function StatusBadge({ status, audience = "staff" }: { status: string; audience?: Audience }) {
  const [text, tone] = lookup(status, audience);
  return <Badge tone={tone}>{text}</Badge>;
}
```

`frontend/src/ui/PageHeader.tsx`:
```tsx
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Icon } from "@/layout/Icon";

export function PageHeader({ title, subtitle, back, actions }: { title: string; subtitle?: string; back?: string; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-start gap-3">
      {back && (
        <Link to={back} aria-label="Back" className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-line bg-white text-navy hover:bg-surface">
          <Icon name="chevronLeft" />
        </Link>
      )}
      <div className="min-w-0 flex-1">
        <h1 className="text-2xl font-bold text-navy">{title}</h1>
        {subtitle && <p className="text-sm text-body">{subtitle}</p>}
      </div>
      {actions && <div className="flex w-full flex-wrap gap-2 md:w-auto">{actions}</div>}
    </div>
  );
}
```

`frontend/src/ui/LinkRow.tsx`:
```tsx
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Icon, type IconName } from "@/layout/Icon";

export function LinkRow({ to, icon, title, lines, badge }: { to: string; icon: IconName; title: string; lines: string[]; badge?: ReactNode }) {
  return (
    <Link to={to} className="flex items-center gap-3 px-1 py-3 hover:bg-surface focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/40">
      <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-xl bg-primary-soft text-primary-dark" aria-hidden>
        <Icon name={icon} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-semibold text-navy">{title}</span>
        {lines.map((line) => (
          <span key={line} className="block truncate text-xs text-body">{line}</span>
        ))}
        {badge && <span className="mt-1 block">{badge}</span>}
      </span>
      <Icon name="chevronRight" className="h-4 w-4 shrink-0 text-body" />
    </Link>
  );
}
```

`frontend/src/ui/LoadError.tsx`:
```tsx
import { Link } from "react-router-dom";
import { errorText, isNotFound } from "@/api/errors";
import { EmptyState } from "./EmptyState";

export function LoadError({ error, thing }: { error: unknown; thing: string }) {
  if (isNotFound(error)) {
    const title = `${thing.charAt(0).toUpperCase()}${thing.slice(1)} not found`;
    return (
      <EmptyState
        title={title}
        text="It may have been removed, or you may not have access to it."
        action={<Link className="text-sm font-semibold text-primary" to="/">Go to home</Link>}
      />
    );
  }
  return <EmptyState title={`Couldn't load this ${thing}`} text={errorText(error, "Please try again.")} />;
}
```

`frontend/src/ui/index.ts` (replace):
```ts
export { Badge, type BadgeTone } from "./Badge";
export { Button } from "./Button";
export { Card } from "./Card";
export { Dialog } from "./Dialog";
export { EmptyState } from "./EmptyState";
export { CheckboxField, DateField, FormError, SelectField, TextArea, TextField, useFocusFirstError } from "./Field";
export { Hero } from "./Hero";
export { KeyValue } from "./KeyValue";
export { LinkRow } from "./LinkRow";
export { ListRow } from "./ListRow";
export { LoadError } from "./LoadError";
export { PageHeader } from "./PageHeader";
export { Spinner } from "./Spinner";
export { StatusBadge, statusLabel } from "./StatusBadge";
export { ToastProvider, useToast } from "./Toast";
```

`frontend/src/layout/Icon.tsx`: add these entries to `PATHS` (after `team`):
```ts
  chevronLeft: "M15 18l-6-6 6-6",
  chevronRight: "M9 18l6-6-6-6",
  search: "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16M21 21l-4.3-4.3",
  shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z",
  photo: "M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1M3 16l5-5 4 4 3-3 6 6M15.5 9.5h.01",
```

`frontend/src/layout/nav.ts` changes:
```ts
export type RoleGroup = "agency" | "landlord" | "tenant" | "applicant";

export const ROLE_LABELS: Record<string, string> = {
  agency_admin: "Agency admin",
  agency_staff: "Agency staff",
  landlord: "Landlord",
  tenant: "Tenant",
  applicant: "Applicant",
};

export function roleGroup(role: string | null): RoleGroup {
  if (role === "landlord") return "landlord";
  if (role === "tenant") return "tenant";
  if (role === "applicant") return "applicant";
  return "agency";
}

export function homePath(group: RoleGroup): string {
  return group === "applicant" ? "/my-applications" : "/home";
}
```
Add to `MOBILE_TABS` and `SIDEBAR` (both get the same list):
```ts
  applicant: [
    { label: "My applications", to: "/my-applications", icon: "file" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
```
Add to the end of `COMING_SOON_ROUTES`:
```ts
  { path: "/my-applications", title: "My applications" },
```

`frontend/src/routes.tsx`: change the hook line to `const { me, loading, error, retry, role } = useAuth();`, the nav import to `import { COMING_SOON_ROUTES, homePath, roleGroup } from "@/layout/nav";`, and the root redirect to:
```tsx
      <Route path="/" element={<Navigate to={homePath(roleGroup(role))} replace />} />
```

`frontend/src/test/fixtures.ts` (replace the top of the file down to and including `PERMS`):
```ts
import type { Me } from "@/api/client";
import type { components } from "@/api/schema";

export type Schemas = components["schemas"];
export type Role = "agency_admin" | "agency_staff" | "landlord" | "tenant" | "applicant";

const AGENCY_PERMS = [
  "applications.decide", "applications.review", "applications.view", "listings.manage", "people.view",
  "profile.view", "properties.manage", "properties.view", "staff.view", "tenancies.manage", "tenancies.view",
];

const PERMS: Record<Role, string[]> = {
  agency_admin: [...AGENCY_PERMS, "audit.view", "personal_data.erase", "staff.invite", "staff.remove"].sort(),
  agency_staff: AGENCY_PERMS,
  landlord: ["applications.decide", "applications.view", "profile.view", "properties.set_approval", "properties.view", "tenancies.view"],
  tenant: ["profile.view", "tenancies.view"],
  applicant: ["applications.apply", "applications.view", "profile.view"],
};
```
(`meFixture` keeps its body; its `role` parameter is now typed `Role`.) Then append, after `meFixture`, the agency members used by the landlord and tenant pickers in later tasks:
```ts
function member(user_id: string, full_name: string, email: string, role: string, status = "active"): Schemas["MemberOut"] {
  return { membership_id: `m-${user_id}`, user_id, email, full_name, role, status, created_at: "2026-11-01T09:00:00Z" } as Schemas["MemberOut"];
}

export const MEMBERS: Schemas["MemberOut"][] = [
  member("u1", "Emma Carter", "emma.carter@example.test", "agency_admin"),
  member("u-james", "James Anderson", "james@example.test", "landlord"),
  member("u-olivia", "Olivia Brown", "olivia@example.test", "landlord", "pending"),
  member("u-sarah", "Sarah Williams", "sarah@example.test", "tenant"),
  member("u-amelia", "Amelia Grant", "amelia@example.test", "applicant"),
  member("u-gone", "Removed Landlord", "gone@example.test", "landlord", "removed"),
];
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `npm test`
Expected: PASS, including the existing Team, layout, access and auth tests (the permission lists only grew).

- [ ] **Step 5: Gate**

Run: `npm run lint && npm run typecheck && npm run build`
Expected: no lint errors, no type errors, build succeeds.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/lib frontend/src/ui frontend/src/api/errors.ts frontend/src/api/errors.test.ts frontend/src/layout/Icon.tsx frontend/src/layout/nav.ts frontend/src/layout/layout.test.tsx frontend/src/routes.tsx frontend/src/test/fixtures.ts
git commit -m "feat(frontend): shared format, form and list helpers and applicant navigation

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---
### Task F2: Properties list and detail (agency and landlord), approval authority toggle

**Depends on:** F1, B7

**Files:**
- Create: `frontend/src/pages/properties/queries.ts`, `frontend/src/pages/properties/PropertiesList.tsx`, `frontend/src/pages/properties/PropertyDetail.tsx`, `frontend/src/pages/properties/LandlordsCard.tsx`, `frontend/src/pages/properties/ApprovalToggle.tsx`, `frontend/src/pages/properties/properties.test.tsx`
- Modify: `frontend/src/routes.tsx`, `frontend/src/layout/nav.ts` (remove `/properties` from `COMING_SOON_ROUTES`), `frontend/src/test/fixtures.ts`, `frontend/src/api/schema.d.ts` and `frontend/openapi.json` (regenerated)

**Interfaces:**
- Consumes: F1 helpers (`formatRent`, `formatDate`, `label` maps, `useCursorList`, `PageHeader`, `LinkRow`, `StatusBadge`, `LoadError`, `CheckboxField`, `SelectField`, `errorText`); `useAuth().can/role`; `roleGroup`. Backend (B7): `GET /api/v1/properties?q=&occupancy=&archived=&cursor=&limit=` -> `{ items: PropertyListItem[], next_cursor }`; `GET /api/v1/properties/{property_id}` -> `PropertyOut`; `PUT /api/v1/properties/{property_id}/approval-authority` (`ApprovalAuthorityIn`) -> `PropertyOut`.
- Produces:
  - Routes `/properties` (`PropertiesList`) and `/properties/:propertyId` (`PropertyDetail`).
  - `src/pages/properties/queries.ts`: `usePropertyQuery(propertyId: string)` (key `["property", propertyId]`), `usePropertyOptions()` (key `["properties", "options"]`, first 100 non-archived properties as `{ value: id, label: "address_line1, town postcode" }[]`).
  - `LandlordsCard({ property }: { property: Schemas["PropertyOut"] })` (read-only here; F3 adds management).
  - `PropertyDetail` renders cards in this order inside a `md:grid-cols-2` grid: Property details, Current tenancy, Landlords, Application decisions (landlord toggle). F3, F4, F5 and F6 append their own cards to the end of that grid.
  - Query keys: `["properties", {...filters}]`, `["property", id]`.
  - Fixtures: `PROPERTY_LIST`, `LANDLORD_JAMES`, `LANDLORD_OLIVIA`, `propertyFixture(overrides?)`.

- [ ] **Step 1: Regenerate the API types**

Run: `cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json && cd ../frontend && npm run gen:api && grep -c "PropertyListItem\|PropertyOut\|ApprovalAuthorityIn\|LandlordOut\|TenancySummary" src/api/schema.d.ts`
Expected: a count of at least 5. Check the path `"/api/v1/properties/{property_id}"` exists in `schema.d.ts`; if the parameter has another name, use that name in every `params.path` below.

- [ ] **Step 2: Add fixtures**

Append to `frontend/src/test/fixtures.ts`:
```ts
// ---- Properties (F2) ----
export const PROPERTY_LIST: Schemas["PropertyListItem"][] = [
  {
    id: "p-riverside",
    address_line1: "24 Riverside Apartments",
    town: "London",
    postcode: "E14 2AB",
    occupancy: "occupied",
    rent_pence: 185000,
    rent_frequency: "monthly",
    lead_tenant_name: "Sarah Williams",
    archived_at: null,
  },
  {
    id: "p-alder",
    address_line1: "15 Alder Court",
    town: "London",
    postcode: "E14 9XY",
    occupancy: "vacant",
    rent_pence: null,
    rent_frequency: null,
    lead_tenant_name: null,
    archived_at: null,
  },
];

export const LANDLORD_JAMES: Schemas["LandlordOut"] = {
  user_id: "u-james",
  full_name: "James Anderson",
  email: "james@example.test",
  is_primary: true,
  membership_status: "active",
};

export const LANDLORD_OLIVIA: Schemas["LandlordOut"] = {
  user_id: "u-olivia",
  full_name: "Olivia Brown",
  email: "olivia@example.test",
  is_primary: false,
  membership_status: "pending",
};

export function propertyFixture(overrides: Partial<Schemas["PropertyOut"]> = {}): Schemas["PropertyOut"] {
  return {
    id: "p-riverside",
    reference: "RIV-24",
    address_line1: "24 Riverside Apartments",
    address_line2: null,
    town: "London",
    postcode: "E14 2AB",
    jurisdiction: "england",
    property_type: "flat",
    bedrooms: 2,
    bathrooms: 1,
    furnishing: "furnished",
    approval_authority: "landlord",
    archived_at: null,
    occupancy: "occupied",
    current_tenancy: {
      id: "t-riverside",
      status: "active",
      start_date: "2026-12-01",
      end_date: "2027-11-30",
      rent_pence: 185000,
      rent_frequency: "monthly",
      lead_tenant_name: "Sarah Williams",
    },
    landlords: [LANDLORD_JAMES],
    can_manage: true,
    can_set_approval: false,
    ...overrides,
  };
}
```

- [ ] **Step 3: Write the failing tests**

`frontend/src/pages/properties/properties.test.tsx`:
```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, PROPERTY_LIST, propertyFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

function listReturns(items = PROPERTY_LIST, next_cursor: string | null = null) {
  const seen: URLSearchParams[] = [];
  server.use(
    http.get("*/api/v1/properties", ({ request }) => {
      seen.push(new URL(request.url).searchParams);
      return HttpResponse.json({ items, next_cursor });
    }),
  );
  return seen;
}

test("agency sees the prototype property list", async () => {
  signIn("agency_admin");
  listReturns();
  renderWithProviders(<AppRoutes />, { route: "/properties" });
  expect(await screen.findByRole("heading", { level: 1, name: "Properties" })).toBeInTheDocument();
  const occupied = await screen.findByRole("link", { name: /24 Riverside Apartments/ });
  expect(occupied).toHaveAttribute("href", "/properties/p-riverside");
  expect(within(occupied).getByText("London E14 2AB")).toBeInTheDocument();
  expect(within(occupied).getByText("£1,850 / month · Sarah Williams")).toBeInTheDocument();
  expect(within(occupied).getByText("Occupied")).toBeInTheDocument();
  const vacant = screen.getByRole("link", { name: /15 Alder Court/ });
  expect(within(vacant).getByText("No tenant")).toBeInTheDocument();
  expect(within(vacant).getByText("Vacant")).toBeInTheDocument();
  expect(screen.getByText("2 shown")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Add property" })).toHaveAttribute("href", "/properties/new");
});

test("search, occupancy and archived filters are sent to the API", async () => {
  signIn("agency_staff");
  const seen = listReturns();
  renderWithProviders(<AppRoutes />, { route: "/properties" });
  await screen.findByRole("link", { name: /24 Riverside Apartments/ });
  await userEvent.type(screen.getByLabelText("Search properties"), "alder");
  await vi.waitFor(() => expect(seen.at(-1)?.get("q")).toBe("alder"));
  await userEvent.selectOptions(screen.getByLabelText("Occupancy"), "vacant");
  await vi.waitFor(() => expect(seen.at(-1)?.get("occupancy")).toBe("vacant"));
  await userEvent.click(screen.getByLabelText("Show archived only"));
  await vi.waitFor(() => expect(seen.at(-1)?.get("archived")).toBe("true"));
  expect(seen[0].get("q")).toBeNull();
  expect(seen[0].get("archived")).toBeNull();
});

test("landlord sees My properties without management controls", async () => {
  signIn("landlord");
  listReturns([PROPERTY_LIST[0]]);
  renderWithProviders(<AppRoutes />, { route: "/properties" });
  expect(await screen.findByRole("heading", { level: 1, name: "My properties" })).toBeInTheDocument();
  expect(await screen.findByText("1 shown")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Add property" })).toBeNull();
  expect(screen.queryByLabelText("Show archived only")).toBeNull();
});

test("tenants cannot open the properties page", async () => {
  signIn("tenant");
  renderWithProviders(<AppRoutes />, { route: "/properties" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});

test("load more fetches the next page", async () => {
  signIn("agency_admin");
  const cursors: (string | null)[] = [];
  server.use(
    http.get("*/api/v1/properties", ({ request }) => {
      const cursor = new URL(request.url).searchParams.get("cursor");
      cursors.push(cursor);
      return HttpResponse.json(cursor ? { items: [PROPERTY_LIST[1]], next_cursor: null } : { items: [PROPERTY_LIST[0]], next_cursor: "c2" });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties" });
  await screen.findByRole("link", { name: /24 Riverside Apartments/ });
  await userEvent.click(screen.getByRole("button", { name: "Load more" }));
  expect(await screen.findByRole("link", { name: /15 Alder Court/ })).toBeInTheDocument();
  expect(cursors).toEqual([null, "c2"]);
});

test("empty list explains what to do", async () => {
  signIn("agency_admin");
  listReturns([]);
  renderWithProviders(<AppRoutes />, { route: "/properties" });
  expect(await screen.findByText("No properties yet")).toBeInTheDocument();
});

test("agency sees property details, current tenancy and landlords", async () => {
  signIn("agency_admin");
  server.use(http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture())));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByRole("heading", { level: 1, name: "24 Riverside Apartments" })).toBeInTheDocument();
  const details = screen.getByRole("region", { name: "Property details" });
  expect(within(details).getByText("RIV-24")).toBeInTheDocument();
  expect(within(details).getByText("Flat")).toBeInTheDocument();
  expect(within(details).getByText("England")).toBeInTheDocument();
  expect(within(details).getByText("Landlord decides applications")).toBeInTheDocument();
  const tenancy = screen.getByRole("region", { name: "Current tenancy" });
  expect(within(tenancy).getByText("£1,850 / month")).toBeInTheDocument();
  expect(within(tenancy).getByText("01 Dec 2026 to 30 Nov 2027")).toBeInTheDocument();
  expect(within(tenancy).getByText("Sarah Williams")).toBeInTheDocument();
  expect(within(tenancy).getByRole("link", { name: "View tenancy" })).toHaveAttribute("href", "/tenancies/t-riverside");
  const landlords = screen.getByRole("region", { name: "Landlords" });
  expect(within(landlords).getByText("James Anderson")).toBeInTheDocument();
  expect(within(landlords).getByText("Primary")).toBeInTheDocument();
  expect(screen.queryByRole("switch")).toBeNull();
});

test("vacant property shows no current tenancy", async () => {
  signIn("agency_admin");
  server.use(
    http.get("*/api/v1/properties/p-alder", () =>
      HttpResponse.json(propertyFixture({ id: "p-alder", address_line1: "15 Alder Court", occupancy: "vacant", current_tenancy: null })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder" });
  const tenancy = await screen.findByRole("region", { name: "Current tenancy" });
  expect(within(tenancy).getByText("No current tenancy.")).toBeInTheDocument();
  expect(screen.getByText("Vacant")).toBeInTheDocument();
});

test("landlord toggles approval authority", async () => {
  signIn("landlord");
  let body: unknown = null;
  let authority: "landlord" | "agency" = "landlord";
  server.use(
    http.get("*/api/v1/properties/p-riverside", () =>
      HttpResponse.json(propertyFixture({ can_manage: false, can_set_approval: true, approval_authority: authority })),
    ),
    http.put("*/api/v1/properties/p-riverside/approval-authority", async ({ request }) => {
      body = await request.json();
      authority = "agency";
      return HttpResponse.json(propertyFixture({ can_manage: false, can_set_approval: true, approval_authority: "agency" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const toggle = await screen.findByRole("switch", { name: "Let the agency decide applications" });
  expect(toggle).toHaveAttribute("aria-checked", "false");
  expect(screen.queryByRole("link", { name: "View tenancy" })).toBeNull();
  await userEvent.click(toggle);
  expect(body).toEqual({ approval_authority: "agency" });
  expect(await screen.findByRole("status")).toHaveTextContent("Approval authority updated");
  await vi.waitFor(() => expect(screen.getByRole("switch", { name: "Let the agency decide applications" })).toHaveAttribute("aria-checked", "true"));
});

test("unknown property shows not found", async () => {
  signIn("landlord");
  server.use(
    http.get("*/api/v1/properties/nope", () =>
      HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/nope" });
  expect(await screen.findByText("Property not found")).toBeInTheDocument();
});
```

- [ ] **Step 4: Run the tests to verify they fail**

Run: `npx vitest run src/pages/properties`
Expected: FAIL - `/properties` still renders "Coming soon" (no "Properties" list heading or rows) and `/properties/p-riverside` renders "Page not found".

- [ ] **Step 5: Implement**

`frontend/src/pages/properties/queries.ts`:
```ts
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";

export function usePropertyQuery(propertyId: string) {
  return useQuery({
    queryKey: ["property", propertyId],
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/properties/{property_id}", { params: { path: { property_id: propertyId } } })),
  });
}

export function usePropertyOptions() {
  return useQuery({
    queryKey: ["properties", "options"],
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/properties", { params: { query: { limit: 100 } } }));
      return page.items.map((p) => ({ value: p.id, label: `${p.address_line1}, ${p.town} ${p.postcode}` }));
    },
  });
}
```

`frontend/src/pages/properties/PropertiesList.tsx`:
```tsx
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { Icon } from "@/layout/Icon";
import { roleGroup } from "@/layout/nav";
import { formatRent } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, CheckboxField, EmptyState, LinkRow, PageHeader, SelectField, Spinner, StatusBadge } from "@/ui";
import { Forbidden } from "../Forbidden";

type PropertyListItem = components["schemas"]["PropertyListItem"];
type Occupancy = "" | "occupied" | "vacant";

const OCCUPANCY_OPTIONS = [
  { value: "", label: "All" },
  { value: "occupied", label: "Occupied" },
  { value: "vacant", label: "Vacant" },
];

function useDebounced<T>(value: T, ms = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), ms);
    return () => window.clearTimeout(timer);
  }, [value, ms]);
  return debounced;
}

export function rentLine(p: PropertyListItem): string {
  if (p.rent_pence == null || !p.rent_frequency) return "No tenant";
  return `${formatRent(p.rent_pence, p.rent_frequency)} · ${p.lead_tenant_name ?? "No tenant"}`;
}

export function PropertiesList() {
  const { can, role } = useAuth();
  if (!can("properties.view")) return <Forbidden />;
  return <PropertiesListBody landlordView={roleGroup(role) === "landlord"} canManage={can("properties.manage")} />;
}

function PropertiesListBody({ landlordView, canManage }: { landlordView: boolean; canManage: boolean }) {
  const [search, setSearch] = useState("");
  const q = useDebounced(search.trim());
  const [occupancy, setOccupancy] = useState<Occupancy>("");
  const [archivedOnly, setArchivedOnly] = useState(false);

  const list = useCursorList<PropertyListItem>(["properties", { q, occupancy, archivedOnly }], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/properties", {
        params: {
          query: {
            q: q || undefined,
            occupancy: occupancy || undefined,
            archived: archivedOnly ? true : undefined,
            cursor: cursor ?? undefined,
            limit: 25,
          },
        },
      }),
    ),
  );

  return (
    <div className="space-y-4">
      <PageHeader
        title={landlordView ? "My properties" : "Properties"}
        subtitle={list.isLoading ? undefined : `${list.items.length} shown`}
        actions={
          canManage ? (
            <Link to="/properties/new" className="inline-flex h-11 w-full items-center justify-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark md:w-auto">
              Add property
            </Link>
          ) : undefined
        }
      />
      <div className="grid gap-3 md:grid-cols-[1fr_200px] md:items-end">
        <div>
          <label htmlFor="property-search" className="sr-only">Search properties</label>
          <div className="relative">
            <Icon name="search" className="pointer-events-none absolute left-3 top-3 h-5 w-5 text-body" />
            <input
              id="property-search"
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search properties"
              className="h-11 w-full rounded-xl border border-line bg-white pl-10 pr-3 text-sm text-navy focus:outline-none focus:ring-2 focus:ring-primary/40"
            />
          </div>
        </div>
        <SelectField label="Occupancy" name="occupancy" value={occupancy} onChange={(v) => setOccupancy(v as Occupancy)} options={OCCUPANCY_OPTIONS} />
      </div>
      {canManage && <CheckboxField label="Show archived only" name="archived" checked={archivedOnly} onChange={setArchivedOnly} />}
      {list.isLoading ? (
        <Spinner />
      ) : list.error ? (
        <EmptyState title="Couldn't load properties" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState
          title="No properties yet"
          text={canManage ? "Add your first property to start letting it." : "Properties you own will appear here once your agency adds them."}
        />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((p) => (
              <li key={p.id}>
                <LinkRow
                  to={`/properties/${p.id}`}
                  icon="building"
                  title={p.address_line1}
                  lines={[`${p.town} ${p.postcode}`, rentLine(p)]}
                  badge={<StatusBadge status={p.archived_at ? "archived" : p.occupancy} />}
                />
              </li>
            ))}
          </ul>
          {list.hasMore && (
            <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>
              Load more
            </Button>
          )}
        </Card>
      )}
    </div>
  );
}
```

`frontend/src/pages/properties/LandlordsCard.tsx`:
```tsx
import type { components } from "@/api/schema";
import { Badge, Card } from "@/ui";

type PropertyOut = components["schemas"]["PropertyOut"];

export function LandlordsCard({ property }: { property: PropertyOut }) {
  return (
    <Card title="Landlords">
      <ul className="divide-y divide-surface">
        {property.landlords.map((l) => (
          <li key={l.user_id} className="flex flex-wrap items-center gap-2 py-2.5">
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold text-navy">{l.full_name}</p>
              {l.email && <p className="truncate text-xs text-body">{l.email}</p>}
            </div>
            {l.is_primary && <Badge tone="blue">Primary</Badge>}
            {l.membership_status === "pending" && <Badge tone="amber">Invited</Badge>}
          </li>
        ))}
      </ul>
    </Card>
  );
}
```

`frontend/src/pages/properties/ApprovalToggle.tsx`:
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { Card, useToast } from "@/ui";

type PropertyOut = components["schemas"]["PropertyOut"];
type Authority = PropertyOut["approval_authority"];

export function ApprovalToggle({ property }: { property: PropertyOut }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const labelId = useId();
  const descriptionId = useId();
  const delegated = property.approval_authority === "agency";
  const update = useMutation({
    mutationFn: async (approval_authority: Authority) =>
      unwrap(
        await api.PUT("/api/v1/properties/{property_id}/approval-authority", {
          params: { path: { property_id: property.id } },
          body: { approval_authority },
        }),
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["property", property.id] });
      toast.show("Approval authority updated");
    },
    onError: (e) => toast.show(errorText(e, "Could not update approval authority"), "error"),
  });
  return (
    <Card title="Application decisions">
      <div className="flex items-center gap-3">
        <div className="min-w-0 flex-1">
          <p id={labelId} className="text-sm font-semibold text-navy">Let the agency decide applications</p>
          <p id={descriptionId} className="text-xs text-body">
            {delegated
              ? "The agency approves or rejects applications for this property."
              : "You approve or reject applications for this property."}
          </p>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={delegated}
          aria-labelledby={labelId}
          aria-describedby={descriptionId}
          disabled={update.isPending}
          onClick={() => update.mutate(delegated ? "landlord" : "agency")}
          className="flex h-11 w-14 shrink-0 items-center justify-center rounded-xl focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 disabled:opacity-60"
        >
          <span className={`relative inline-flex h-7 w-12 items-center rounded-full transition ${delegated ? "bg-primary" : "bg-line"}`}>
            <span className={`inline-block h-5 w-5 rounded-full bg-white shadow transition ${delegated ? "translate-x-6" : "translate-x-1"}`} />
          </span>
        </button>
      </div>
    </Card>
  );
}
```

`frontend/src/pages/properties/PropertyDetail.tsx`:
```tsx
import { Link, useParams } from "react-router-dom";
import type { components } from "@/api/schema";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatRent } from "@/lib/format";
import { APPROVAL_AUTHORITY_LABELS, FURNISHING_LABELS, JURISDICTION_LABELS, PROPERTY_TYPE_LABELS, label } from "@/lib/labels";
import { Card, KeyValue, LoadError, PageHeader, Spinner, StatusBadge } from "@/ui";
import { Forbidden } from "../Forbidden";
import { ApprovalToggle } from "./ApprovalToggle";
import { LandlordsCard } from "./LandlordsCard";
import { usePropertyQuery } from "./queries";

type PropertyOut = components["schemas"]["PropertyOut"];

export function PropertyDetail() {
  const { propertyId = "" } = useParams();
  const { can } = useAuth();
  if (!can("properties.view")) return <Forbidden />;
  return <PropertyDetailBody propertyId={propertyId} />;
}

function fullAddress(p: PropertyOut): string {
  return [p.address_line1, p.address_line2, p.town, p.postcode].filter(Boolean).join(", ");
}

function CurrentTenancyCard({ property, canOpen }: { property: PropertyOut; canOpen: boolean }) {
  const t = property.current_tenancy;
  return (
    <Card title="Current tenancy">
      {t ? (
        <>
          <KeyValue
            rows={[
              { label: "Rent", value: formatRent(t.rent_pence, t.rent_frequency) },
              { label: "Term", value: `${formatDate(t.start_date)} to ${t.end_date ? formatDate(t.end_date) : "periodic"}` },
              { label: "Lead tenant", value: t.lead_tenant_name ?? "-" },
              { label: "Status", value: <StatusBadge status={t.status} /> },
            ]}
          />
          {canOpen && (
            <Link to={`/tenancies/${t.id}`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
              View tenancy
            </Link>
          )}
        </>
      ) : (
        <p className="text-sm text-body">No current tenancy.</p>
      )}
    </Card>
  );
}

function PropertyDetailBody({ propertyId }: { propertyId: string }) {
  const { can } = useAuth();
  const query = usePropertyQuery(propertyId);
  if (query.isPending) return <Spinner />;
  if (query.isError) return <LoadError error={query.error} thing="property" />;
  const p = query.data;
  return (
    <div className="space-y-4">
      <PageHeader back="/properties" title={p.address_line1} subtitle={`${p.town} ${p.postcode}`} />
      <div className="flex flex-wrap gap-2">
        <StatusBadge status={p.occupancy} />
        {p.archived_at && <StatusBadge status="archived" />}
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <Card title="Property details">
          <KeyValue
            rows={[
              { label: "Reference", value: p.reference || "-" },
              { label: "Address", value: fullAddress(p) },
              { label: "Type", value: label(PROPERTY_TYPE_LABELS, p.property_type) },
              { label: "Bedrooms", value: String(p.bedrooms) },
              { label: "Bathrooms", value: String(p.bathrooms) },
              { label: "Furnishing", value: label(FURNISHING_LABELS, p.furnishing) },
              { label: "Jurisdiction", value: label(JURISDICTION_LABELS, p.jurisdiction) },
              { label: "Applications", value: label(APPROVAL_AUTHORITY_LABELS, p.approval_authority) },
            ]}
          />
        </Card>
        <CurrentTenancyCard property={p} canOpen={can("tenancies.manage")} />
        <LandlordsCard property={p} />
        {p.can_set_approval && <ApprovalToggle property={p} />}
      </div>
    </div>
  );
}
```

`Card` renders `<section>` with an `<h2>`; give it an accessible name so `getByRole("region", { name })` works. In `frontend/src/ui/Card.tsx` replace the component with:
```tsx
import { useId, type ReactNode } from "react";

export function Card({ title, children, className = "" }: { title?: string; children: ReactNode; className?: string }) {
  const headingId = useId();
  return (
    <section aria-labelledby={title ? headingId : undefined} className={`rounded-card border border-line bg-white p-4 ${className}`}>
      {title && <h2 id={headingId} className="mb-3 text-base font-semibold text-navy">{title}</h2>}
      {children}
    </section>
  );
}
```
and add `frontend/src/ui/Card.tsx` to this task's commit.

In `frontend/src/routes.tsx` add the imports
```tsx
import { PropertiesList } from "@/pages/properties/PropertiesList";
import { PropertyDetail } from "@/pages/properties/PropertyDetail";
```
and, inside `<Route element={<AppLayout />}>` after the `/team` route:
```tsx
        <Route path="/properties" element={<PropertiesList />} />
        <Route path="/properties/:propertyId" element={<PropertyDetail />} />
```
In `frontend/src/layout/nav.ts` delete the line `{ path: "/properties", title: "Properties" },` from `COMING_SOON_ROUTES`.

- [ ] **Step 6: Run the tests to verify they pass**

Run: `npx vitest run src/pages/properties && npm test`
Expected: PASS (all suites; the Card change keeps existing tests green because `section` gains only `aria-labelledby`).

- [ ] **Step 7: Gate**

Run: `npm run lint && npm run typecheck && npm run build`
Expected: all pass.

- [ ] **Step 8: Check the layout by eye**

Run the stack (`docker compose up` in the repo root, `npm run dev` here), sign in as the seeded agency admin, add two properties through the API docs page (`http://localhost:8000/docs`) if none exist, and compare `/properties` and `/properties/<id>` at 390x844 and 1280x900 with `/Users/satishvanga/Desktop/Dev/screenshots/mobile-agency-2-properties.png`, `web-agency-02-properties.png` and `web-landlord-02-my-properties.png`. Fix spacing or colour differences in `LinkRow`/`Card`, not with one-off page styles.

- [ ] **Step 9: Commit**

```bash
git add frontend/openapi.json frontend/src/api/schema.d.ts frontend/src/pages/properties frontend/src/ui/Card.tsx frontend/src/routes.tsx frontend/src/layout/nav.ts frontend/src/test/fixtures.ts
git commit -m "feat(frontend): properties list and detail with approval authority toggle

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---
### Task F3: Property create and edit, landlord management, archive

**Depends on:** F2

**Files:**
- Create: `frontend/src/pages/properties/PropertyForm.tsx`, `frontend/src/pages/properties/LandlordPicker.tsx`, `frontend/src/pages/properties/AddLandlordDialog.tsx`, `frontend/src/pages/properties/PropertyActions.tsx`, `frontend/src/pages/properties/property-form.test.tsx`, `frontend/src/pages/properties/landlords.test.tsx`
- Modify: `frontend/src/pages/properties/LandlordsCard.tsx` (management), `frontend/src/pages/properties/PropertyDetail.tsx` (header actions), `frontend/src/routes.tsx`

**Interfaces:**
- Consumes: F1 (`TextField`, `SelectField`, `FormError`, `useFocusFirstError`, `fieldErrors`, `errorText`, `isEmail`, `isUkPostcode`, `normalisePostcode`, label maps, `MEMBERS` fixture); F2 (`usePropertyQuery`, `propertyFixture`, `LANDLORD_JAMES`, `LANDLORD_OLIVIA`, `LandlordsCard`). Backend (B7): `POST /api/v1/properties` (`PropertyIn`) -> `PropertyOut`; `PATCH /api/v1/properties/{property_id}` (`PropertyUpdate`) -> `PropertyOut`; `POST /api/v1/properties/{property_id}/archive`; `POST /api/v1/properties/{property_id}/landlords` (`LandlordAddIn`); `DELETE /api/v1/properties/{property_id}/landlords/{user_id}`; `PUT /api/v1/properties/{property_id}/landlords/{user_id}/primary`. Foundation: `GET /api/v1/members?limit=100` -> `Page[MemberOut]`.
- Produces:
  - Routes `/properties/new` (`PropertyNew`) and `/properties/:propertyId/edit` (`PropertyEdit`), both require `properties.manage`.
  - `LandlordPicker.tsx`: `type LandlordChoice = { mode: "existing"; userId: string } | { mode: "invite"; fullName: string; email: string }`, `EMPTY_LANDLORD`, `landlordBody(c: LandlordChoice): Schemas["LandlordAddIn"]`, `validateLandlord(c: LandlordChoice, prefix: string): FieldErrors`, `LandlordPicker({ value, onChange, errors, prefix, excludeUserIds? })` (members query key `["members", "all"]`).
  - `validateProperty(values: PropertyValues): FieldErrors` exported from `PropertyForm.tsx`.
  - Landlord rows link to `/people/:userId` when the user has `people.view` (page built in F8).

- [ ] **Step 1: Write the failing tests**

`frontend/src/pages/properties/property-form.test.tsx`:
```tsx
import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { MEMBERS, meFixture, propertyFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { validateProperty } from "./PropertyForm";

function signIn(role: Role) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/members", () => HttpResponse.json({ items: MEMBERS, next_cursor: null })),
  );
}

async function fillAddress() {
  await userEvent.type(screen.getByLabelText("Address line 1"), "15 Alder Court");
  await userEvent.type(screen.getByLabelText("Town or city"), "London");
  await userEvent.type(screen.getByLabelText("Postcode"), "e14 9xy");
  await userEvent.clear(screen.getByLabelText("Bedrooms"));
  await userEvent.type(screen.getByLabelText("Bedrooms"), "2");
}

test("validateProperty enforces the API limits", () => {
  const ok = {
    reference: "", address_line1: "1 High Street", address_line2: "", town: "London", postcode: "E14 5AB",
    jurisdiction: "england", property_type: "flat", bedrooms: "0", bathrooms: "20", furnishing: "furnished", approval_authority: "landlord",
  };
  expect(validateProperty(ok)).toEqual({});
  expect(validateProperty({ ...ok, bedrooms: "21", bathrooms: "-1", postcode: "E14", town: " " })).toEqual({
    bedrooms: "Enter a number from 0 to 20",
    bathrooms: "Enter a number from 0 to 20",
    postcode: "Enter a full UK postcode, like E14 5AB",
    town: "Enter the town or city",
  });
});

test("submitting an empty form shows linked errors and focuses the first", async () => {
  signIn("agency_admin");
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  await screen.findByRole("heading", { level: 1, name: "Add property" });
  await userEvent.click(screen.getByRole("button", { name: "Add property" }));
  expect(screen.getByLabelText("Address line 1")).toHaveFocus();
  expect(screen.getByLabelText("Address line 1")).toHaveAccessibleDescription("Enter the first line of the address");
  expect(screen.getByLabelText("Town or city")).toHaveAttribute("aria-invalid", "true");
  expect(screen.getByLabelText("Postcode")).toHaveAccessibleDescription("Enter a full UK postcode, like E14 5AB");
  expect(screen.getByLabelText("Existing landlord")).toHaveAccessibleDescription("Choose a landlord");
});

test("creates a property with an existing landlord and delegated approval", async () => {
  signIn("agency_staff");
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/properties", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(propertyFixture({ id: "p-new", address_line1: "15 Alder Court" }), { status: 201 });
    }),
    http.get("*/api/v1/properties/p-new", () => HttpResponse.json(propertyFixture({ id: "p-new", address_line1: "15 Alder Court" }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  await screen.findByRole("heading", { level: 1, name: "Add property" });
  await fillAddress();
  await userEvent.selectOptions(screen.getByLabelText("Furnishing"), "unfurnished");
  await screen.findByRole("option", { name: "James Anderson (james@example.test)" });
  expect(screen.queryByRole("option", { name: /Sarah Williams/ })).toBeNull();
  expect(screen.queryByRole("option", { name: /Removed Landlord/ })).toBeNull();
  await userEvent.selectOptions(screen.getByLabelText("Existing landlord"), "u-james");
  await userEvent.selectOptions(screen.getByLabelText("Who decides applications"), "agency");
  await userEvent.click(screen.getByRole("button", { name: "Add property" }));
  expect(await screen.findByRole("heading", { level: 1, name: "15 Alder Court" })).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("Property added");
  expect(body).toEqual({
    reference: null,
    address_line1: "15 Alder Court",
    address_line2: null,
    town: "London",
    postcode: "E14 9XY",
    jurisdiction: "england",
    property_type: "flat",
    bedrooms: 2,
    bathrooms: 1,
    furnishing: "unfurnished",
    approval_authority: "agency",
    landlord: { user_id: "u-james", invite: null },
  });
});

test("can invite a new landlord while creating", async () => {
  signIn("agency_admin");
  let body: { landlord?: unknown } = {};
  server.use(
    http.post("*/api/v1/properties", async ({ request }) => {
      body = (await request.json()) as { landlord?: unknown };
      return HttpResponse.json(propertyFixture({ id: "p-new" }), { status: 201 });
    }),
    http.get("*/api/v1/properties/p-new", () => HttpResponse.json(propertyFixture({ id: "p-new" }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  await screen.findByRole("heading", { level: 1, name: "Add property" });
  await fillAddress();
  await userEvent.selectOptions(screen.getByLabelText("How to add the landlord"), "invite");
  await userEvent.type(screen.getByLabelText("Landlord's full name"), "Noah Bennett");
  await userEvent.type(screen.getByLabelText("Landlord's email"), "not-an-email");
  await userEvent.click(screen.getByRole("button", { name: "Add property" }));
  expect(screen.getByLabelText("Landlord's email")).toHaveFocus();
  await userEvent.clear(screen.getByLabelText("Landlord's email"));
  await userEvent.type(screen.getByLabelText("Landlord's email"), "noah@example.test");
  await userEvent.click(screen.getByRole("button", { name: "Add property" }));
  await screen.findByRole("status");
  expect(body.landlord).toEqual({ user_id: null, invite: { full_name: "Noah Bennett", email: "noah@example.test" } });
});

test("server validation errors land on the matching field", async () => {
  signIn("agency_admin");
  server.use(
    http.post("*/api/v1/properties", () =>
      HttpResponse.json(
        { type: "validation-error", title: "Invalid request", status: 422, errors: [{ loc: ["body", "address_line1"], msg: "Address is too long" }] },
        { status: 422 },
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  await screen.findByRole("heading", { level: 1, name: "Add property" });
  await fillAddress();
  await screen.findByRole("option", { name: "James Anderson (james@example.test)" });
  await userEvent.selectOptions(screen.getByLabelText("Existing landlord"), "u-james");
  await userEvent.click(screen.getByRole("button", { name: "Add property" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Check the highlighted fields and try again.");
  expect(screen.getByLabelText("Address line 1")).toHaveAccessibleDescription("Address is too long");
  await vi.waitFor(() => expect(screen.getByLabelText("Address line 1")).toHaveFocus());
});

test("edit form is prefilled and sends a PATCH without landlord or approval fields", async () => {
  signIn("agency_admin");
  let body: unknown = null;
  server.use(
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture())),
    http.patch("*/api/v1/properties/p-riverside", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(propertyFixture({ town: "Greenwich" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside/edit" });
  expect(await screen.findByLabelText("Address line 1")).toHaveValue("24 Riverside Apartments");
  expect(screen.queryByLabelText("Who decides applications")).toBeNull();
  const town = screen.getByLabelText("Town or city");
  fireEvent.change(town, { target: { value: "Greenwich" } });
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Property updated");
  expect(body).toEqual({
    reference: "RIV-24",
    address_line1: "24 Riverside Apartments",
    address_line2: null,
    town: "Greenwich",
    postcode: "E14 2AB",
    jurisdiction: "england",
    property_type: "flat",
    bedrooms: 2,
    bathrooms: 1,
    furnishing: "furnished",
  });
});

test("landlords cannot open the create form", async () => {
  signIn("landlord");
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});
```

`frontend/src/pages/properties/landlords.test.tsx`:
```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { LANDLORD_JAMES, LANDLORD_OLIVIA, MEMBERS, meFixture, propertyFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function setup(role: Role, overrides: Parameters<typeof propertyFixture>[0] = {}) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/members", () => HttpResponse.json({ items: MEMBERS, next_cursor: null })),
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture(overrides))),
  );
}

test("agency adds an existing landlord from a dialog", async () => {
  setup("agency_admin");
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/properties/p-riverside/landlords", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(propertyFixture({ landlords: [LANDLORD_JAMES, LANDLORD_OLIVIA] }), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Add landlord" }));
  const dialog = screen.getByRole("dialog", { name: "Add a landlord" });
  expect(within(dialog).queryByRole("option", { name: /James Anderson/ })).toBeNull();
  await within(dialog).findByRole("option", { name: "Olivia Brown (olivia@example.test)" });
  await userEvent.selectOptions(within(dialog).getByLabelText("Existing landlord"), "u-olivia");
  await userEvent.click(within(dialog).getByRole("button", { name: "Add landlord" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Landlord added");
  expect(body).toEqual({ user_id: "u-olivia", invite: null });
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("agency makes another landlord primary", async () => {
  setup("agency_admin", { landlords: [LANDLORD_JAMES, LANDLORD_OLIVIA] });
  let called = "";
  server.use(
    http.put("*/api/v1/properties/p-riverside/landlords/:userId/primary", ({ params }) => {
      called = String(params.userId);
      return HttpResponse.json(propertyFixture());
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByText("Invited")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Make James Anderson the primary landlord" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Make Olivia Brown the primary landlord" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Primary landlord updated");
  expect(called).toBe("u-olivia");
});

test("removing a landlord is confirmed and server refusals are shown", async () => {
  setup("agency_admin", { landlords: [LANDLORD_JAMES, LANDLORD_OLIVIA] });
  server.use(
    http.delete("*/api/v1/properties/p-riverside/landlords/u-olivia", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "the last landlord cannot be removed" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Remove Olivia Brown" }));
  const dialog = screen.getByRole("dialog", { name: "Remove Olivia Brown?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("the last landlord cannot be removed");
});

test("the only landlord cannot be removed", async () => {
  setup("agency_admin");
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByText("A property always needs at least one landlord.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Remove / })).toBeNull();
});

test("landlord names link to the person record for agency staff", async () => {
  setup("agency_staff");
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByRole("link", { name: "James Anderson" })).toHaveAttribute("href", "/people/u-james");
});

test("landlords see the list but no management controls", async () => {
  setup("landlord", { can_manage: false, landlords: [LANDLORD_JAMES, LANDLORD_OLIVIA] });
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByText("Olivia Brown")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "James Anderson" })).toBeNull();
  for (const name of ["Add landlord", "Remove Olivia Brown", "Make Olivia Brown the primary landlord", "Archive"]) {
    expect(screen.queryByRole("button", { name })).toBeNull();
  }
  expect(screen.queryByRole("link", { name: "Edit" })).toBeNull();
});

test("archive is confirmed and refusals stay in the dialog", async () => {
  setup("agency_admin");
  server.use(
    http.post("*/api/v1/properties/p-riverside/archive", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "the property has an active tenancy" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByRole("link", { name: "Edit" })).toHaveAttribute("href", "/properties/p-riverside/edit");
  await userEvent.click(screen.getByRole("button", { name: "Archive" }));
  const dialog = screen.getByRole("dialog", { name: "Archive this property?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Archive property" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("the property has an active tenancy");
});

test("archive succeeds", async () => {
  setup("agency_admin", { current_tenancy: null, occupancy: "vacant" });
  let archived = false;
  server.use(
    http.post("*/api/v1/properties/p-riverside/archive", () => {
      archived = true;
      return HttpResponse.json(propertyFixture({ archived_at: "2026-12-12T10:00:00Z" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Archive" }));
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Archive property" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Property archived");
  expect(archived).toBe(true);
});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `npx vitest run src/pages/properties`
Expected: FAIL - `Cannot find module './PropertyForm'`; `/properties/new` renders the property detail page for id `new` (no "Add property" heading); no "Add landlord", "Edit" or "Archive" controls.

- [ ] **Step 3: Implement**

`frontend/src/pages/properties/LandlordPicker.tsx`:
```tsx
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap, type FieldErrors } from "@/api/errors";
import { isEmail } from "@/lib/validation";
import { SelectField, TextField } from "@/ui";

type LandlordAddIn = components["schemas"]["LandlordAddIn"];

export type LandlordChoice = { mode: "existing"; userId: string } | { mode: "invite"; fullName: string; email: string };
export const EMPTY_LANDLORD: LandlordChoice = { mode: "existing", userId: "" };

export function landlordBody(c: LandlordChoice): LandlordAddIn {
  return c.mode === "existing"
    ? { user_id: c.userId, invite: null }
    : { user_id: null, invite: { full_name: c.fullName.trim(), email: c.email.trim() } };
}

export function validateLandlord(c: LandlordChoice, prefix: string): FieldErrors {
  const p = prefix ? `${prefix}.` : "";
  if (c.mode === "existing") return c.userId ? {} : { [`${p}user_id`]: "Choose a landlord" };
  const errors: FieldErrors = {};
  if (!c.fullName.trim()) errors[`${p}invite.full_name`] = "Enter the landlord's full name";
  if (!isEmail(c.email)) errors[`${p}invite.email`] = "Enter a valid email address, like name@example.com";
  return errors;
}

export function useAgencyMembers() {
  return useQuery({
    queryKey: ["members", "all"],
    queryFn: async () => unwrap(await api.GET("/api/v1/members", { params: { query: { limit: 100 } } })).items,
  });
}

export function LandlordPicker({
  value, onChange, errors, prefix, excludeUserIds = [],
}: { value: LandlordChoice; onChange: (c: LandlordChoice) => void; errors: FieldErrors; prefix: string; excludeUserIds?: string[] }) {
  const members = useAgencyMembers();
  const p = prefix ? `${prefix}.` : "";
  const landlords = (members.data ?? []).filter(
    (m) => m.role === "landlord" && m.status !== "removed" && !excludeUserIds.includes(m.user_id),
  );
  const placeholder = members.isPending ? "Loading landlords" : landlords.length > 0 ? "Choose a landlord" : "No landlords yet - invite one instead";
  return (
    <fieldset className="space-y-3">
      <legend className="text-sm font-semibold text-navy">Landlord</legend>
      <SelectField
        label="How to add the landlord"
        name={`${p}mode`}
        value={value.mode}
        onChange={(mode) => onChange(mode === "invite" ? { mode: "invite", fullName: "", email: "" } : { mode: "existing", userId: "" })}
        options={[
          { value: "existing", label: "Choose an existing landlord" },
          { value: "invite", label: "Invite a new landlord" },
        ]}
      />
      {value.mode === "existing" ? (
        <SelectField
          label="Existing landlord"
          name={`${p}user_id`}
          value={value.userId}
          onChange={(userId) => onChange({ mode: "existing", userId })}
          options={[{ value: "", label: placeholder }, ...landlords.map((m) => ({ value: m.user_id, label: `${m.full_name} (${m.email})` }))]}
          error={errors[`${p}user_id`]}
          required
        />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          <TextField
            label="Landlord's full name"
            name={`${p}invite.full_name`}
            value={value.fullName}
            onChange={(fullName) => onChange({ ...value, fullName })}
            error={errors[`${p}invite.full_name`]}
            maxLength={200}
            autoComplete="off"
            required
          />
          <TextField
            label="Landlord's email"
            name={`${p}invite.email`}
            type="email"
            inputMode="email"
            value={value.email}
            onChange={(email) => onChange({ ...value, email })}
            error={errors[`${p}invite.email`]}
            hint="They will get an invitation to sign in."
            autoComplete="off"
            required
          />
        </div>
      )}
    </fieldset>
  );
}
```

`frontend/src/pages/properties/PropertyForm.tsx`:
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import {
  APPROVAL_AUTHORITY_LABELS, FURNISHING_LABELS, JURISDICTION_LABELS, PROPERTY_TYPE_LABELS, toOptions,
} from "@/lib/labels";
import { isUkPostcode, normalisePostcode } from "@/lib/validation";
import { Button, Card, FormError, LoadError, PageHeader, SelectField, Spinner, TextField, useFocusFirstError, useToast } from "@/ui";
import { Forbidden } from "../Forbidden";
import { EMPTY_LANDLORD, LandlordPicker, landlordBody, validateLandlord, type LandlordChoice } from "./LandlordPicker";
import { usePropertyQuery } from "./queries";

type PropertyIn = components["schemas"]["PropertyIn"];
type PropertyOut = components["schemas"]["PropertyOut"];
type PropertyUpdate = components["schemas"]["PropertyUpdate"];

export type PropertyValues = {
  reference: string;
  address_line1: string;
  address_line2: string;
  town: string;
  postcode: string;
  jurisdiction: string;
  property_type: string;
  bedrooms: string;
  bathrooms: string;
  furnishing: string;
  approval_authority: string;
};

const EMPTY: PropertyValues = {
  reference: "", address_line1: "", address_line2: "", town: "", postcode: "", jurisdiction: "england",
  property_type: "flat", bedrooms: "1", bathrooms: "1", furnishing: "furnished", approval_authority: "landlord",
};

const ROOMS = /^\d{1,2}$/;

export function validateProperty(v: PropertyValues): FieldErrors {
  const errors: FieldErrors = {};
  if (!v.address_line1.trim()) errors.address_line1 = "Enter the first line of the address";
  if (!v.town.trim()) errors.town = "Enter the town or city";
  if (!isUkPostcode(v.postcode)) errors.postcode = "Enter a full UK postcode, like E14 5AB";
  for (const key of ["bedrooms", "bathrooms"] as const) {
    if (!ROOMS.test(v[key]) || Number(v[key]) > 20) errors[key] = "Enter a number from 0 to 20";
  }
  return errors;
}

function fromProperty(p: PropertyOut): PropertyValues {
  return {
    reference: p.reference ?? "",
    address_line1: p.address_line1,
    address_line2: p.address_line2 ?? "",
    town: p.town,
    postcode: p.postcode,
    jurisdiction: p.jurisdiction,
    property_type: p.property_type,
    bedrooms: String(p.bedrooms),
    bathrooms: String(p.bathrooms),
    furnishing: p.furnishing,
    approval_authority: p.approval_authority,
  };
}

function baseBody(v: PropertyValues) {
  return {
    reference: v.reference.trim() || null,
    address_line1: v.address_line1.trim(),
    address_line2: v.address_line2.trim() || null,
    town: v.town.trim(),
    postcode: normalisePostcode(v.postcode),
    jurisdiction: v.jurisdiction as PropertyIn["jurisdiction"],
    property_type: v.property_type as PropertyIn["property_type"],
    bedrooms: Number(v.bedrooms),
    bathrooms: Number(v.bathrooms),
    furnishing: v.furnishing as PropertyIn["furnishing"],
  };
}

export function PropertyNew() {
  const { can } = useAuth();
  if (!can("properties.manage")) return <Forbidden />;
  return (
    <div className="space-y-4">
      <PageHeader back="/properties" title="Add property" />
      <PropertyForm mode="create" initial={EMPTY} />
    </div>
  );
}

export function PropertyEdit() {
  const { propertyId = "" } = useParams();
  const { can } = useAuth();
  if (!can("properties.manage")) return <Forbidden />;
  return <PropertyEditBody propertyId={propertyId} />;
}

function PropertyEditBody({ propertyId }: { propertyId: string }) {
  const query = usePropertyQuery(propertyId);
  if (query.isPending) return <Spinner />;
  if (query.isError) return <LoadError error={query.error} thing="property" />;
  return (
    <div className="space-y-4">
      <PageHeader back={`/properties/${propertyId}`} title="Edit property" subtitle={query.data.address_line1} />
      <PropertyForm mode="edit" propertyId={propertyId} initial={fromProperty(query.data)} />
    </div>
  );
}

function PropertyForm({ mode, initial, propertyId = "" }: { mode: "create" | "edit"; initial: PropertyValues; propertyId?: string }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();
  const formRef = useRef<HTMLFormElement>(null);
  const [values, setValues] = useState(initial);
  const [landlord, setLandlord] = useState<LandlordChoice>(EMPTY_LANDLORD);
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);

  const set = (key: keyof PropertyValues) => (v: string) => setValues((prev) => ({ ...prev, [key]: v }));

  const save = useMutation({
    mutationFn: async (): Promise<PropertyOut> => {
      if (mode === "create") {
        const body: PropertyIn = {
          ...baseBody(values),
          approval_authority: values.approval_authority as PropertyIn["approval_authority"],
          landlord: landlordBody(landlord),
        };
        return unwrap(await api.POST("/api/v1/properties", { body }));
      }
      const body: PropertyUpdate = baseBody(values);
      return unwrap(await api.PATCH("/api/v1/properties/{property_id}", { params: { path: { property_id: propertyId } }, body }));
    },
    onSuccess: async (p) => {
      await queryClient.invalidateQueries({ queryKey: ["properties"] });
      await queryClient.invalidateQueries({ queryKey: ["property", p.id] });
      toast.show(mode === "create" ? "Property added" : "Property updated");
      navigate(`/properties/${p.id}`);
    },
    onError: () => setAttempt((a) => a + 1),
  });

  const errors: FieldErrors = { ...fieldErrors(save.error), ...clientErrors };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = { ...validateProperty(values), ...(mode === "create" ? validateLandlord(landlord, "landlord") : {}) };
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    save.mutate();
  };

  return (
    <form ref={formRef} noValidate onSubmit={submit} className="space-y-4">
      <Card title="Address">
        <div className="grid gap-3 md:grid-cols-2">
          <TextField label="Address line 1" name="address_line1" value={values.address_line1} onChange={set("address_line1")} error={errors.address_line1} maxLength={200} autoComplete="address-line1" required />
          <TextField label="Address line 2 (optional)" name="address_line2" value={values.address_line2} onChange={set("address_line2")} error={errors.address_line2} maxLength={200} autoComplete="address-line2" />
          <TextField label="Town or city" name="town" value={values.town} onChange={set("town")} error={errors.town} maxLength={100} autoComplete="address-level2" required />
          <TextField label="Postcode" name="postcode" value={values.postcode} onChange={set("postcode")} error={errors.postcode} maxLength={10} autoComplete="postal-code" required />
          <SelectField label="Jurisdiction" name="jurisdiction" value={values.jurisdiction} onChange={set("jurisdiction")} options={toOptions(JURISDICTION_LABELS)} error={errors.jurisdiction} hint="Decides which legal checks apply, for example Right to Rent in England." />
          <TextField label="Your reference (optional)" name="reference" value={values.reference} onChange={set("reference")} error={errors.reference} maxLength={40} hint="Your agency's own reference for this property." />
        </div>
      </Card>
      <Card title="About the property">
        <div className="grid gap-3 md:grid-cols-2">
          <SelectField label="Property type" name="property_type" value={values.property_type} onChange={set("property_type")} options={toOptions(PROPERTY_TYPE_LABELS)} error={errors.property_type} />
          <SelectField label="Furnishing" name="furnishing" value={values.furnishing} onChange={set("furnishing")} options={toOptions(FURNISHING_LABELS)} error={errors.furnishing} />
          <TextField label="Bedrooms" name="bedrooms" value={values.bedrooms} onChange={set("bedrooms")} error={errors.bedrooms} inputMode="numeric" maxLength={2} required />
          <TextField label="Bathrooms" name="bathrooms" value={values.bathrooms} onChange={set("bathrooms")} error={errors.bathrooms} inputMode="numeric" maxLength={2} required />
        </div>
      </Card>
      {mode === "create" && (
        <Card title="Landlord and applications">
          <div className="space-y-4">
            <LandlordPicker value={landlord} onChange={setLandlord} errors={errors} prefix="landlord" />
            <SelectField
              label="Who decides applications"
              name="approval_authority"
              value={values.approval_authority}
              onChange={set("approval_authority")}
              options={toOptions(APPROVAL_AUTHORITY_LABELS)}
              error={errors.approval_authority}
              hint="Choose the agency only if the landlord has agreed to delegate decisions. Afterwards only the landlord can change this."
            />
          </div>
        </Card>
      )}
      <FormError error={save.error} fallback="Could not save the property. Please try again." />
      <div className="flex flex-col-reverse gap-2 md:flex-row md:justify-end">
        <Link
          to={mode === "create" ? "/properties" : `/properties/${propertyId}`}
          className="inline-flex h-11 items-center justify-center rounded-xl border border-line bg-white px-4 text-sm font-semibold text-navy hover:bg-surface"
        >
          Cancel
        </Link>
        <Button type="submit" loading={save.isPending}>{mode === "create" ? "Add property" : "Save changes"}</Button>
      </div>
    </form>
  );
}
```

`frontend/src/pages/properties/AddLandlordDialog.tsx`:
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { Button, Dialog, FormError, useToast } from "@/ui";
import { EMPTY_LANDLORD, LandlordPicker, landlordBody, validateLandlord, type LandlordChoice } from "./LandlordPicker";

type PropertyOut = components["schemas"]["PropertyOut"];

export function AddLandlordDialog({ open, property, onClose }: { open: boolean; property: PropertyOut; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [choice, setChoice] = useState<LandlordChoice>(EMPTY_LANDLORD);
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});

  const add = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/properties/{property_id}/landlords", {
          params: { path: { property_id: property.id } },
          body: landlordBody(choice),
        }),
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["property", property.id] });
      toast.show("Landlord added");
      close();
    },
  });

  function close() {
    setChoice(EMPTY_LANDLORD);
    setClientErrors({});
    add.reset();
    onClose();
  }

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateLandlord(choice, "");
    setClientErrors(found);
    if (Object.keys(found).length === 0) add.mutate();
  };

  return (
    <Dialog open={open} title="Add a landlord" onClose={close}>
      <form noValidate onSubmit={submit} className="space-y-3">
        <LandlordPicker
          value={choice}
          onChange={setChoice}
          errors={{ ...fieldErrors(add.error), ...clientErrors }}
          prefix=""
          excludeUserIds={property.landlords.map((l) => l.user_id)}
        />
        <FormError error={add.error} fallback="Could not add the landlord" />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={close}>Cancel</Button>
          <Button type="submit" loading={add.isPending}>Add landlord</Button>
        </div>
      </form>
    </Dialog>
  );
}
```

`frontend/src/pages/properties/LandlordsCard.tsx` (replace):
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { Badge, Button, Card, Dialog, useToast } from "@/ui";
import { AddLandlordDialog } from "./AddLandlordDialog";

type PropertyOut = components["schemas"]["PropertyOut"];
type LandlordOut = components["schemas"]["LandlordOut"];

export function LandlordsCard({ property }: { property: PropertyOut }) {
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const [toRemove, setToRemove] = useState<LandlordOut | null>(null);
  const manage = property.can_manage;
  const onlyOne = property.landlords.length <= 1;
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["property", property.id] });

  const makePrimary = useMutation({
    mutationFn: async (userId: string) =>
      unwrap(
        await api.PUT("/api/v1/properties/{property_id}/landlords/{user_id}/primary", {
          params: { path: { property_id: property.id, user_id: userId } },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Primary landlord updated");
    },
    onError: (e) => toast.show(errorText(e, "Could not change the primary landlord"), "error"),
  });

  const remove = useMutation({
    mutationFn: async (userId: string) =>
      unwrap(
        await api.DELETE("/api/v1/properties/{property_id}/landlords/{user_id}", {
          params: { path: { property_id: property.id, user_id: userId } },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Landlord removed");
    },
    onError: (e) => toast.show(errorText(e, "Could not remove the landlord"), "error"),
    onSettled: () => setToRemove(null),
  });

  return (
    <Card title="Landlords">
      <ul className="divide-y divide-surface">
        {property.landlords.map((l) => (
          <li key={l.user_id} className="flex flex-col gap-2 py-2.5 md:flex-row md:items-center">
            <div className="flex min-w-0 flex-1 items-center gap-2">
              <div className="min-w-0 flex-1">
                {can("people.view") ? (
                  <Link to={`/people/${l.user_id}`} className="block truncate text-sm font-semibold text-primary">{l.full_name}</Link>
                ) : (
                  <p className="truncate text-sm font-semibold text-navy">{l.full_name}</p>
                )}
                {l.email && <p className="truncate text-xs text-body">{l.email}</p>}
              </div>
              {l.is_primary && <Badge tone="blue">Primary</Badge>}
              {l.membership_status === "pending" && <Badge tone="amber">Invited</Badge>}
            </div>
            {manage && (!l.is_primary || !onlyOne) && (
              <div className="flex shrink-0 justify-end gap-2">
                {!l.is_primary && (
                  <Button
                    variant="ghost"
                    aria-label={`Make ${l.full_name} the primary landlord`}
                    loading={makePrimary.isPending && makePrimary.variables === l.user_id}
                    onClick={() => makePrimary.mutate(l.user_id)}
                  >
                    Make primary
                  </Button>
                )}
                {!onlyOne && (
                  <Button variant="destructive" aria-label={`Remove ${l.full_name}`} onClick={() => setToRemove(l)}>
                    Remove
                  </Button>
                )}
              </div>
            )}
          </li>
        ))}
      </ul>
      {manage && onlyOne && <p className="mt-2 text-xs text-body">A property always needs at least one landlord.</p>}
      {manage && (
        <>
          <Button variant="secondary" className="mt-3 w-full md:w-auto" onClick={() => setAdding(true)}>Add landlord</Button>
          <AddLandlordDialog open={adding} property={property} onClose={() => setAdding(false)} />
          <Dialog
            open={toRemove !== null}
            title={`Remove ${toRemove?.full_name ?? ""}?`}
            onClose={() => setToRemove(null)}
            actions={
              <>
                <Button variant="secondary" onClick={() => setToRemove(null)}>Cancel</Button>
                <Button variant="destructive" loading={remove.isPending} onClick={() => toRemove && remove.mutate(toRemove.user_id)}>Remove</Button>
              </>
            }
          >
            They will no longer be a landlord of this property. Their account and history are kept.
          </Dialog>
        </>
      )}
    </Card>
  );
}
```

`frontend/src/pages/properties/PropertyActions.tsx`:
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { Button, Dialog, useToast } from "@/ui";

type PropertyOut = components["schemas"]["PropertyOut"];

export function PropertyActions({ property }: { property: PropertyOut }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [confirming, setConfirming] = useState(false);
  const archive = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/properties/{property_id}/archive", { params: { path: { property_id: property.id } } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["properties"] });
      await queryClient.invalidateQueries({ queryKey: ["property", property.id] });
      setConfirming(false);
      toast.show("Property archived");
    },
  });
  const close = () => {
    archive.reset();
    setConfirming(false);
  };
  return (
    <>
      <Link
        to={`/properties/${property.id}/edit`}
        className="inline-flex h-11 flex-1 items-center justify-center rounded-xl border border-line bg-white px-4 text-sm font-semibold text-navy hover:bg-surface md:flex-none"
      >
        Edit
      </Link>
      {!property.archived_at && (
        <Button variant="destructive" className="flex-1 md:flex-none" onClick={() => setConfirming(true)}>Archive</Button>
      )}
      <Dialog
        open={confirming}
        title="Archive this property?"
        onClose={close}
        actions={
          <>
            <Button variant="secondary" onClick={close}>Cancel</Button>
            <Button variant="destructive" loading={archive.isPending} onClick={() => archive.mutate()}>Archive property</Button>
          </>
        }
      >
        <p>Archived properties are hidden from the list and kept for your records.</p>
        <p className="mt-2">You can't archive a property with a draft or active tenancy or a published listing.</p>
        {archive.error != null && (
          <p role="alert" className="mt-3 rounded-xl bg-red-50 px-3 py-2 font-medium text-red-700">
            {errorText(archive.error, "Could not archive the property")}
          </p>
        )}
      </Dialog>
    </>
  );
}
```

In `frontend/src/pages/properties/PropertyDetail.tsx` add `import { PropertyActions } from "./PropertyActions";` and change the header line to:
```tsx
      <PageHeader
        back="/properties"
        title={p.address_line1}
        subtitle={`${p.town} ${p.postcode}`}
        actions={p.can_manage ? <PropertyActions property={p} /> : undefined}
      />
```

In `frontend/src/routes.tsx` add `import { PropertyEdit, PropertyNew } from "@/pages/properties/PropertyForm";` and, before the `/properties/:propertyId` route:
```tsx
        <Route path="/properties/new" element={<PropertyNew />} />
        <Route path="/properties/:propertyId/edit" element={<PropertyEdit />} />
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `npx vitest run src/pages/properties && npm test`
Expected: PASS.

- [ ] **Step 5: Gate**

Run: `npm run lint && npm run typecheck && npm run build`
Expected: all pass.

- [ ] **Step 6: Check by eye and by keyboard**

With the stack running, at 390x844 and 1280x900: create a property (both landlord modes), edit it, add, make primary and remove a landlord, archive. Do the whole flow with the keyboard only (Tab, Shift+Tab, Enter, Space, Escape) and confirm focus returns to the triggering button after each dialog closes.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/pages/properties frontend/src/routes.tsx
git commit -m "feat(frontend): property create and edit, landlord management and archive

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---
### Task F4: Listing editor with photo upload

**Depends on:** F2, B9

**Files:**
- Create: `frontend/src/pages/listings/queries.ts`, `frontend/src/pages/listings/ListingEditor.tsx`, `frontend/src/pages/listings/ListingForm.tsx`, `frontend/src/pages/listings/PublishPanel.tsx`, `frontend/src/pages/listings/PhotoManager.tsx`, `frontend/src/pages/listings/upload.ts`, `frontend/src/pages/listings/ListingCard.tsx`, `frontend/src/pages/listings/listing.test.tsx`, `frontend/src/pages/listings/upload.test.ts`
- Modify: `frontend/src/pages/properties/PropertyDetail.tsx` (append `ListingCard`), `frontend/src/routes.tsx`, `frontend/src/test/handlers.ts`, `frontend/src/test/fixtures.ts`, `frontend/src/api/schema.d.ts` and `frontend/openapi.json` (regenerated)

**Interfaces:**
- Consumes: F1 helpers; F2 `usePropertyQuery`, `propertyFixture`. Backend (B9): `GET /api/v1/listings?property_id=&status=` -> `Page[ListingOut]`; `POST /api/v1/properties/{property_id}/listing` (`ListingIn`) -> `ListingOut`; `PATCH /api/v1/listings/{listing_id}` (`ListingUpdate`) -> `ListingOut`; `POST /api/v1/listings/{listing_id}/publish`, `POST /api/v1/listings/{listing_id}/close`; `POST /api/v1/listings/{listing_id}/photos` -> `PhotoUploadOut`; `POST /api/v1/listings/{listing_id}/photos/{photo_id}/complete` -> `PhotoOut` (422 when the image is invalid); `PUT /api/v1/listings/{listing_id}/photos/order` (`PhotoOrderIn`); `DELETE /api/v1/listings/{listing_id}/photos/{photo_id}`.
- Produces:
  - Route `/properties/:propertyId/listing` (`ListingEditor`, requires `listings.manage`).
  - `usePropertyListing(propertyId: string)` in `src/pages/listings/queries.ts` (key `["listings", { property_id }]`, returns the non-closed `ListingOut` or `null`).
  - `s3Upload.post(upload: Schemas["PresignedPostOut"], file: File, onProgress: (percent: number) => void): Promise<void>` and `class UploadError extends Error` in `src/pages/listings/upload.ts`.
  - `ListingCard({ propertyId })` on the property detail page for users with `listings.manage`.
  - Default MSW handler `GET */api/v1/listings` -> empty page (so other pages' tests that render `PropertyDetail` stay green).
  - Fixtures: `PHOTO_1`, `PHOTO_2`, `listingFixture(overrides?)`, `ALDER`.

- [ ] **Step 1: Regenerate the API types**

Run: `cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json && cd ../frontend && npm run gen:api && grep -c "ListingOut\|PhotoOut\|PhotoUploadOut\|PresignedPostOut\|PhotoOrderIn" src/api/schema.d.ts`
Expected: at least 5. Confirm the paths listed under Interfaces exist in `schema.d.ts` and adjust parameter names below if they differ.

- [ ] **Step 2: Add fixtures and the default handler**

Append to `frontend/src/test/fixtures.ts`:
```ts
// ---- Listings (F4) ----
export const ALDER = propertyFixture({
  id: "p-alder",
  address_line1: "15 Alder Court",
  postcode: "E14 9XY",
  occupancy: "vacant",
  current_tenancy: null,
});

export const PHOTO_1: Schemas["PhotoOut"] = {
  id: "ph-1",
  position: 0,
  status: "ready",
  width: 1600,
  height: 1067,
  thumb_url: "https://bucket.test/private/ph-1/thumb.webp",
  large_url: "https://bucket.test/private/ph-1/large.webp",
};

export const PHOTO_2: Schemas["PhotoOut"] = {
  id: "ph-2",
  position: 1,
  status: "ready",
  width: 1600,
  height: 1200,
  thumb_url: "https://bucket.test/private/ph-2/thumb.webp",
  large_url: "https://bucket.test/private/ph-2/large.webp",
};

export function listingFixture(overrides: Partial<Schemas["ListingOut"]> = {}): Schemas["ListingOut"] {
  return {
    id: "l-alder",
    property_id: "p-alder",
    property_address: "15 Alder Court, London E14 9XY",
    slug: "k3J9xQ2mP0aZ",
    status: "draft",
    headline: "Bright two-bed flat near the river",
    description: "A bright flat with a balcony and river views, five minutes from the station.",
    area_label: "Canary Wharf",
    rent_pence: 145000,
    rent_frequency: "monthly",
    available_from: "2027-01-15",
    accepting_applications: true,
    published_at: null,
    closed_at: null,
    photos: [PHOTO_1, PHOTO_2],
    apply_path: "/apply/k3J9xQ2mP0aZ",
    ...overrides,
  };
}
```

In `frontend/src/test/handlers.ts` add to the `handlers` array:
```ts
  http.get("*/api/v1/listings", () => HttpResponse.json({ items: [], next_cursor: null })),
```

- [ ] **Step 3: Write the failing tests**

`frontend/src/pages/listings/upload.test.ts`:
```ts
import { s3Upload, UploadError } from "./upload";

class FakeXhr {
  static last: FakeXhr | null = null;
  method = "";
  url = "";
  body: FormData | null = null;
  status = 0;
  upload: { onprogress: ((e: { lengthComputable: boolean; loaded: number; total: number }) => void) | null } = { onprogress: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  open(method: string, url: string) {
    this.method = method;
    this.url = url;
  }
  send(body: FormData) {
    this.body = body;
    FakeXhr.last = this;
  }
}

beforeEach(() => vi.stubGlobal("XMLHttpRequest", FakeXhr));
afterEach(() => vi.unstubAllGlobals());

const file = new File(["abc"], "kitchen.jpg", { type: "image/jpeg" });

test("posts the presigned fields, the content type and then the file", async () => {
  const progress: number[] = [];
  const done = s3Upload.post({ url: "https://bucket.test/", fields: { key: "uploads/a/ph-3", policy: "p", "x-amz-signature": "s" } }, file, (p) => progress.push(p));
  const xhr = FakeXhr.last!;
  expect(xhr.method).toBe("POST");
  expect(xhr.url).toBe("https://bucket.test/");
  expect([...xhr.body!.keys()]).toEqual(["key", "policy", "x-amz-signature", "Content-Type", "file"]);
  expect(xhr.body!.get("Content-Type")).toBe("image/jpeg");
  xhr.upload.onprogress?.({ lengthComputable: true, loaded: 50, total: 200 });
  xhr.status = 204;
  xhr.onload?.();
  await done;
  expect(progress).toEqual([25, 100]);
});

test("does not add Content-Type when the presigned fields already have it", async () => {
  const done = s3Upload.post({ url: "https://bucket.test/", fields: { key: "k", "Content-Type": "image/jpeg" } }, file, () => {});
  const xhr = FakeXhr.last!;
  expect([...xhr.body!.keys()]).toEqual(["key", "Content-Type", "file"]);
  xhr.status = 204;
  xhr.onload?.();
  await done;
});

test("rejects on an error status or a network error", async () => {
  const denied = s3Upload.post({ url: "https://bucket.test/", fields: {} }, file, () => {});
  FakeXhr.last!.status = 403;
  FakeXhr.last!.onload?.();
  await expect(denied).rejects.toBeInstanceOf(UploadError);
  const offline = s3Upload.post({ url: "https://bucket.test/", fields: {} }, file, () => {});
  FakeXhr.last!.onerror?.();
  await expect(offline).rejects.toBeInstanceOf(UploadError);
});
```

`frontend/src/pages/listings/listing.test.tsx`:
```tsx
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { ALDER, listingFixture, meFixture, PHOTO_1, PHOTO_2, type Role, type Schemas } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { s3Upload } from "./upload";

afterEach(() => vi.restoreAllMocks());

function setup(role: Role, listing: Schemas["ListingOut"] | null) {
  const state = { listing };
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/properties/p-alder", () => HttpResponse.json(ALDER)),
    http.get("*/api/v1/listings", ({ request }) => {
      expect(new URL(request.url).searchParams.get("property_id")).toBe("p-alder");
      return HttpResponse.json({ items: state.listing ? [state.listing] : [], next_cursor: null });
    }),
  );
  return state;
}

test("landlords cannot open the listing editor", async () => {
  setup("landlord", null);
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});

test("creates a draft listing after client-side validation", async () => {
  const state = setup("agency_staff", null);
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/properties/p-alder/listing", async ({ request }) => {
      body = await request.json();
      state.listing = listingFixture({ photos: [] });
      return HttpResponse.json(state.listing, { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  expect(await screen.findByRole("heading", { level: 1, name: "Listing" })).toBeInTheDocument();
  expect(screen.getByText("15 Alder Court, London E14 9XY")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Create draft listing" }));
  expect(screen.getByLabelText("Headline")).toHaveFocus();
  expect(screen.getByLabelText("Rent (£)")).toHaveAccessibleDescription("Enter the rent in pounds, like 1450");
  expect(screen.getByLabelText("Available from")).toHaveAttribute("aria-invalid", "true");

  await userEvent.type(screen.getByLabelText("Headline"), "Bright two-bed flat near the river");
  await userEvent.type(screen.getByLabelText("Description"), "A bright flat with a balcony.");
  await userEvent.type(screen.getByLabelText("Area shown to applicants"), "Canary Wharf");
  await userEvent.type(screen.getByLabelText("Rent (£)"), "1,450");
  fireEvent.change(screen.getByLabelText("Available from"), { target: { value: "2027-01-15" } });
  await userEvent.click(screen.getByRole("button", { name: "Create draft listing" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Draft listing created");
  expect(body).toEqual({
    headline: "Bright two-bed flat near the river",
    description: "A bright flat with a balcony.",
    area_label: "Canary Wharf",
    rent_pence: 145000,
    rent_frequency: "monthly",
    available_from: "2027-01-15",
    accepting_applications: true,
  });
  expect(await screen.findByRole("region", { name: "Photos" })).toBeInTheDocument();
  expect(screen.getByText("No photos yet. Add at least one before publishing.")).toBeInTheDocument();
});

test("edits a draft and shows publish refusals", async () => {
  setup("agency_admin", listingFixture());
  let patch: unknown = null;
  server.use(
    http.patch("*/api/v1/listings/l-alder", async ({ request }) => {
      patch = await request.json();
      return HttpResponse.json(listingFixture({ rent_pence: 150000 }));
    }),
    http.post("*/api/v1/listings/l-alder/publish", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "the property is not vacant on the available date" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  const rent = await screen.findByLabelText("Rent (£)");
  expect(rent).toHaveValue("1450");
  await userEvent.clear(rent);
  await userEvent.type(rent, "1500");
  await userEvent.click(screen.getByRole("button", { name: "Save listing" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Listing saved");
  expect(patch).toMatchObject({ rent_pence: 150000, headline: "Bright two-bed flat near the river" });

  const status = screen.getByRole("region", { name: "Status" });
  expect(within(status).getByText("Draft")).toBeInTheDocument();
  await userEvent.click(within(status).getByRole("button", { name: "Publish listing" }));
  expect(await within(status).findByRole("alert")).toHaveTextContent("the property is not vacant on the available date");
});

test("published listing shows and copies the apply link, and can be closed", async () => {
  const user = userEvent.setup();
  const state = setup("agency_admin", listingFixture({ status: "published", published_at: "2026-12-10T09:00:00Z" }));
  let closed = false;
  server.use(
    http.post("*/api/v1/listings/l-alder/close", () => {
      closed = true;
      state.listing = null;
      return HttpResponse.json(listingFixture({ status: "closed" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  const status = await screen.findByRole("region", { name: "Status" });
  expect(within(status).getByText("Published")).toBeInTheDocument();
  expect(within(status).getByText("Published 10 Dec 2026")).toBeInTheDocument();
  const link = within(status).getByLabelText("Apply link") as HTMLInputElement;
  expect(link.value).toMatch(/\/apply\/k3J9xQ2mP0aZ$/);
  expect(link).toHaveAttribute("readonly");
  await user.click(within(status).getByRole("button", { name: "Copy apply link" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Apply link copied");
  expect(await navigator.clipboard.readText()).toBe(link.value);

  await user.click(within(status).getByRole("button", { name: "Close listing" }));
  const dialog = screen.getByRole("dialog", { name: "Close this listing?" });
  await user.click(within(dialog).getByRole("button", { name: "Close listing" }));
  await vi.waitFor(() => expect(closed).toBe(true));
  expect(await screen.findByRole("button", { name: "Create draft listing" })).toBeInTheDocument();
});

test("uploads a photo with progress and completes it", async () => {
  const user = userEvent.setup();
  const state = setup("agency_admin", listingFixture({ photos: [PHOTO_1] }));
  const post = vi.spyOn(s3Upload, "post").mockImplementation(async (_upload, _file, onProgress) => {
    onProgress(40);
    onProgress(100);
  });
  let completed = false;
  const photo3: Schemas["PhotoOut"] = { ...PHOTO_2, id: "ph-3", position: 1 };
  server.use(
    http.post("*/api/v1/listings/l-alder/photos", () =>
      HttpResponse.json({ photo_id: "ph-3", upload: { url: "https://bucket.test/", fields: { key: "uploads/a/ph-3" } } }, { status: 201 }),
    ),
    http.post("*/api/v1/listings/l-alder/photos/ph-3/complete", () => {
      completed = true;
      state.listing = listingFixture({ photos: [PHOTO_1, photo3] });
      return HttpResponse.json(photo3);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  await user.upload(await screen.findByLabelText("Add photos"), new File(["x"], "kitchen.jpg", { type: "image/jpeg" }));
  expect(await screen.findByText("Uploaded")).toBeInTheDocument();
  expect(post).toHaveBeenCalledWith({ url: "https://bucket.test/", fields: { key: "uploads/a/ph-3" } }, expect.any(File), expect.any(Function));
  expect(completed).toBe(true);
  expect(await screen.findByRole("img", { name: "Photo 2" })).toHaveAttribute("src", PHOTO_2.thumb_url);
});

test("rejects wrong types and oversized files before calling the API", async () => {
  const user = userEvent.setup({ applyAccept: false });
  setup("agency_admin", listingFixture());
  const post = vi.spyOn(s3Upload, "post");
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  const big = new File(["x"], "huge.jpg", { type: "image/jpeg" });
  Object.defineProperty(big, "size", { value: 10485761 });
  await user.upload(await screen.findByLabelText("Add photos"), [new File(["x"], "notes.pdf", { type: "application/pdf" }), big]);
  const alerts = await screen.findAllByRole("alert");
  expect(alerts.map((a) => a.textContent)).toEqual([
    "notes.pdf: Only JPEG, PNG or WebP images can be uploaded.",
    "huge.jpg: This file is larger than 10 MB.",
  ]);
  expect(post).not.toHaveBeenCalled();
});

test("an invalid image reported by the server is shown against the file", async () => {
  const user = userEvent.setup();
  setup("agency_admin", listingFixture());
  vi.spyOn(s3Upload, "post").mockResolvedValue(undefined);
  server.use(
    http.post("*/api/v1/listings/l-alder/photos", () =>
      HttpResponse.json({ photo_id: "ph-9", upload: { url: "https://bucket.test/", fields: {} } }, { status: 201 }),
    ),
    http.post("*/api/v1/listings/l-alder/photos/ph-9/complete", () =>
      HttpResponse.json({ type: "validation-error", title: "Invalid image", status: 422 }, { status: 422 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  await user.upload(await screen.findByLabelText("Add photos"), new File(["x"], "fake.png", { type: "image/png" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("fake.png: This file isn't a valid JPEG, PNG or WebP image.");
});

test("photos are reordered with buttons and deleted after confirmation", async () => {
  setup("agency_admin", listingFixture());
  let order: unknown = null;
  let deleted = "";
  server.use(
    http.put("*/api/v1/listings/l-alder/photos/order", async ({ request }) => {
      order = await request.json();
      return new HttpResponse(null, { status: 204 });
    }),
    http.delete("*/api/v1/listings/l-alder/photos/:photoId", ({ params }) => {
      deleted = String(params.photoId);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder/listing" });
  expect(await screen.findByRole("button", { name: "Move photo 1 earlier" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Move photo 2 later" })).toBeDisabled();
  await userEvent.click(screen.getByRole("button", { name: "Move photo 2 earlier" }));
  await vi.waitFor(() => expect(order).toEqual({ photo_ids: ["ph-2", "ph-1"] }));
  await userEvent.click(screen.getByRole("button", { name: "Delete photo 1" }));
  await userEvent.click(within(screen.getByRole("dialog", { name: "Delete this photo?" })).getByRole("button", { name: "Delete photo" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Photo deleted");
  expect(deleted).toBe("ph-1");
});

test("property detail shows the listing card to agency users", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/properties/p-alder", () => HttpResponse.json(ALDER)),
    http.get("*/api/v1/listings", () => HttpResponse.json({ items: [listingFixture({ status: "published" })], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder" });
  const card = await screen.findByRole("region", { name: "Listing" });
  expect(await within(card).findByText("Published")).toBeInTheDocument();
  expect(within(card).getByText("£1,450 / month")).toBeInTheDocument();
  expect(within(card).getByRole("link", { name: "Manage listing" })).toHaveAttribute("href", "/properties/p-alder/listing");
});
```

- [ ] **Step 4: Run the tests to verify they fail**

Run: `npx vitest run src/pages/listings`
Expected: FAIL - `Cannot find module './upload'`; `/properties/p-alder/listing` renders "Page not found"; no "Listing" card on the property page.

- [ ] **Step 5: Implement**

`frontend/src/pages/listings/upload.ts`:
```ts
import type { components } from "@/api/schema";

type PresignedPostOut = components["schemas"]["PresignedPostOut"];

export class UploadError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "UploadError";
  }
}

export const s3Upload = {
  post(upload: PresignedPostOut, file: File, onProgress: (percent: number) => void): Promise<void> {
    return new Promise((resolve, reject) => {
      const form = new FormData();
      for (const [name, value] of Object.entries(upload.fields)) form.append(name, value);
      if (!("Content-Type" in upload.fields)) form.append("Content-Type", file.type);
      form.append("file", file); // S3 ignores every field after the file, so it goes last
      const xhr = new XMLHttpRequest();
      xhr.open("POST", upload.url);
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable && e.total > 0) onProgress(Math.round((e.loaded / e.total) * 100));
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          onProgress(100);
          resolve();
        } else {
          reject(new UploadError(`upload failed with status ${xhr.status}`));
        }
      };
      xhr.onerror = () => reject(new UploadError("upload failed"));
      xhr.send(form);
    });
  },
};
```

`frontend/src/pages/listings/queries.ts`:
```ts
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";

export function usePropertyListing(propertyId: string) {
  return useQuery({
    queryKey: ["listings", { property_id: propertyId }],
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/listings", { params: { query: { property_id: propertyId } } }));
      return page.items.find((l) => l.status !== "closed") ?? null;
    },
  });
}
```

`frontend/src/pages/listings/ListingForm.tsx`:
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { penceToPounds, poundsToPence } from "@/lib/format";
import { RENT_FREQUENCY_LABELS, toOptions } from "@/lib/labels";
import { Button, Card, CheckboxField, DateField, FormError, SelectField, TextArea, TextField, useFocusFirstError, useToast } from "@/ui";

type ListingOut = components["schemas"]["ListingOut"];
type ListingIn = components["schemas"]["ListingIn"];

type Values = {
  headline: string;
  description: string;
  area_label: string;
  rent: string;
  rent_frequency: string;
  available_from: string;
  accepting_applications: boolean;
};

export function validateListing(v: Values): FieldErrors {
  const errors: FieldErrors = {};
  if (!v.headline.trim()) errors.headline = "Enter a headline";
  if (!v.description.trim()) errors.description = "Enter a description";
  if (!v.area_label.trim()) errors.area_label = "Enter the area, for example Canary Wharf";
  const pence = poundsToPence(v.rent);
  if (pence === null || pence <= 0) errors.rent_pence = "Enter the rent in pounds, like 1450";
  if (!v.available_from) errors.available_from = "Choose the date the property is available from";
  return errors;
}

function initial(listing: ListingOut | null): Values {
  return listing
    ? {
        headline: listing.headline,
        description: listing.description,
        area_label: listing.area_label,
        rent: penceToPounds(listing.rent_pence),
        rent_frequency: listing.rent_frequency,
        available_from: listing.available_from,
        accepting_applications: listing.accepting_applications,
      }
    : { headline: "", description: "", area_label: "", rent: "", rent_frequency: "monthly", available_from: "", accepting_applications: true };
}

export function ListingForm({ propertyId, listing }: { propertyId: string; listing: ListingOut | null }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const formRef = useRef<HTMLFormElement>(null);
  const [values, setValues] = useState<Values>(() => initial(listing));
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);
  const set = <K extends keyof Values>(key: K) => (v: Values[K]) => setValues((prev) => ({ ...prev, [key]: v }));

  const save = useMutation({
    mutationFn: async () => {
      const body: ListingIn = {
        headline: values.headline.trim(),
        description: values.description.trim(),
        area_label: values.area_label.trim(),
        rent_pence: poundsToPence(values.rent) ?? 0,
        rent_frequency: values.rent_frequency as ListingIn["rent_frequency"],
        available_from: values.available_from,
        accepting_applications: values.accepting_applications,
      };
      if (listing) {
        return unwrap(await api.PATCH("/api/v1/listings/{listing_id}", { params: { path: { listing_id: listing.id } }, body }));
      }
      return unwrap(await api.POST("/api/v1/properties/{property_id}/listing", { params: { path: { property_id: propertyId } }, body }));
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["listings"] });
      toast.show(listing ? "Listing saved" : "Draft listing created");
    },
    onError: () => setAttempt((a) => a + 1),
  });

  const errors: FieldErrors = { ...fieldErrors(save.error), ...clientErrors };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateListing(values);
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    save.mutate();
  };

  return (
    <form ref={formRef} noValidate onSubmit={submit}>
      <Card title="Listing details">
        <div className="grid gap-3 md:grid-cols-2">
          <div className="md:col-span-2">
            <TextField label="Headline" name="headline" value={values.headline} onChange={set("headline")} error={errors.headline} maxLength={120} required />
          </div>
          <div className="md:col-span-2">
            <TextArea label="Description" name="description" value={values.description} onChange={set("description")} error={errors.description} maxLength={5000} rows={6} required />
          </div>
          <TextField label="Area shown to applicants" name="area_label" value={values.area_label} onChange={set("area_label")} error={errors.area_label} maxLength={80} hint="The street address is never shown publicly." required />
          <DateField label="Available from" name="available_from" value={values.available_from} onChange={set("available_from")} error={errors.available_from} required />
          <TextField label="Rent (£)" name="rent" value={values.rent} onChange={set("rent")} error={errors.rent_pence} inputMode="decimal" maxLength={13} required />
          <SelectField label="Rent is paid" name="rent_frequency" value={values.rent_frequency} onChange={set("rent_frequency")} options={toOptions(RENT_FREQUENCY_LABELS)} error={errors.rent_frequency} />
          <div className="md:col-span-2">
            <CheckboxField
              label="Accepting applications"
              name="accepting_applications"
              checked={values.accepting_applications}
              onChange={set("accepting_applications")}
              hint="Turn off to keep the listing visible but stop new applications."
            />
          </div>
        </div>
        <div className="mt-4 space-y-3">
          <FormError error={save.error} fallback="Could not save the listing. Please try again." />
          <Button type="submit" className="w-full md:w-auto" loading={save.isPending}>{listing ? "Save listing" : "Create draft listing"}</Button>
        </div>
      </Card>
    </form>
  );
}
```

`frontend/src/pages/listings/PublishPanel.tsx`:
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { formatDate } from "@/lib/format";
import { Button, Card, Dialog, StatusBadge, useToast } from "@/ui";

type ListingOut = components["schemas"]["ListingOut"];

export function PublishPanel({ listing }: { listing: ListingOut }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const linkId = useId();
  const [confirmClose, setConfirmClose] = useState(false);
  const applyUrl = `${window.location.origin}${listing.apply_path}`;
  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: ["listings"] });
    await queryClient.invalidateQueries({ queryKey: ["property", listing.property_id] });
  };

  const publish = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/listings/{listing_id}/publish", { params: { path: { listing_id: listing.id } } })),
    onSuccess: async () => {
      await refresh();
      toast.show("Listing published");
    },
  });

  const close = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/listings/{listing_id}/close", { params: { path: { listing_id: listing.id } } })),
    onSuccess: async () => {
      setConfirmClose(false);
      await refresh();
      toast.show("Listing closed");
    },
    onError: (e) => {
      setConfirmClose(false);
      toast.show(errorText(e, "Could not close the listing"), "error");
    },
  });

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(applyUrl);
      toast.show("Apply link copied");
    } catch {
      toast.show("Couldn't copy. Select the link and copy it instead.", "error");
    }
  };

  return (
    <Card title="Status">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={listing.status} />
        {listing.published_at && <span className="text-xs text-body">Published {formatDate(listing.published_at)}</span>}
      </div>
      {listing.status === "draft" && (
        <div className="mt-3 space-y-3">
          <p className="text-sm text-body">Publish when the details and at least one photo are ready. The apply link starts working once the listing is published.</p>
          {publish.error != null && (
            <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">
              {errorText(publish.error, "Could not publish the listing")}
            </p>
          )}
          <Button className="w-full md:w-auto" loading={publish.isPending} onClick={() => publish.mutate()}>Publish listing</Button>
        </div>
      )}
      {listing.status === "published" && (
        <div className="mt-3 space-y-3">
          <div>
            <label htmlFor={linkId} className="block text-sm font-semibold text-navy">Apply link</label>
            <input
              id={linkId}
              readOnly
              value={applyUrl}
              onFocus={(e) => e.currentTarget.select()}
              className="mt-1 h-11 w-full rounded-xl border border-line bg-surface px-3 text-sm text-navy"
            />
            <p className="mt-1 text-xs text-body">Share this link with people who want to apply.</p>
          </div>
          <div className="flex flex-col gap-2 md:flex-row">
            <Button variant="secondary" onClick={() => void copy()}>Copy apply link</Button>
            <Button variant="destructive" onClick={() => setConfirmClose(true)}>Close listing</Button>
          </div>
        </div>
      )}
      <Dialog
        open={confirmClose}
        title="Close this listing?"
        onClose={() => setConfirmClose(false)}
        actions={
          <>
            <Button variant="secondary" onClick={() => setConfirmClose(false)}>Cancel</Button>
            <Button variant="destructive" loading={close.isPending} onClick={() => close.mutate()}>Close listing</Button>
          </>
        }
      >
        The apply link stops working and the public photos are removed. Applications already received stay open until you decide them.
      </Dialog>
    </Card>
  );
}
```

`frontend/src/pages/listings/PhotoManager.tsx`:
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { ApiError, errorText, unwrap } from "@/api/errors";
import { Icon } from "@/layout/Icon";
import { Button, Card, Dialog, StatusBadge, useToast } from "@/ui";
import { s3Upload, UploadError } from "./upload";

type ListingOut = components["schemas"]["ListingOut"];
type PhotoOut = components["schemas"]["PhotoOut"];
type Upload = { id: string; name: string; progress: number; error: string | null; done: boolean };

export const MAX_PHOTOS = 20;
export const MAX_BYTES = 10485760;
const TYPES = ["image/jpeg", "image/png", "image/webp"];

export function PhotoManager({ listing }: { listing: ListingOut }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [toDelete, setToDelete] = useState<PhotoOut | null>(null);
  const photos = [...listing.photos].sort((a, b) => a.position - b.position);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["listings"] });
  const patch = (id: string, change: Partial<Upload>) =>
    setUploads((prev) => prev.map((u) => (u.id === id ? { ...u, ...change } : u)));

  async function uploadOne(file: File, id: string) {
    try {
      const start = unwrap(
        await api.POST("/api/v1/listings/{listing_id}/photos", { params: { path: { listing_id: listing.id } } }),
      );
      await s3Upload.post(start.upload, file, (progress) => patch(id, { progress }));
      unwrap(
        await api.POST("/api/v1/listings/{listing_id}/photos/{photo_id}/complete", {
          params: { path: { listing_id: listing.id, photo_id: start.photo_id } },
        }),
      );
      patch(id, { progress: 100, done: true });
    } catch (e) {
      const message =
        e instanceof ApiError && e.problem.status === 422
          ? "This file isn't a valid JPEG, PNG or WebP image."
          : e instanceof UploadError
            ? "The upload failed. Please try again."
            : errorText(e, "The upload failed. Please try again.");
      patch(id, { error: message });
    }
  }

  async function onFiles(list: FileList | null) {
    const files = Array.from(list ?? []);
    if (inputRef.current) inputRef.current.value = "";
    const room = MAX_PHOTOS - listing.photos.length;
    const queued: Upload[] = [];
    const work: [File, string][] = [];
    files.forEach((file, i) => {
      const id = `${Date.now()}-${i}`;
      let error: string | null = null;
      if (!TYPES.includes(file.type)) error = "Only JPEG, PNG or WebP images can be uploaded.";
      else if (file.size > MAX_BYTES) error = "This file is larger than 10 MB.";
      else if (work.length >= room) error = `A listing can have at most ${MAX_PHOTOS} photos.`;
      queued.push({ id, name: file.name, progress: 0, error, done: false });
      if (!error) work.push([file, id]);
    });
    setUploads(queued);
    for (const [file, id] of work) await uploadOne(file, id);
    if (work.length > 0) await refresh();
  }

  const reorder = useMutation({
    mutationFn: async (photoIds: string[]) =>
      unwrap(
        await api.PUT("/api/v1/listings/{listing_id}/photos/order", {
          params: { path: { listing_id: listing.id } },
          body: { photo_ids: photoIds },
        }),
      ),
    onSuccess: () => refresh(),
    onError: (e) => toast.show(errorText(e, "Could not reorder the photos"), "error"),
  });

  const remove = useMutation({
    mutationFn: async (photoId: string) =>
      unwrap(
        await api.DELETE("/api/v1/listings/{listing_id}/photos/{photo_id}", {
          params: { path: { listing_id: listing.id, photo_id: photoId } },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Photo deleted");
    },
    onError: (e) => toast.show(errorText(e, "Could not delete the photo"), "error"),
    onSettled: () => setToDelete(null),
  });

  const move = (index: number, delta: -1 | 1) => {
    const ids = photos.map((p) => p.id);
    const [moved] = ids.splice(index, 1);
    ids.splice(index + delta, 0, moved);
    reorder.mutate(ids);
  };

  const full = photos.length >= MAX_PHOTOS;

  return (
    <Card title="Photos">
      <p className="text-sm text-body">
        {photos.length} of {MAX_PHOTOS}. The first photo is the main one. JPEG, PNG or WebP, up to 10 MB each. Location data is removed from every photo.
      </p>
      {photos.length === 0 ? (
        <p className="mt-3 text-sm font-semibold text-navy">No photos yet. Add at least one before publishing.</p>
      ) : (
        <ol className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4">
          {photos.map((p, i) => (
            <li key={p.id} className="rounded-xl border border-line p-2">
              {p.thumb_url ? (
                <img src={p.thumb_url} alt={`Photo ${i + 1}`} className="aspect-[4/3] w-full rounded-lg object-cover" />
              ) : (
                <div className="flex aspect-[4/3] items-center justify-center rounded-lg bg-surface text-body" role="img" aria-label={`Photo ${i + 1}`}>
                  <Icon name="photo" />
                </div>
              )}
              <div className="mt-2 flex items-center justify-between gap-1">
                <StatusBadge status={p.status} />
                {i === 0 && <span className="text-xs font-semibold text-navy">Main photo</span>}
              </div>
              <div className="mt-2 flex gap-1">
                <Button variant="secondary" className="w-11 px-0" aria-label={`Move photo ${i + 1} earlier`} disabled={i === 0 || reorder.isPending} onClick={() => move(i, -1)}>
                  <Icon name="chevronLeft" />
                </Button>
                <Button variant="secondary" className="w-11 px-0" aria-label={`Move photo ${i + 1} later`} disabled={i === photos.length - 1 || reorder.isPending} onClick={() => move(i, 1)}>
                  <Icon name="chevronRight" />
                </Button>
                <Button variant="destructive" className="flex-1 px-2" aria-label={`Delete photo ${i + 1}`} onClick={() => setToDelete(p)}>
                  Delete
                </Button>
              </div>
            </li>
          ))}
        </ol>
      )}
      <div className="mt-4">
        <input
          id={inputId}
          ref={inputRef}
          type="file"
          accept={TYPES.join(",")}
          multiple
          disabled={full}
          className="peer sr-only"
          onChange={(e) => void onFiles(e.target.files)}
        />
        <label
          htmlFor={inputId}
          className={`inline-flex h-11 w-full cursor-pointer items-center justify-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark peer-focus-visible:ring-2 peer-focus-visible:ring-primary/40 peer-focus-visible:ring-offset-2 md:w-auto ${full ? "pointer-events-none opacity-60" : ""}`}
        >
          Add photos
        </label>
        {full && <p className="mt-1 text-xs text-body">This listing has the maximum of {MAX_PHOTOS} photos.</p>}
      </div>
      {uploads.length > 0 && (
        <ul aria-label="Uploads" aria-live="polite" className="mt-3 space-y-2">
          {uploads.map((u) => (
            <li key={u.id} className="text-sm">
              <div className="flex justify-between gap-2">
                <span className="truncate text-navy">{u.name}</span>
                <span className="shrink-0 text-body">{u.error ? "Failed" : u.done ? "Uploaded" : `${u.progress}%`}</span>
              </div>
              {!u.error && !u.done && (
                <progress className="h-2 w-full" max={100} value={u.progress} aria-label={`Uploading ${u.name}`} />
              )}
              {u.error && <p role="alert" className="text-xs font-semibold text-red-700">{u.name}: {u.error}</p>}
            </li>
          ))}
        </ul>
      )}
      <Dialog
        open={toDelete !== null}
        title="Delete this photo?"
        onClose={() => setToDelete(null)}
        actions={
          <>
            <Button variant="secondary" onClick={() => setToDelete(null)}>Cancel</Button>
            <Button variant="destructive" loading={remove.isPending} onClick={() => toDelete && remove.mutate(toDelete.id)}>Delete photo</Button>
          </>
        }
      >
        The photo is removed from the listing, including the public copy if the listing is published.
      </Dialog>
    </Card>
  );
}
```

`frontend/src/pages/listings/ListingEditor.tsx`:
```tsx
import { useParams } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { LoadError, PageHeader, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { usePropertyQuery } from "../properties/queries";
import { ListingForm } from "./ListingForm";
import { PhotoManager } from "./PhotoManager";
import { PublishPanel } from "./PublishPanel";
import { usePropertyListing } from "./queries";

export function ListingEditor() {
  const { propertyId = "" } = useParams();
  const { can } = useAuth();
  if (!can("listings.manage")) return <Forbidden />;
  return <ListingEditorBody propertyId={propertyId} />;
}

function ListingEditorBody({ propertyId }: { propertyId: string }) {
  const property = usePropertyQuery(propertyId);
  const listing = usePropertyListing(propertyId);
  if (property.isPending || listing.isPending) return <Spinner />;
  if (property.isError) return <LoadError error={property.error} thing="property" />;
  if (listing.isError) return <LoadError error={listing.error} thing="listing" />;
  const p = property.data;
  const l = listing.data;
  return (
    <div className="space-y-4">
      <PageHeader back={`/properties/${propertyId}`} title="Listing" subtitle={`${p.address_line1}, ${p.town} ${p.postcode}`} />
      {l ? (
        <>
          <PublishPanel listing={l} />
          <ListingForm key={l.id} propertyId={propertyId} listing={l} />
          <PhotoManager listing={l} />
        </>
      ) : (
        <>
          <p className="text-sm text-body">This property has no open listing. Fill in the details to create a draft, then add photos and publish it.</p>
          <ListingForm key="new" propertyId={propertyId} listing={null} />
        </>
      )}
    </div>
  );
}
```

`frontend/src/pages/listings/ListingCard.tsx`:
```tsx
import { Link } from "react-router-dom";
import { formatDate, formatRent } from "@/lib/format";
import { Card, KeyValue, StatusBadge } from "@/ui";
import { usePropertyListing } from "./queries";

export function ListingCard({ propertyId }: { propertyId: string }) {
  const listing = usePropertyListing(propertyId);
  const l = listing.data;
  return (
    <Card title="Listing">
      {listing.isPending ? (
        <p className="text-sm text-body">Loading the listing</p>
      ) : l ? (
        <KeyValue
          rows={[
            { label: "Status", value: <StatusBadge status={l.status} /> },
            { label: "Rent", value: formatRent(l.rent_pence, l.rent_frequency) },
            { label: "Available from", value: formatDate(l.available_from) },
            { label: "Photos", value: String(l.photos.length) },
          ]}
        />
      ) : (
        <p className="text-sm text-body">No open listing.</p>
      )}
      <Link to={`/properties/${propertyId}/listing`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
        {l ? "Manage listing" : "Create listing"}
      </Link>
    </Card>
  );
}
```

In `frontend/src/pages/properties/PropertyDetail.tsx` add `import { ListingCard } from "../listings/ListingCard";` and append inside the grid, after the last card:
```tsx
        {can("listings.manage") && !p.archived_at && <ListingCard propertyId={p.id} />}
```

In `frontend/src/routes.tsx` add `import { ListingEditor } from "@/pages/listings/ListingEditor";` and, after the `/properties/:propertyId` route:
```tsx
        <Route path="/properties/:propertyId/listing" element={<ListingEditor />} />
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `npx vitest run src/pages/listings && npm test`
Expected: PASS (the property tests from F2/F3 stay green because the default `GET /listings` handler answers the new card).

- [ ] **Step 7: Gate**

Run: `npm run lint && npm run typecheck && npm run build`
Expected: all pass.

- [ ] **Step 8: Check against local S3**

With the stack running (local media URLs point at `http://moto:5050/pp-local-media/...`, so add `127.0.0.1 moto` to `/etc/hosts` first; the bucket CORS allows `http://localhost:5173`), create a draft listing, upload a JPEG with location data and a PNG, reorder, delete one, publish, copy the link, close. At 390 px the photo grid is two columns and every button is at least 44 px tall. Note: the production CSP (`infra/pp_infra/web.py`) must allow the media bucket origin in `connect-src` (upload) and `img-src` (presigned staff previews); that is an infra change tracked in the plan's "Could not resolve" list, not part of this task.

- [ ] **Step 9: Commit**

```bash
git add frontend/openapi.json frontend/src/api/schema.d.ts frontend/src/pages/listings frontend/src/pages/properties/PropertyDetail.tsx frontend/src/routes.tsx frontend/src/test/handlers.ts frontend/src/test/fixtures.ts
git commit -m "feat(frontend): listing editor with photo upload, publish and close

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---
### Task F5: Applications list and detail - checks, approve and reject

**Depends on:** F2, B11

**Files:**
- Create: `frontend/src/pages/applications/ApplicationsList.tsx`, `frontend/src/pages/applications/ApplicationDetail.tsx`, `frontend/src/pages/applications/CheckDialog.tsx`, `frontend/src/pages/applications/DecisionPanel.tsx`, `frontend/src/pages/applications/ApplicationsCard.tsx`, `frontend/src/pages/applications/applications.test.tsx`
- Modify: `frontend/src/pages/properties/PropertyDetail.tsx` (append `ApplicationsCard`), `frontend/src/routes.tsx`, `frontend/src/layout/nav.ts` (remove `/applications` from `COMING_SOON_ROUTES`), `frontend/src/test/fixtures.ts`, `frontend/src/api/schema.d.ts` and `frontend/openapi.json` (regenerated)

**Interfaces:**
- Consumes: F1 helpers; F2 `usePropertyOptions`, `propertyFixture`; F4 fixture `ALDER` if present (this task does not depend on it; tests use `propertyFixture` directly). Backend (B10, B11): `GET /api/v1/applications?property_id=&status=&cursor=&limit=` -> `Page[ApplicationListItem]`; `GET /api/v1/applications/{application_id}` -> `ApplicationOut`; `PUT /api/v1/applications/{application_id}/people/{person_id}/checks/{check_type_key}` (`CheckIn`) -> `CheckOut`; `POST /api/v1/applications/{application_id}/approve` -> `ApproveOut`; `POST /api/v1/applications/{application_id}/reject` (`RejectIn`).
- Produces:
  - Routes `/applications` (`ApplicationsList`, accepts `?property_id=` and `?status=`) and `/applications/:applicationId` (`ApplicationDetail`). Applicants opening `/applications` are redirected to `/my-applications`.
  - `ApplicationsCard({ propertyId })` on the property detail page for users with `applications.view`, linking to `/applications?property_id=<id>`.
  - Query keys `["applications", {...filters}]`, `["application", id]`.
  - Fixtures: `APPLICATION_LIST`, `checkFixture(key, overrides?)`, `applicationFixture(overrides?)`.

- [ ] **Step 1: Regenerate the API types**

Run: `cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json && cd ../frontend && npm run gen:api && grep -c "ApplicationListItem\|ApplicationOut\|ApplicationPersonOut\|CheckOut\|CheckIn\|DecisionOut\|RejectIn\|ApproveOut" src/api/schema.d.ts`
Expected: at least 8.

- [ ] **Step 2: Add fixtures**

Append to `frontend/src/test/fixtures.ts`:
```ts
// ---- Applications (F5) ----
export const APPLICATION_LIST: Schemas["ApplicationListItem"][] = [
  {
    id: "a-amelia",
    listing_id: "l-alder",
    property_id: "p-alder",
    property_address: "15 Alder Court, London E14 9XY",
    headline: "Bright two-bed flat near the river",
    lead_name: "Amelia Grant",
    status: "submitted",
    created_at: "2026-11-27T10:00:00Z",
  },
  {
    id: "a-noah",
    listing_id: "l-alder",
    property_id: "p-alder",
    property_address: "15 Alder Court, London E14 9XY",
    headline: "Bright two-bed flat near the river",
    lead_name: "Noah Bennett",
    status: "under_review",
    created_at: "2026-11-25T10:00:00Z",
  },
];

const CHECK_NAMES: Record<string, [string, boolean]> = {
  right_to_rent: ["Right to Rent", true],
  affordability: ["Affordability", false],
};

export function checkFixture(key: "right_to_rent" | "affordability", overrides: Partial<Schemas["CheckOut"]> = {}): Schemas["CheckOut"] {
  return {
    check_type_key: key,
    name: CHECK_NAMES[key][0],
    required: CHECK_NAMES[key][1],
    status: "pending",
    checked_by_name: null,
    checked_at: null,
    note: null,
    follow_up_on: null,
    ...overrides,
  };
}

export function applicationFixture(overrides: Partial<Schemas["ApplicationOut"]> = {}): Schemas["ApplicationOut"] {
  return {
    id: "a-amelia",
    listing_id: "l-alder",
    property_id: "p-alder",
    property_address: "15 Alder Court, London E14 9XY",
    headline: "Bright two-bed flat near the river",
    status: "submitted",
    move_in_date: "2027-01-20",
    children_count: 1,
    has_pets: true,
    pets_detail: "One cat",
    message: "We would love to rent the flat.",
    created_at: "2026-11-27T10:00:00Z",
    people: [
      {
        id: "pp-amelia",
        kind: "lead",
        full_name: "Amelia Grant",
        email: "amelia@example.test",
        employment_status: "employed",
        annual_income_pence: 4200000,
        checks: [checkFixture("right_to_rent"), checkFixture("affordability")],
      },
      {
        id: "pp-ben",
        kind: "occupier",
        full_name: "Ben Grant",
        email: null,
        employment_status: null,
        annual_income_pence: null,
        checks: [checkFixture("right_to_rent")],
      },
    ],
    decision: null,
    can_review: true,
    can_decide: true,
    can_withdraw: false,
    tenancy_id: null,
    ...overrides,
  };
}
```

- [ ] **Step 3: Write the failing tests**

`frontend/src/pages/applications/applications.test.tsx`:
```tsx
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import {
  APPLICATION_LIST, applicationFixture, checkFixture, meFixture, PROPERTY_LIST, propertyFixture, type Role, type Schemas,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
  );
}

function listReturns(items = APPLICATION_LIST) {
  const seen: URLSearchParams[] = [];
  server.use(
    http.get("*/api/v1/applications", ({ request }) => {
      seen.push(new URL(request.url).searchParams);
      return HttpResponse.json({ items, next_cursor: null });
    }),
  );
  return seen;
}

function detailReturns(initial: Schemas["ApplicationOut"]) {
  const state = { app: initial };
  server.use(http.get("*/api/v1/applications/a-amelia", () => HttpResponse.json(state.app)));
  return state;
}

test("agency sees the prototype applications list with filters", async () => {
  signIn("agency_admin");
  const seen = listReturns();
  renderWithProviders(<AppRoutes />, { route: "/applications" });
  expect(await screen.findByRole("heading", { level: 1, name: "Applications" })).toBeInTheDocument();
  const amelia = await screen.findByRole("link", { name: /Amelia Grant/ });
  expect(amelia).toHaveAttribute("href", "/applications/a-amelia");
  expect(within(amelia).getByText("15 Alder Court, London E14 9XY · applied 27 Nov 2026")).toBeInTheDocument();
  expect(within(amelia).getByText("Awaiting review")).toBeInTheDocument();
  expect(within(screen.getByRole("link", { name: /Noah Bennett/ })).getByText("Under review")).toBeInTheDocument();
  expect(screen.getByText("Agency approval applies only where the landlord has delegated it.")).toBeInTheDocument();

  await screen.findByRole("option", { name: "15 Alder Court, London E14 9XY" });
  await userEvent.selectOptions(screen.getByLabelText("Property"), "p-alder");
  await vi.waitFor(() => expect(seen.at(-1)?.get("property_id")).toBe("p-alder"));
  await userEvent.selectOptions(screen.getByLabelText("Status"), "under_review");
  await vi.waitFor(() => expect(seen.at(-1)?.get("status")).toBe("under_review"));
  expect(seen[0].get("property_id")).toBeNull();
});

test("the property filter can come from the URL", async () => {
  signIn("agency_staff");
  const seen = listReturns();
  renderWithProviders(<AppRoutes />, { route: "/applications?property_id=p-alder" });
  await screen.findByRole("link", { name: /Amelia Grant/ });
  expect(seen[0].get("property_id")).toBe("p-alder");
  await vi.waitFor(() => expect(screen.getByLabelText("Property")).toHaveValue("p-alder"));
});

test("landlords see their own approval note", async () => {
  signIn("landlord");
  listReturns([]);
  renderWithProviders(<AppRoutes />, { route: "/applications" });
  expect(await screen.findByText("No applications yet")).toBeInTheDocument();
  expect(screen.getByText("You decide applications for your properties unless you have let the agency decide.")).toBeInTheDocument();
});

test("applicants are sent to My applications", async () => {
  signIn("applicant");
  listReturns([]);
  renderWithProviders(<AppRoutes />, { route: "/applications" });
  expect(await screen.findByRole("heading", { level: 1, name: "My applications" })).toBeInTheDocument();
});

test("detail shows the application, people and checks", async () => {
  signIn("agency_admin");
  detailReturns(applicationFixture());
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  expect(await screen.findByRole("heading", { level: 1, name: "Amelia Grant" })).toBeInTheDocument();
  const summary = screen.getByRole("region", { name: "Application" });
  expect(within(summary).getByText("20 Jan 2027")).toBeInTheDocument();
  expect(within(summary).getByText("Yes - One cat")).toBeInTheDocument();
  expect(within(summary).getByText("We would love to rent the flat.")).toBeInTheDocument();
  const lead = screen.getByRole("region", { name: "Amelia Grant" });
  expect(within(lead).getByText("Lead applicant")).toBeInTheDocument();
  expect(within(lead).getByText("£42,000 a year")).toBeInTheDocument();
  expect(within(lead).getByText("Right to Rent")).toBeInTheDocument();
  expect(within(lead).getByText("Required")).toBeInTheDocument();
  const occupier = screen.getByRole("region", { name: "Ben Grant" });
  expect(within(occupier).getByText("Adult occupier")).toBeInTheDocument();
  expect(within(occupier).queryByText("Affordability")).toBeNull();
});

test("agency records a check result", async () => {
  signIn("agency_staff");
  const state = detailReturns(applicationFixture());
  let put: { url: string; body: unknown } | null = null;
  server.use(
    http.put("*/api/v1/applications/a-amelia/people/:personId/checks/:key", async ({ request, params }) => {
      put = { url: `${params.personId}/${params.key}`, body: await request.json() };
      const recorded = checkFixture("right_to_rent", { status: "passed", checked_by_name: "Emma Carter", checked_at: "2026-12-12T10:00:00Z", follow_up_on: "2027-06-01" });
      state.app = applicationFixture({
        status: "under_review",
        people: [{ ...applicationFixture().people[0], checks: [recorded, checkFixture("affordability")] }, applicationFixture().people[1]],
      });
      return HttpResponse.json(recorded);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  await userEvent.click(await screen.findByRole("button", { name: "Record Right to Rent result for Amelia Grant" }));
  const dialog = screen.getByRole("dialog", { name: "Right to Rent: Amelia Grant" });
  await userEvent.selectOptions(within(dialog).getByLabelText("Result"), "passed");
  await userEvent.type(within(dialog).getByLabelText("Note (optional)"), "Share code checked");
  fireEvent.change(within(dialog).getByLabelText("Follow-up date (optional)"), { target: { value: "2027-06-01" } });
  await userEvent.click(within(dialog).getByRole("button", { name: "Save result" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Check recorded");
  expect(put).toEqual({ url: "pp-amelia/right_to_rent", body: { status: "passed", note: "Share code checked", follow_up_on: "2027-06-01" } });
  const lead = await screen.findByRole("region", { name: "Amelia Grant" });
  expect(await within(lead).findByText("Passed")).toBeInTheDocument();
  expect(within(lead).getByText("Checked by Emma Carter on 12 Dec 2026")).toBeInTheDocument();
  expect(within(lead).getByText("Follow up by 01 Jun 2027")).toBeInTheDocument();
});

test("approve creates a draft tenancy and links to it", async () => {
  signIn("agency_admin");
  const state = detailReturns(applicationFixture({ status: "under_review" }));
  server.use(
    http.post("*/api/v1/applications/a-amelia/approve", () => {
      state.app = applicationFixture({
        status: "approved",
        can_decide: false,
        can_review: false,
        tenancy_id: "t-new",
        decision: { decided_at: "2026-12-12T11:00:00Z", decided_by_name: "Emma Carter", reason: null },
      });
      return HttpResponse.json({ tenancy_id: "t-new" });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  await userEvent.click(await screen.findByRole("button", { name: "Approve" }));
  const dialog = screen.getByRole("dialog", { name: "Approve this application?" });
  expect(within(dialog).getByText(/starting on 20 Jan 2027/)).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Approve application" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Application approved. A draft tenancy has been created.");
  expect(await screen.findByRole("link", { name: "View draft tenancy" })).toHaveAttribute("href", "/tenancies/t-new");
  expect(screen.getByText("Approved")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
});

test("approve refusals are shown in the dialog", async () => {
  signIn("agency_admin");
  detailReturns(applicationFixture());
  server.use(
    http.post("*/api/v1/applications/a-amelia/approve", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "required checks are not complete" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  await userEvent.click(await screen.findByRole("button", { name: "Approve" }));
  const dialog = screen.getByRole("dialog", { name: "Approve this application?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Approve application" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("required checks are not complete");
});

test("reject needs an internal reason", async () => {
  signIn("agency_admin");
  detailReturns(applicationFixture());
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/applications/a-amelia/reject", async ({ request }) => {
      body = await request.json();
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  await userEvent.click(await screen.findByRole("button", { name: "Reject" }));
  const dialog = screen.getByRole("dialog", { name: "Reject this application?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Reject application" }));
  const reason = within(dialog).getByLabelText("Reason (internal)");
  expect(reason).toHaveFocus();
  expect(reason).toHaveAttribute("aria-invalid", "true");
  await userEvent.type(reason, "Income below the affordability threshold");
  await userEvent.click(within(dialog).getByRole("button", { name: "Reject application" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Application rejected");
  expect(body).toEqual({ reason: "Income below the affordability threshold" });
});

test("a landlord without approval authority sees no decision or review controls", async () => {
  signIn("landlord");
  detailReturns(applicationFixture({ can_review: false, can_decide: false }));
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  expect(await screen.findByText("Waiting for a decision from whoever holds approval authority for this property.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  expect(screen.queryByRole("button", { name: /^Record / })).toBeNull();
});

test("a landlord with approval authority can decide", async () => {
  signIn("landlord");
  detailReturns(applicationFixture({ can_review: false, can_decide: true }));
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  expect(await screen.findByRole("button", { name: "Approve" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Reject" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Record / })).toBeNull();
});

test("a decided application shows the decision and reason", async () => {
  signIn("agency_admin");
  detailReturns(
    applicationFixture({
      status: "rejected",
      can_decide: false,
      can_review: false,
      decision: { decided_at: "2026-12-11T15:00:00Z", decided_by_name: "James Anderson", reason: "Chose another applicant" },
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/applications/a-amelia" });
  const decision = await screen.findByRole("region", { name: "Decision" });
  expect(within(decision).getByText("11 Dec 2026")).toBeInTheDocument();
  expect(within(decision).getByText("James Anderson")).toBeInTheDocument();
  expect(within(decision).getByText("Chose another applicant")).toBeInTheDocument();
});

test("property detail links to its applications", async () => {
  signIn("landlord");
  server.use(http.get("*/api/v1/properties/p-alder", () => HttpResponse.json(propertyFixture({ id: "p-alder", can_manage: false }))));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder" });
  const card = await screen.findByRole("region", { name: "Applications" });
  expect(within(card).getByRole("link", { name: "View applications" })).toHaveAttribute("href", "/applications?property_id=p-alder");
});
```

- [ ] **Step 4: Run the tests to verify they fail**

Run: `npx vitest run src/pages/applications`
Expected: FAIL - `/applications` still renders "Coming soon"; `/applications/a-amelia` renders "Page not found"; no "Applications" card on the property page.

- [ ] **Step 5: Implement**

`frontend/src/pages/applications/ApplicationsList.tsx`:
```tsx
import { Navigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { Icon } from "@/layout/Icon";
import { roleGroup } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, EmptyState, LinkRow, PageHeader, SelectField, Spinner, StatusBadge } from "@/ui";
import { Forbidden } from "../Forbidden";
import { usePropertyOptions } from "../properties/queries";

type ApplicationListItem = components["schemas"]["ApplicationListItem"];
type Status = NonNullable<ApplicationListItem["status"]>;

const STATUS_OPTIONS = [
  { value: "", label: "All statuses" },
  { value: "submitted", label: "Awaiting review" },
  { value: "under_review", label: "Under review" },
  { value: "approved", label: "Approved" },
  { value: "rejected", label: "Rejected" },
  { value: "withdrawn", label: "Withdrawn" },
];

export function ApplicationsList() {
  const { can, role } = useAuth();
  const group = roleGroup(role);
  if (group === "applicant") return <Navigate to="/my-applications" replace />;
  if (!can("applications.view")) return <Forbidden />;
  return <ApplicationsListBody landlordView={group === "landlord"} />;
}

function ApplicationsListBody({ landlordView }: { landlordView: boolean }) {
  const [params, setParams] = useSearchParams();
  const propertyId = params.get("property_id") ?? "";
  const status = params.get("status") ?? "";
  const properties = usePropertyOptions();
  const propertyOptions = [{ value: "", label: "All properties" }, ...(properties.data ?? [])];
  const selected = propertyOptions.find((o) => o.value === propertyId);

  const setFilter = (key: "property_id" | "status", value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  const list = useCursorList<ApplicationListItem>(["applications", { propertyId, status }], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/applications", {
        params: {
          query: {
            property_id: propertyId || undefined,
            status: (status || undefined) as Status | undefined,
            cursor: cursor ?? undefined,
            limit: 25,
          },
        },
      }),
    ),
  );

  return (
    <div className="space-y-4">
      <PageHeader title="Applications" subtitle={selected?.label ?? "All properties"} />
      <div className="grid gap-3 md:grid-cols-2">
        <SelectField label="Property" name="property_id" value={propertyId} onChange={(v) => setFilter("property_id", v)} options={propertyOptions} />
        <SelectField label="Status" name="status" value={status} onChange={(v) => setFilter("status", v)} options={STATUS_OPTIONS} />
      </div>
      <h2 className="text-base font-semibold text-navy">Tenant applications</h2>
      {list.isLoading ? (
        <Spinner />
      ) : list.error ? (
        <EmptyState title="Couldn't load applications" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState title="No applications yet" text="Applications appear here when people apply through a published listing." />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((a) => (
              <li key={a.id}>
                <LinkRow
                  to={`/applications/${a.id}`}
                  icon="user"
                  title={a.lead_name}
                  lines={[`${a.property_address} · applied ${formatDate(a.created_at)}`]}
                  badge={<StatusBadge status={a.status} />}
                />
              </li>
            ))}
          </ul>
          {list.hasMore && (
            <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>
              Load more
            </Button>
          )}
        </Card>
      )}
      <aside className="flex gap-3 rounded-card bg-surface p-4">
        <Icon name="shield" className="h-5 w-5 shrink-0 text-muted" />
        <div>
          <p className="text-sm font-semibold text-muted">Approval authority</p>
          <p className="text-sm text-navy">
            {landlordView
              ? "You decide applications for your properties unless you have let the agency decide."
              : "Agency approval applies only where the landlord has delegated it."}
          </p>
        </div>
      </aside>
    </div>
  );
}
```

`frontend/src/pages/applications/CheckDialog.tsx`:
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap } from "@/api/errors";
import { Button, DateField, Dialog, FormError, SelectField, TextArea, useFocusFirstError, useToast } from "@/ui";

type CheckOut = components["schemas"]["CheckOut"];
type CheckIn = components["schemas"]["CheckIn"];
type Person = components["schemas"]["ApplicationPersonOut"];

const RESULTS = [
  { value: "passed", label: "Passed" },
  { value: "failed", label: "Failed" },
  { value: "not_required", label: "Not required" },
];

export function CheckDialog({ applicationId, person, check, onClose }: { applicationId: string; person: Person; check: CheckOut; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const formRef = useRef<HTMLFormElement>(null);
  const [status, setStatus] = useState<string>(check.status === "pending" ? "passed" : check.status);
  const [note, setNote] = useState(check.note ?? "");
  const [followUp, setFollowUp] = useState(check.follow_up_on ?? "");
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);

  const save = useMutation({
    mutationFn: async () => {
      const body: CheckIn = { status: status as CheckIn["status"], note: note.trim() || null, follow_up_on: followUp || null };
      return unwrap(
        await api.PUT("/api/v1/applications/{application_id}/people/{person_id}/checks/{check_type_key}", {
          params: { path: { application_id: applicationId, person_id: person.id, check_type_key: check.check_type_key } },
          body,
        }),
      );
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["application", applicationId] });
      await queryClient.invalidateQueries({ queryKey: ["applications"] });
      toast.show("Check recorded");
      onClose();
    },
    onError: () => setAttempt((a) => a + 1),
  });
  const errors = fieldErrors(save.error);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate();
  };

  return (
    <Dialog open title={`${check.name}: ${person.full_name}`} onClose={onClose}>
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
        <SelectField label="Result" name="status" value={status} onChange={setStatus} options={RESULTS} error={errors.status} />
        <TextArea label="Note (optional)" name="note" value={note} onChange={setNote} maxLength={1000} rows={3} error={errors.note} />
        <DateField
          label="Follow-up date (optional)"
          name="follow_up_on"
          value={followUp}
          onChange={setFollowUp}
          error={errors.follow_up_on}
          hint={check.check_type_key === "right_to_rent" ? "For time-limited permission to rent, the date to check again." : undefined}
        />
        <FormError error={save.error} fallback="Could not record the result" />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" loading={save.isPending}>Save result</Button>
        </div>
      </form>
    </Dialog>
  );
}
```

`frontend/src/pages/applications/DecisionPanel.tsx`:
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate } from "@/lib/format";
import { Button, Card, Dialog, KeyValue, TextArea, useFocusFirstError, useToast } from "@/ui";

type ApplicationOut = components["schemas"]["ApplicationOut"];
const OPEN = new Set(["submitted", "under_review"]);

export function DecisionPanel({ application }: { application: ApplicationOut }) {
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [dialog, setDialog] = useState<"approve" | "reject" | null>(null);
  const [reason, setReason] = useState("");
  const [reasonError, setReasonError] = useState<string | undefined>();
  const [attempt, setAttempt] = useState(0);
  const formRef = useRef<HTMLFormElement>(null);
  useFocusFirstError(formRef, attempt);
  const open = OPEN.has(application.status);

  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: ["application", application.id] });
    await queryClient.invalidateQueries({ queryKey: ["applications"] });
  };

  const approve = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/applications/{application_id}/approve", { params: { path: { application_id: application.id } } })),
    onSuccess: async () => {
      setDialog(null);
      await refresh();
      toast.show("Application approved. A draft tenancy has been created.");
    },
  });

  const reject = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/applications/{application_id}/reject", {
          params: { path: { application_id: application.id } },
          body: { reason: reason.trim() },
        }),
      ),
    onSuccess: async () => {
      setDialog(null);
      setReason("");
      await refresh();
      toast.show("Application rejected");
    },
    onError: () => setAttempt((a) => a + 1),
  });

  const close = () => {
    approve.reset();
    reject.reset();
    setReasonError(undefined);
    setDialog(null);
  };

  const submitReject = (e: FormEvent) => {
    e.preventDefault();
    if (!reason.trim()) {
      setReasonError("Enter the reason for rejecting. Only your agency and the landlord see it.");
      setAttempt((a) => a + 1);
      return;
    }
    setReasonError(undefined);
    reject.mutate();
  };

  return (
    <Card title="Decision">
      {application.decision ? (
        <KeyValue
          rows={[
            { label: "Decided on", value: formatDate(application.decision.decided_at) },
            { label: "Decided by", value: application.decision.decided_by_name ?? "-" },
            ...(application.decision.reason ? [{ label: "Reason (internal)", value: application.decision.reason }] : []),
          ]}
        />
      ) : open && application.can_decide ? (
        <div className="flex flex-col gap-2 md:flex-row">
          <Button onClick={() => setDialog("approve")}>Approve</Button>
          <Button variant="destructive" onClick={() => setDialog("reject")}>Reject</Button>
        </div>
      ) : open ? (
        <p className="text-sm text-body">Waiting for a decision from whoever holds approval authority for this property.</p>
      ) : (
        <p className="text-sm text-body">No decision was needed.</p>
      )}
      {application.tenancy_id && can("tenancies.manage") && (
        <Link to={`/tenancies/${application.tenancy_id}`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
          View draft tenancy
        </Link>
      )}

      <Dialog
        open={dialog === "approve"}
        title="Approve this application?"
        onClose={close}
        actions={
          <>
            <Button variant="secondary" onClick={close}>Cancel</Button>
            <Button loading={approve.isPending} onClick={() => approve.mutate()}>Approve application</Button>
          </>
        }
      >
        <p>
          A draft tenancy will be created for the applicants, starting on {formatDate(application.move_in_date)}, and the listing will stop
          accepting new applications. Other open applications stay open until they are decided.
        </p>
        {approve.error != null && (
          <p role="alert" className="mt-3 rounded-xl bg-red-50 px-3 py-2 font-medium text-red-700">
            {errorText(approve.error, "Could not approve the application")}
          </p>
        )}
      </Dialog>

      <Dialog open={dialog === "reject"} title="Reject this application?" onClose={close}>
        <form ref={formRef} noValidate onSubmit={submitReject} className="space-y-3">
          <p>The applicant will see that their application was unsuccessful. They won't see your reason.</p>
          <TextArea label="Reason (internal)" name="reason" value={reason} onChange={setReason} maxLength={2000} rows={4} error={reasonError} required />
          {reject.error != null && (
            <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 font-medium text-red-700">
              {errorText(reject.error, "Could not reject the application")}
            </p>
          )}
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="secondary" onClick={close}>Cancel</Button>
            <Button type="submit" variant="destructive" loading={reject.isPending}>Reject application</Button>
          </div>
        </form>
      </Dialog>
    </Card>
  );
}
```

`frontend/src/pages/applications/ApplicationDetail.tsx`:
```tsx
import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatMoney } from "@/lib/format";
import { EMPLOYMENT_STATUS_LABELS, PERSON_KIND_LABELS, label } from "@/lib/labels";
import { Badge, Button, Card, KeyValue, LoadError, PageHeader, Spinner, StatusBadge } from "@/ui";
import { Forbidden } from "../Forbidden";
import { CheckDialog } from "./CheckDialog";
import { DecisionPanel } from "./DecisionPanel";

type ApplicationOut = components["schemas"]["ApplicationOut"];
type Person = components["schemas"]["ApplicationPersonOut"];
type CheckOut = components["schemas"]["CheckOut"];
const OPEN = new Set(["submitted", "under_review"]);

export function ApplicationDetail() {
  const { applicationId = "" } = useParams();
  const { can } = useAuth();
  if (!can("applications.view")) return <Forbidden />;
  return <ApplicationDetailBody applicationId={applicationId} />;
}

function ApplicationDetailBody({ applicationId }: { applicationId: string }) {
  const [editing, setEditing] = useState<{ person: Person; check: CheckOut } | null>(null);
  const query = useQuery({
    queryKey: ["application", applicationId],
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/applications/{application_id}", { params: { path: { application_id: applicationId } } })),
  });
  if (query.isPending) return <Spinner />;
  if (query.isError) return <LoadError error={query.error} thing="application" />;
  const a = query.data;
  const lead = a.people.find((p) => p.kind === "lead");
  const canRecord = a.can_review && OPEN.has(a.status);
  return (
    <div className="space-y-4">
      <PageHeader back="/applications" title={lead?.full_name ?? "Application"} subtitle={`${a.property_address} · applied ${formatDate(a.created_at)}`} />
      <StatusBadge status={a.status} />
      <div className="grid gap-4 md:grid-cols-2">
        <ApplicationSummary application={a} />
        <DecisionPanel application={a} />
      </div>
      <h2 className="text-base font-semibold text-navy">People and checks</h2>
      <div className="grid gap-4 md:grid-cols-2">
        {a.people.map((person) => (
          <PersonCard key={person.id} person={person} canRecord={canRecord} onRecord={(check) => setEditing({ person, check })} />
        ))}
      </div>
      {editing && <CheckDialog applicationId={a.id} person={editing.person} check={editing.check} onClose={() => setEditing(null)} />}
    </div>
  );
}

function ApplicationSummary({ application: a }: { application: ApplicationOut }) {
  return (
    <Card title="Application">
      <KeyValue
        rows={[
          { label: "Listing", value: a.headline },
          { label: "Move-in date", value: formatDate(a.move_in_date) },
          { label: "Children", value: String(a.children_count) },
          { label: "Pets", value: a.has_pets ? `Yes${a.pets_detail ? ` - ${a.pets_detail}` : ""}` : "No" },
        ]}
      />
      {a.message && (
        <div className="mt-3">
          <p className="text-sm text-body">Message</p>
          <p className="whitespace-pre-line text-sm text-navy">{a.message}</p>
        </div>
      )}
    </Card>
  );
}

function PersonCard({ person, canRecord, onRecord }: { person: Person; canRecord: boolean; onRecord: (check: CheckOut) => void }) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className="rounded-card border border-line bg-white p-4">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h3 id={headingId} className="text-base font-semibold text-navy">{person.full_name}</h3>
        <Badge tone="gray">{label(PERSON_KIND_LABELS, person.kind)}</Badge>
      </div>
      <KeyValue
        rows={[
          { label: "Email", value: person.email ?? "-" },
          ...(person.kind === "occupier"
            ? []
            : [
                { label: "Employment", value: label(EMPLOYMENT_STATUS_LABELS, person.employment_status) },
                { label: "Annual income", value: person.annual_income_pence != null ? `${formatMoney(person.annual_income_pence)} a year` : "-" },
              ]),
        ]}
      />
      {person.checks.length > 0 && (
        <ul className="mt-3 space-y-3">
          {person.checks.map((check) => (
            <li key={check.check_type_key} className="rounded-xl bg-surface/60 p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="flex-1 text-sm font-semibold text-navy">{check.name}</span>
                {check.required ? <Badge tone="blue">Required</Badge> : <span className="text-xs text-body">Optional</span>}
                <StatusBadge status={check.status} />
              </div>
              {check.checked_at && (
                <p className="mt-1 text-xs text-body">Checked by {check.checked_by_name ?? "a staff member"} on {formatDate(check.checked_at)}</p>
              )}
              {check.follow_up_on && <p className="mt-1 text-xs font-semibold text-warning">Follow up by {formatDate(check.follow_up_on)}</p>}
              {check.note && <p className="mt-1 whitespace-pre-line text-xs text-navy">{check.note}</p>}
              {canRecord && (
                <Button
                  variant="secondary"
                  className="mt-2 w-full md:w-auto"
                  aria-label={`Record ${check.name} result for ${person.full_name}`}
                  onClick={() => onRecord(check)}
                >
                  Record result
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
```

`frontend/src/pages/applications/ApplicationsCard.tsx`:
```tsx
import { Link } from "react-router-dom";
import { Card } from "@/ui";

export function ApplicationsCard({ propertyId }: { propertyId: string }) {
  return (
    <Card title="Applications">
      <p className="text-sm text-body">Applications received through this property's listings.</p>
      <Link to={`/applications?property_id=${propertyId}`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
        View applications
      </Link>
    </Card>
  );
}
```

In `frontend/src/pages/properties/PropertyDetail.tsx` add `import { ApplicationsCard } from "../applications/ApplicationsCard";` and append inside the grid, after the last card:
```tsx
        {can("applications.view") && <ApplicationsCard propertyId={p.id} />}
```

In `frontend/src/routes.tsx` add
```tsx
import { ApplicationDetail } from "@/pages/applications/ApplicationDetail";
import { ApplicationsList } from "@/pages/applications/ApplicationsList";
```
and inside the layout block:
```tsx
        <Route path="/applications" element={<ApplicationsList />} />
        <Route path="/applications/:applicationId" element={<ApplicationDetail />} />
```
In `frontend/src/layout/nav.ts` delete `{ path: "/applications", title: "Applications" },` from `COMING_SOON_ROUTES`.

- [ ] **Step 6: Run the tests to verify they pass**

Run: `npx vitest run src/pages/applications && npm test`
Expected: PASS.

- [ ] **Step 7: Gate**

Run: `npm run lint && npm run typecheck && npm run build`
Expected: all pass.

- [ ] **Step 8: Check by eye**

Compare `/applications` with `/Users/satishvanga/Desktop/Dev/screenshots/web-agency-04-applications.png` at 1280x900 and check 390x844. On the detail page, record a check, approve (with the required checks passed) and reject, keyboard only.

- [ ] **Step 9: Commit**

```bash
git add frontend/openapi.json frontend/src/api/schema.d.ts frontend/src/pages/applications frontend/src/pages/properties/PropertyDetail.tsx frontend/src/routes.tsx frontend/src/layout/nav.ts frontend/src/test/fixtures.ts
git commit -m "feat(frontend): applications list and detail with checks and decisions

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---
### Task F6: Tenancy create, edit and detail, activate and end; tenant My tenancy

**Depends on:** F2, B8

**Files:**
- Create: `frontend/src/pages/tenancies/queries.ts`, `frontend/src/pages/tenancies/TermsFields.tsx`, `frontend/src/pages/tenancies/TenantsEditor.tsx`, `frontend/src/pages/tenancies/TenancyNew.tsx`, `frontend/src/pages/tenancies/TenancyDetail.tsx`, `frontend/src/pages/tenancies/DraftManagement.tsx`, `frontend/src/pages/tenancies/ActiveManagement.tsx`, `frontend/src/pages/tenancies/TenanciesCard.tsx`, `frontend/src/pages/tenancies/MyTenancy.tsx`, `frontend/src/pages/tenancies/tenancies.test.tsx`, `frontend/src/pages/tenancies/my-tenancy.test.tsx`, `frontend/src/pages/tenancies/tenants-editor.test.ts`
- Modify: `frontend/src/pages/properties/PropertyDetail.tsx` (append `TenanciesCard`), `frontend/src/routes.tsx`, `frontend/src/layout/nav.ts` (remove `/tenancy` from `COMING_SOON_ROUTES`), `frontend/src/test/handlers.ts`, `frontend/src/test/fixtures.ts`, `frontend/src/api/schema.d.ts` and `frontend/openapi.json` (regenerated)

**Interfaces:**
- Consumes: F1 helpers and `MEMBERS`; F2 `usePropertyQuery`, `usePropertyOptions`, `propertyFixture`, `PROPERTY_LIST`. Backend (B8): `GET /api/v1/tenancies?property_id=&status=&cursor=&limit=` -> `Page[TenancyListItem]`; `POST /api/v1/tenancies` (`TenancyIn`) -> `TenancyOut`; `GET /api/v1/tenancies/{tenancy_id}` -> `TenancyOut`; `PATCH /api/v1/tenancies/{tenancy_id}` (`TenancyUpdate`); `PUT /api/v1/tenancies/{tenancy_id}/tenants` (`TenantsIn`); `POST /api/v1/tenancies/{tenancy_id}/activate`; `POST /api/v1/tenancies/{tenancy_id}/end` (`TenancyEndIn`). Foundation: `GET /api/v1/members?limit=100`.
- Produces:
  - Routes `/tenancies/new` (`TenancyNew`, `?property=<id>` preselects), `/tenancies/:tenancyId` (`TenancyDetail`), `/tenancy` (`MyTenancy`, overview clarification 3).
  - `TenantsEditor.tsx`: `type TenantRow = { key: string; mode: "existing" | "new"; userId: string; fullName: string; email: string; isLead: boolean; label?: string }`, `newTenantRow(isLead?: boolean): TenantRow`, `rowsFromTenancy(t: Schemas["TenancyOut"]): TenantRow[]`, `toTenantIn(r: TenantRow): Schemas["TenantIn"]`, `validateTenants(rows: TenantRow[]): FieldErrors`, `TenantsEditor({ rows, onChange, errors })`.
  - `useTenancyQuery(tenancyId)` (key `["tenancy", id]`) in `src/pages/tenancies/queries.ts`.
  - `TenanciesCard({ property })` on the property detail page for users with `tenancies.view`.
  - Default MSW handler `GET */api/v1/tenancies` -> empty page.
  - Fixtures: `TENANT_SARAH`, `TENANT_TOM_INVITE`, `tenancyFixture(overrides?)`, `TENANCY_LIST`.

- [ ] **Step 1: Regenerate the API types**

Run: `cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json && cd ../frontend && npm run gen:api && grep -c "TenancyIn\|TenancyOut\|TenancyUpdate\|TenantIn\|TenantsIn\|TenancyEndIn\|TenancyTenantOut\|TenancyListItem" src/api/schema.d.ts`
Expected: at least 8.

- [ ] **Step 2: Add fixtures and the default handler**

Append to `frontend/src/test/fixtures.ts`:
```ts
// ---- Tenancies (F6) ----
export const TENANT_SARAH: Schemas["TenancyTenantOut"] = {
  id: "tt-sarah",
  user_id: "u-sarah",
  full_name: "Sarah Williams",
  email: "sarah@example.test",
  is_lead: true,
  pending_invite: false,
};

export const TENANT_TOM_INVITE: Schemas["TenancyTenantOut"] = {
  id: "tt-tom",
  user_id: null,
  full_name: "Tom Reid",
  email: "tom@example.test",
  is_lead: false,
  pending_invite: true,
};

export function tenancyFixture(overrides: Partial<Schemas["TenancyOut"]> = {}): Schemas["TenancyOut"] {
  return {
    id: "t-riverside",
    property_id: "p-riverside",
    property_address: "24 Riverside Apartments, London E14 2AB",
    property_type: "flat",
    jurisdiction: "england",
    application_id: null,
    status: "active",
    start_date: "2026-12-01",
    end_date: "2027-11-30",
    rent_pence: 185000,
    rent_frequency: "monthly",
    notice_period_days: 30,
    ended_on: null,
    end_reason: null,
    tenants: [TENANT_SARAH],
    landlord_names: ["James Anderson"],
    agency_name: "Prime Property Management",
    can_manage: true,
    ...overrides,
  };
}

export const TENANCY_LIST: Schemas["TenancyListItem"][] = [
  {
    id: "t-riverside",
    property_id: "p-riverside",
    property_address: "24 Riverside Apartments, London E14 2AB",
    status: "active",
    start_date: "2026-12-01",
    end_date: "2027-11-30",
    rent_pence: 185000,
    rent_frequency: "monthly",
    lead_tenant_name: "Sarah Williams",
  },
];
```

In `frontend/src/test/handlers.ts` add to the `handlers` array:
```ts
  http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: [], next_cursor: null })),
```

- [ ] **Step 3: Write the failing tests**

`frontend/src/pages/tenancies/tenants-editor.test.ts`:
```ts
import { tenancyFixture, TENANT_SARAH, TENANT_TOM_INVITE } from "@/test/fixtures";
import { rowsFromTenancy, toTenantIn, validateTenants, type TenantRow } from "./TenantsEditor";

const existing = (userId: string, isLead = false): TenantRow => ({ key: userId, mode: "existing", userId, fullName: "", email: "", isLead });
const invite = (email: string, isLead = false): TenantRow => ({ key: email, mode: "new", userId: "", fullName: "Tom Reid", email, isLead });

test("needs at least one tenant and exactly one lead", () => {
  expect(validateTenants([])).toEqual({ tenants: "Add at least one tenant" });
  expect(validateTenants([existing("u-1"), existing("u-2")])).toEqual({ tenants: "Choose one lead tenant" });
  expect(validateTenants([existing("u-1", true), existing("u-2", true)])).toEqual({ tenants: "Choose one lead tenant" });
  expect(validateTenants([existing("u-1", true), invite("tom@example.test")])).toEqual({});
});

test("row level errors use the API field paths", () => {
  expect(
    validateTenants([
      existing("", true),
      existing("u-2"),
      existing("u-2"),
      { ...invite("bad"), fullName: " " },
      invite("Tom@Example.test"),
      invite("tom@example.test"),
    ]),
  ).toEqual({
    "tenants.0.user_id": "Choose a person",
    "tenants.2.user_id": "This person is already a tenant",
    "tenants.3.full_name": "Enter the tenant's full name",
    "tenants.3.email": "Enter a valid email address, like name@example.com",
    "tenants.5.email": "This email is already used for another tenant",
  });
});

test("converts rows to and from the API shapes", () => {
  const rows = rowsFromTenancy(tenancyFixture({ status: "draft", tenants: [TENANT_SARAH, TENANT_TOM_INVITE] }));
  expect(rows.map((r) => [r.mode, r.userId, r.fullName, r.email, r.isLead])).toEqual([
    ["existing", "u-sarah", "Sarah Williams", "sarah@example.test", true],
    ["new", "", "Tom Reid", "tom@example.test", false],
  ]);
  expect(rows.map(toTenantIn)).toEqual([
    { user_id: "u-sarah", full_name: null, email: null, is_lead: true },
    { user_id: null, full_name: "Tom Reid", email: "tom@example.test", is_lead: false },
  ]);
});
```

`frontend/src/pages/tenancies/tenancies.test.tsx`:
```tsx
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import {
  MEMBERS, meFixture, PROPERTY_LIST, propertyFixture, TENANCY_LIST, tenancyFixture, TENANT_SARAH, TENANT_TOM_INVITE, type Role, type Schemas,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const ALDER_PROPERTY = propertyFixture({ id: "p-alder", address_line1: "15 Alder Court", postcode: "E14 9XY", occupancy: "vacant", current_tenancy: null });

function signIn(role: Role) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/members", () => HttpResponse.json({ items: MEMBERS, next_cursor: null })),
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/properties/p-alder", () => HttpResponse.json(ALDER_PROPERTY)),
  );
}

function tenancyReturns(initial: Schemas["TenancyOut"]) {
  const state = { t: initial };
  server.use(http.get(`*/api/v1/tenancies/${initial.id}`, () => HttpResponse.json(state.t)));
  return state;
}

test("tenants cannot create tenancies", async () => {
  signIn("tenant");
  renderWithProviders(<AppRoutes />, { route: "/tenancies/new?property=p-alder" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});

test("creates a draft tenancy with an existing tenant and an invited joint tenant", async () => {
  signIn("agency_staff");
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/tenancies", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(tenancyFixture({ id: "t-new", status: "draft", property_id: "p-alder" }), { status: 201 });
    }),
  );
  tenancyReturns(tenancyFixture({ id: "t-new", status: "draft", property_id: "p-alder", property_address: "15 Alder Court, London E14 9XY" }));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/new?property=p-alder" });
  expect(await screen.findByRole("heading", { level: 1, name: "New tenancy" })).toBeInTheDocument();
  expect(await screen.findByText("15 Alder Court, London E14 9XY")).toBeInTheDocument();
  expect(screen.queryByLabelText("Property")).toBeNull();

  fireEvent.change(screen.getByLabelText("Start date"), { target: { value: "2027-01-20" } });
  fireEvent.change(screen.getByLabelText("End date (optional)"), { target: { value: "2028-01-19" } });
  await userEvent.type(screen.getByLabelText("Rent (£)"), "1450");
  expect(screen.getByLabelText("Notice period (days)")).toHaveValue("30");

  const first = screen.getByRole("group", { name: "Tenant 1" });
  await within(first).findByRole("option", { name: "Sarah Williams (sarah@example.test)" });
  expect(within(first).queryByRole("option", { name: /James Anderson/ })).toBeNull();
  await userEvent.selectOptions(within(first).getByLabelText("Person"), "u-sarah");
  expect(within(first).getByLabelText("Lead tenant")).toBeChecked();

  await userEvent.click(screen.getByRole("button", { name: "Add tenant" }));
  const second = screen.getByRole("group", { name: "Tenant 2" });
  await userEvent.selectOptions(within(second).getByLabelText("Who"), "new");
  await userEvent.type(within(second).getByLabelText("Full name"), "Tom Reid");
  await userEvent.type(within(second).getByLabelText("Email"), "tom@example.test");

  await userEvent.click(screen.getByRole("button", { name: "Create draft tenancy" }));
  expect(await screen.findByRole("heading", { level: 1, name: "15 Alder Court, London E14 9XY" })).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("Draft tenancy created");
  expect(body).toEqual({
    property_id: "p-alder",
    start_date: "2027-01-20",
    end_date: "2028-01-19",
    rent_pence: 145000,
    rent_frequency: "monthly",
    notice_period_days: 30,
    tenants: [
      { user_id: "u-sarah", full_name: null, email: null, is_lead: true },
      { user_id: null, full_name: "Tom Reid", email: "tom@example.test", is_lead: false },
    ],
  });
});

test("create form validates dates, rent and tenants", async () => {
  signIn("agency_admin");
  renderWithProviders(<AppRoutes />, { route: "/tenancies/new" });
  await screen.findByRole("heading", { level: 1, name: "New tenancy" });
  await screen.findByRole("option", { name: "15 Alder Court, London E14 9XY" });
  await userEvent.click(screen.getByRole("button", { name: "Create draft tenancy" }));
  expect(screen.getByLabelText("Property")).toHaveFocus();
  expect(screen.getByLabelText("Start date")).toHaveAccessibleDescription("Choose a start date");
  expect(screen.getByLabelText("Rent (£)")).toHaveAccessibleDescription("Enter the rent in pounds, like 1850");
  expect(within(screen.getByRole("group", { name: "Tenant 1" })).getByLabelText("Person")).toHaveAccessibleDescription("Choose a person");

  await userEvent.selectOptions(screen.getByLabelText("Property"), "p-alder");
  fireEvent.change(screen.getByLabelText("Start date"), { target: { value: "2027-01-20" } });
  fireEvent.change(screen.getByLabelText("End date (optional)"), { target: { value: "2027-01-01" } });
  await userEvent.clear(screen.getByLabelText("Notice period (days)"));
  await userEvent.type(screen.getByLabelText("Notice period (days)"), "400");
  await userEvent.click(screen.getByRole("button", { name: "Remove tenant 1" }));
  await userEvent.click(screen.getByRole("button", { name: "Create draft tenancy" }));
  expect(screen.getByLabelText("End date (optional)")).toHaveFocus();
  expect(screen.getByLabelText("End date (optional)")).toHaveAccessibleDescription("Leave blank for a periodic tenancy. The end date must be after the start date");
  expect(screen.getByLabelText("Notice period (days)")).toHaveAccessibleDescription("Enter a number of days from 0 to 365");
  expect(screen.getByText("Add at least one tenant")).toBeInTheDocument();
});

test("draft tenancy: edit terms, save tenants and activate", async () => {
  signIn("agency_admin");
  const state = tenancyReturns(tenancyFixture({ status: "draft", tenants: [TENANT_SARAH, TENANT_TOM_INVITE] }));
  let patch: unknown = null;
  let tenants: unknown = null;
  let activateCalls = 0;
  server.use(
    http.patch("*/api/v1/tenancies/t-riverside", async ({ request }) => {
      patch = await request.json();
      return HttpResponse.json(state.t);
    }),
    http.put("*/api/v1/tenancies/t-riverside/tenants", async ({ request }) => {
      tenants = await request.json();
      return HttpResponse.json(state.t);
    }),
    http.post("*/api/v1/tenancies/t-riverside/activate", () => {
      activateCalls += 1;
      if (activateCalls === 1) {
        return HttpResponse.json(
          { type: "conflict", title: "Conflict", status: 409, detail: "another active tenancy overlaps these dates" },
          { status: 409 },
        );
      }
      state.t = tenancyFixture({ status: "active", tenants: [TENANT_SARAH, { ...TENANT_TOM_INVITE, user_id: "u-tom", pending_invite: false }] });
      return HttpResponse.json(state.t);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  expect(await screen.findByText("Draft")).toBeInTheDocument();
  const tenantsCard = screen.getByRole("region", { name: "Tenants" });
  expect(within(tenantsCard).getByText("Invite pending")).toBeInTheDocument();

  const terms = screen.getByRole("region", { name: "Edit draft" });
  const rent = within(terms).getByLabelText("Rent (£)");
  expect(rent).toHaveValue("1850");
  await userEvent.clear(rent);
  await userEvent.type(rent, "1900");
  await userEvent.click(within(terms).getByRole("button", { name: "Save terms" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Tenancy updated");
  expect(patch).toEqual({ start_date: "2026-12-01", end_date: "2027-11-30", rent_pence: 190000, rent_frequency: "monthly", notice_period_days: 30 });

  const editor = screen.getByRole("region", { name: "Edit tenants" });
  await userEvent.click(within(within(editor).getByRole("group", { name: "Tenant 2" })).getByLabelText("Lead tenant"));
  await userEvent.click(within(editor).getByRole("button", { name: "Save tenants" }));
  await vi.waitFor(() =>
    expect(tenants).toEqual({
      tenants: [
        { user_id: "u-sarah", full_name: null, email: null, is_lead: false },
        { user_id: null, full_name: "Tom Reid", email: "tom@example.test", is_lead: true },
      ],
    }),
  );

  await userEvent.click(screen.getByRole("button", { name: "Activate tenancy" }));
  const dialog = screen.getByRole("dialog", { name: "Activate this tenancy?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Activate" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("another active tenancy overlaps these dates");
  await userEvent.click(within(dialog).getByRole("button", { name: "Activate" }));
  // an earlier toast may still be showing, so wait for the text rather than the first status element
  await vi.waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Tenancy activated"));
  expect(await screen.findByText("Active")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Edit draft" })).toBeNull();
});

test("active tenancy: only notice period and lead can change, and it can be ended", async () => {
  signIn("agency_admin");
  const tom = { ...TENANT_TOM_INVITE, user_id: "u-tom", pending_invite: false };
  const state = tenancyReturns(tenancyFixture({ tenants: [TENANT_SARAH, tom] }));
  let patch: unknown = null;
  let tenants: unknown = null;
  let ended: unknown = null;
  server.use(
    http.patch("*/api/v1/tenancies/t-riverside", async ({ request }) => {
      patch = await request.json();
      return HttpResponse.json(state.t);
    }),
    http.put("*/api/v1/tenancies/t-riverside/tenants", async ({ request }) => {
      tenants = await request.json();
      return HttpResponse.json(state.t);
    }),
    http.post("*/api/v1/tenancies/t-riverside/end", async ({ request }) => {
      ended = await request.json();
      state.t = tenancyFixture({ status: "ended", ended_on: "2027-06-30", end_reason: "notice_given", tenants: [TENANT_SARAH, tom] });
      return HttpResponse.json(state.t);
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const notice = await screen.findByLabelText("Notice period (days)");
  expect(screen.queryByLabelText("Start date")).toBeNull();
  expect(screen.queryByLabelText("Rent (£)")).toBeNull();
  await userEvent.clear(notice);
  await userEvent.type(notice, "60");
  await userEvent.click(screen.getByRole("button", { name: "Save notice period" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Notice period updated");
  expect(patch).toEqual({ notice_period_days: 60 });

  const lead = screen.getByRole("group", { name: "Lead tenant" });
  await userEvent.click(within(lead).getByLabelText("Tom Reid"));
  await userEvent.click(screen.getByRole("button", { name: "Change lead tenant" }));
  await vi.waitFor(() =>
    expect(tenants).toEqual({
      tenants: [
        { user_id: "u-sarah", full_name: null, email: null, is_lead: false },
        { user_id: "u-tom", full_name: null, email: null, is_lead: true },
      ],
    }),
  );

  await userEvent.click(screen.getByRole("button", { name: "End tenancy" }));
  const dialog = screen.getByRole("dialog", { name: "End this tenancy?" });
  fireEvent.change(within(dialog).getByLabelText("Last day of the tenancy"), { target: { value: "2026-11-01" } });
  await userEvent.click(within(dialog).getByRole("button", { name: "End tenancy" }));
  expect(within(dialog).getByLabelText("Last day of the tenancy")).toHaveAccessibleDescription("The end date can't be before the start date (01 Dec 2026)");
  fireEvent.change(within(dialog).getByLabelText("Last day of the tenancy"), { target: { value: "2027-06-30" } });
  await userEvent.selectOptions(within(dialog).getByLabelText("Reason"), "notice_given");
  await userEvent.click(within(dialog).getByRole("button", { name: "End tenancy" }));
  await vi.waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Tenancy ended"));
  expect(ended).toEqual({ ended_on: "2027-06-30", end_reason: "notice_given" });
  const details = await screen.findByRole("region", { name: "Tenancy details" });
  expect(await within(details).findByText("30 Jun 2027")).toBeInTheDocument();
  expect(within(details).getByText("Notice given")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "End tenancy" })).toBeNull();
});

test("landlords see the tenancy read-only", async () => {
  signIn("landlord");
  tenancyReturns(tenancyFixture({ can_manage: false }));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  expect(await screen.findByText("Sarah Williams")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Sarah Williams" })).toBeNull();
  expect(screen.queryByLabelText("Notice period (days)")).toBeNull();
  expect(screen.queryByRole("button", { name: "End tenancy" })).toBeNull();
});

test("agency staff can open a tenant's person record", async () => {
  signIn("agency_staff");
  tenancyReturns(tenancyFixture());
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  expect(await screen.findByRole("link", { name: "Sarah Williams" })).toHaveAttribute("href", "/people/u-sarah");
});

test("property detail lists tenancies and offers to create one", async () => {
  signIn("agency_admin");
  server.use(
    http.get("*/api/v1/tenancies", ({ request }) => {
      expect(new URL(request.url).searchParams.get("property_id")).toBe("p-alder");
      return HttpResponse.json({ items: TENANCY_LIST, next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-alder" });
  const card = await screen.findByRole("region", { name: "Tenancies" });
  const row = await within(card).findByRole("link", { name: /Sarah Williams/ });
  expect(row).toHaveAttribute("href", "/tenancies/t-riverside");
  expect(within(row).getByText("01 Dec 2026 to 30 Nov 2027")).toBeInTheDocument();
  expect(within(card).getByRole("link", { name: "Create tenancy" })).toHaveAttribute("href", "/tenancies/new?property=p-alder");
});
```

`frontend/src/pages/tenancies/my-tenancy.test.tsx`:
```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, TENANCY_LIST, tenancyFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function asTenant() {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant"))));
}

test("tenant sees the prototype My tenancy page", async () => {
  asTenant();
  server.use(
    http.get("*/api/v1/tenancies", ({ request }) => {
      expect(new URL(request.url).searchParams.get("status")).toBe("active");
      return HttpResponse.json({ items: TENANCY_LIST, next_cursor: null });
    }),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ can_manage: false }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  expect(await screen.findByRole("heading", { level: 1, name: "My tenancy" })).toBeInTheDocument();
  expect(await screen.findByText("01 Dec 2026 to 30 Nov 2027")).toBeInTheDocument();
  const details = screen.getByRole("region", { name: "Tenancy details" });
  expect(within(details).getByText("Monthly rent")).toBeInTheDocument();
  expect(within(details).getByText("£1,850")).toBeInTheDocument();
  expect(within(details).getByText("England")).toBeInTheDocument();
  expect(within(details).getByText("30 days")).toBeInTheDocument();
  const docs = screen.getByRole("region", { name: "Agreement documents" });
  expect(within(docs).getByText("Coming soon")).toBeInTheDocument();
  const property = screen.getByRole("region", { name: "Property information" });
  expect(within(property).getByText("24 Riverside Apartments, London E14 2AB")).toBeInTheDocument();
  expect(within(property).getByText("Flat")).toBeInTheDocument();
  const landlord = screen.getByRole("region", { name: "Landlord details" });
  expect(within(landlord).getByText("James Anderson")).toBeInTheDocument();
  expect(within(landlord).getByText("Through your agency")).toBeInTheDocument();
  expect(screen.getByText("Prime Property Management", { selector: "dd" })).toBeInTheDocument();
});

test("a periodic weekly tenancy is shown as such", async () => {
  asTenant();
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () =>
      HttpResponse.json(tenancyFixture({ end_date: null, rent_pence: 42500, rent_frequency: "weekly" })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  const details = await screen.findByRole("region", { name: "Tenancy details" });
  expect(await within(details).findByText("Weekly rent")).toBeInTheDocument();
  expect(within(details).getByText("£425")).toBeInTheDocument();
  expect(within(details).getByText("Periodic (no fixed end)")).toBeInTheDocument();
});

test("no active tenancy shows an explanation", async () => {
  asTenant();
  server.use(http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: [], next_cursor: null })));
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  expect(await screen.findByText("You don't have an active tenancy")).toBeInTheDocument();
});

test("with two active tenancies the tenant can choose", async () => {
  asTenant();
  const second = { ...TENANCY_LIST[0], id: "t-canal", property_address: "Flat 3, Canal House, London N1 7AA", start_date: "2027-02-01" };
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: [second, TENANCY_LIST[0]], next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture())),
    http.get("*/api/v1/tenancies/t-canal", () =>
      HttpResponse.json(tenancyFixture({ id: "t-canal", property_address: "Flat 3, Canal House, London N1 7AA", start_date: "2027-02-01" })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  const select = await screen.findByLabelText("Tenancy");
  expect(select).toHaveValue("t-riverside");
  await userEvent.selectOptions(select, "t-canal");
  const property = await screen.findByRole("region", { name: "Property information" });
  expect(await within(property).findByText("Flat 3, Canal House, London N1 7AA")).toBeInTheDocument();
});
```

- [ ] **Step 4: Run the tests to verify they fail**

Run: `npx vitest run src/pages/tenancies`
Expected: FAIL - `Cannot find module './TenantsEditor'`; `/tenancies/...` render "Page not found"; `/tenancy` renders "Coming soon".

- [ ] **Step 5: Implement**

`frontend/src/pages/tenancies/queries.ts`:
```ts
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";

export function useTenancyQuery(tenancyId: string, enabled = true) {
  return useQuery({
    queryKey: ["tenancy", tenancyId],
    enabled: enabled && tenancyId !== "",
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/tenancies/{tenancy_id}", { params: { path: { tenancy_id: tenancyId } } })),
  });
}

export function useMembers() {
  return useQuery({
    queryKey: ["members", "all"],
    queryFn: async () => unwrap(await api.GET("/api/v1/members", { params: { query: { limit: 100 } } })).items,
  });
}

export function termText(t: { start_date: string; end_date?: string | null }, formatDate: (iso: string) => string): string {
  return `${formatDate(t.start_date)} to ${t.end_date ? formatDate(t.end_date) : "periodic"}`;
}
```

`frontend/src/pages/tenancies/TermsFields.tsx`:
```tsx
import type { FieldErrors } from "@/api/errors";
import { poundsToPence } from "@/lib/format";
import { RENT_FREQUENCY_LABELS, toOptions } from "@/lib/labels";
import { DateField, SelectField, TextField } from "@/ui";

export type TermsValues = { start_date: string; end_date: string; rent: string; rent_frequency: string; notice_period_days: string };

export const EMPTY_TERMS: TermsValues = { start_date: "", end_date: "", rent: "", rent_frequency: "monthly", notice_period_days: "30" };

const DAYS = /^\d{1,3}$/;

export function validateNotice(value: string): FieldErrors {
  return DAYS.test(value) && Number(value) <= 365 ? {} : { notice_period_days: "Enter a number of days from 0 to 365" };
}

export function validateTerms(v: TermsValues): FieldErrors {
  const errors: FieldErrors = {};
  if (!v.start_date) errors.start_date = "Choose a start date";
  if (v.end_date && v.start_date && v.end_date <= v.start_date) errors.end_date = "The end date must be after the start date";
  const pence = poundsToPence(v.rent);
  if (pence === null || pence <= 0) errors.rent_pence = "Enter the rent in pounds, like 1850";
  return { ...errors, ...validateNotice(v.notice_period_days) };
}

export function TermsFields({ values, onChange, errors }: { values: TermsValues; onChange: (v: TermsValues) => void; errors: FieldErrors }) {
  const set = (key: keyof TermsValues) => (v: string) => onChange({ ...values, [key]: v });
  return (
    <div className="grid gap-3 md:grid-cols-2">
      <DateField label="Start date" name="start_date" value={values.start_date} onChange={set("start_date")} error={errors.start_date} required />
      <DateField
        label="End date (optional)"
        name="end_date"
        value={values.end_date}
        onChange={set("end_date")}
        min={values.start_date || undefined}
        error={errors.end_date}
        hint="Leave blank for a periodic tenancy."
      />
      <TextField label="Rent (£)" name="rent" value={values.rent} onChange={set("rent")} error={errors.rent_pence} inputMode="decimal" maxLength={13} required />
      <SelectField label="Rent is paid" name="rent_frequency" value={values.rent_frequency} onChange={set("rent_frequency")} options={toOptions(RENT_FREQUENCY_LABELS)} error={errors.rent_frequency} />
      <TextField label="Notice period (days)" name="notice_period_days" value={values.notice_period_days} onChange={set("notice_period_days")} error={errors.notice_period_days} inputMode="numeric" maxLength={3} required />
    </div>
  );
}
```

`frontend/src/pages/tenancies/TenantsEditor.tsx`:
```tsx
import { useId } from "react";
import type { components } from "@/api/schema";
import type { FieldErrors } from "@/api/errors";
import { isEmail } from "@/lib/validation";
import { Button, SelectField, TextField } from "@/ui";
import { useMembers } from "./queries";

type TenancyOut = components["schemas"]["TenancyOut"];
type TenantIn = components["schemas"]["TenantIn"];

export type TenantRow = { key: string; mode: "existing" | "new"; userId: string; fullName: string; email: string; isLead: boolean; label?: string };

let rowCounter = 0;
export function newTenantRow(isLead = false): TenantRow {
  rowCounter += 1;
  return { key: `row-${rowCounter}`, mode: "existing", userId: "", fullName: "", email: "", isLead };
}

export function rowsFromTenancy(t: TenancyOut): TenantRow[] {
  return t.tenants.map((x) =>
    x.user_id
      ? { key: x.id, mode: "existing", userId: x.user_id, fullName: x.full_name, email: x.email ?? "", isLead: x.is_lead, label: x.full_name }
      : { key: x.id, mode: "new", userId: "", fullName: x.full_name, email: x.email ?? "", isLead: x.is_lead },
  );
}

export function toTenantIn(r: TenantRow): TenantIn {
  return r.mode === "existing"
    ? { user_id: r.userId, full_name: null, email: null, is_lead: r.isLead }
    : { user_id: null, full_name: r.fullName.trim(), email: r.email.trim(), is_lead: r.isLead };
}

export function validateTenants(rows: TenantRow[]): FieldErrors {
  const errors: FieldErrors = {};
  if (rows.length === 0) errors.tenants = "Add at least one tenant";
  else if (rows.filter((r) => r.isLead).length !== 1) errors.tenants = "Choose one lead tenant";
  const users = new Set<string>();
  const emails = new Set<string>();
  rows.forEach((r, i) => {
    if (r.mode === "existing") {
      if (!r.userId) errors[`tenants.${i}.user_id`] = "Choose a person";
      else if (users.has(r.userId)) errors[`tenants.${i}.user_id`] = "This person is already a tenant";
      users.add(r.userId);
      return;
    }
    if (!r.fullName.trim()) errors[`tenants.${i}.full_name`] = "Enter the tenant's full name";
    if (!isEmail(r.email)) {
      errors[`tenants.${i}.email`] = "Enter a valid email address, like name@example.com";
      return;
    }
    const key = r.email.trim().toLowerCase();
    if (emails.has(key)) errors[`tenants.${i}.email`] = "This email is already used for another tenant";
    emails.add(key);
  });
  return errors;
}

export function TenantsEditor({ rows, onChange, errors }: { rows: TenantRow[]; onChange: (rows: TenantRow[]) => void; errors: FieldErrors }) {
  const leadName = useId();
  const members = useMembers();
  const people = new Map<string, string>();
  for (const m of members.data ?? []) {
    if ((m.role === "tenant" || m.role === "applicant") && m.status !== "removed" && !people.has(m.user_id)) {
      people.set(m.user_id, `${m.full_name} (${m.email})`);
    }
  }
  const update = (i: number, change: Partial<TenantRow>) => onChange(rows.map((r, j) => (j === i ? { ...r, ...change } : r)));
  const setLead = (i: number) => onChange(rows.map((r, j) => ({ ...r, isLead: j === i })));
  const remove = (i: number) => {
    const next = rows.filter((_, j) => j !== i);
    if (next.length > 0 && !next.some((r) => r.isLead)) next[0] = { ...next[0], isLead: true };
    onChange(next);
  };

  return (
    <fieldset className="space-y-3">
      <legend className="text-sm font-semibold text-navy">Tenants</legend>
      {errors.tenants && <p role="alert" className="text-xs font-semibold text-red-700">{errors.tenants}</p>}
      {rows.map((r, i) => {
        const options = [{ value: "", label: members.isPending ? "Loading people" : "Choose a person" }, ...[...people].map(([value, text]) => ({ value, label: text }))];
        if (r.userId && !people.has(r.userId)) options.push({ value: r.userId, label: r.label ?? r.fullName });
        return (
          <fieldset key={r.key} className="space-y-3 rounded-xl border border-line p-3">
            <legend className="px-1 text-sm font-semibold text-navy">Tenant {i + 1}</legend>
            <SelectField
              label="Who"
              name={`tenants.${i}.mode`}
              value={r.mode}
              onChange={(mode) => update(i, { mode: mode as TenantRow["mode"], userId: "", label: undefined })}
              options={[
                { value: "existing", label: "Someone already in the agency" },
                { value: "new", label: "A new person (invited when the tenancy starts)" },
              ]}
            />
            {r.mode === "existing" ? (
              <SelectField label="Person" name={`tenants.${i}.user_id`} value={r.userId} onChange={(userId) => update(i, { userId })} options={options} error={errors[`tenants.${i}.user_id`]} required />
            ) : (
              <div className="grid gap-3 md:grid-cols-2">
                <TextField label="Full name" name={`tenants.${i}.full_name`} value={r.fullName} onChange={(fullName) => update(i, { fullName })} error={errors[`tenants.${i}.full_name`]} maxLength={200} autoComplete="off" required />
                <TextField label="Email" name={`tenants.${i}.email`} type="email" inputMode="email" value={r.email} onChange={(email) => update(i, { email })} error={errors[`tenants.${i}.email`]} autoComplete="off" required />
              </div>
            )}
            <div className="flex items-center justify-between gap-2">
              <label className="flex min-h-11 items-center gap-2 text-sm font-semibold text-navy">
                <input type="radio" name={leadName} checked={r.isLead} onChange={() => setLead(i)} className="h-5 w-5 text-primary" />
                Lead tenant
              </label>
              <Button type="button" variant="ghost" aria-label={`Remove tenant ${i + 1}`} onClick={() => remove(i)}>Remove</Button>
            </div>
          </fieldset>
        );
      })}
      <Button
        type="button"
        variant="secondary"
        className="w-full md:w-auto"
        onClick={() => onChange([...rows, newTenantRow(rows.length === 0)])}
      >
        Add tenant
      </Button>
    </fieldset>
  );
}
```

`frontend/src/pages/tenancies/TenancyNew.tsx`:
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { poundsToPence } from "@/lib/format";
import { Button, Card, FormError, PageHeader, SelectField, useFocusFirstError, useToast } from "@/ui";
import { Forbidden } from "../Forbidden";
import { usePropertyOptions, usePropertyQuery } from "../properties/queries";
import { TenantsEditor, newTenantRow, toTenantIn, validateTenants, type TenantRow } from "./TenantsEditor";
import { EMPTY_TERMS, TermsFields, validateTerms, type TermsValues } from "./TermsFields";

type TenancyIn = components["schemas"]["TenancyIn"];

export function TenancyNew() {
  const { can } = useAuth();
  if (!can("tenancies.manage")) return <Forbidden />;
  return <TenancyNewForm />;
}

function FixedProperty({ propertyId }: { propertyId: string }) {
  const property = usePropertyQuery(propertyId);
  if (!property.data) return <p className="text-sm text-body">Loading the property</p>;
  const p = property.data;
  return (
    <div>
      <p className="text-sm text-body">Property</p>
      <p className="text-sm font-semibold text-navy">{`${p.address_line1}, ${p.town} ${p.postcode}`}</p>
    </div>
  );
}

function TenancyNewForm() {
  const [params] = useSearchParams();
  const fixedProperty = params.get("property") ?? "";
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();
  const options = usePropertyOptions();
  const formRef = useRef<HTMLFormElement>(null);
  const [propertyId, setPropertyId] = useState(fixedProperty);
  const [terms, setTerms] = useState<TermsValues>(EMPTY_TERMS);
  const [rows, setRows] = useState<TenantRow[]>(() => [newTenantRow(true)]);
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);

  const create = useMutation({
    mutationFn: async () => {
      const body: TenancyIn = {
        property_id: propertyId,
        start_date: terms.start_date,
        end_date: terms.end_date || null,
        rent_pence: poundsToPence(terms.rent) ?? 0,
        rent_frequency: terms.rent_frequency as TenancyIn["rent_frequency"],
        notice_period_days: Number(terms.notice_period_days),
        tenants: rows.map(toTenantIn),
      };
      return unwrap(await api.POST("/api/v1/tenancies", { body }));
    },
    onSuccess: async (t) => {
      await queryClient.invalidateQueries({ queryKey: ["tenancies"] });
      await queryClient.invalidateQueries({ queryKey: ["property", propertyId] });
      toast.show("Draft tenancy created");
      navigate(`/tenancies/${t.id}`);
    },
    onError: () => setAttempt((a) => a + 1),
  });

  const errors: FieldErrors = { ...fieldErrors(create.error), ...clientErrors };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found: FieldErrors = {
      ...(propertyId ? {} : { property_id: "Choose a property" }),
      ...validateTerms(terms),
      ...validateTenants(rows),
    };
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    create.mutate();
  };

  return (
    <div className="space-y-4">
      <PageHeader back={fixedProperty ? `/properties/${fixedProperty}` : "/properties"} title="New tenancy" subtitle="Creates a draft. Nothing is shared with tenants until you activate it." />
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-4">
        <Card title="Terms">
          <div className="space-y-3">
            {fixedProperty ? (
              <FixedProperty propertyId={fixedProperty} />
            ) : (
              <SelectField
                label="Property"
                name="property_id"
                value={propertyId}
                onChange={setPropertyId}
                options={[{ value: "", label: options.isPending ? "Loading properties" : "Choose a property" }, ...(options.data ?? [])]}
                error={errors.property_id}
                required
              />
            )}
            <TermsFields values={terms} onChange={setTerms} errors={errors} />
          </div>
        </Card>
        <Card title="Tenants">
          <TenantsEditor rows={rows} onChange={setRows} errors={errors} />
        </Card>
        <FormError error={create.error} fallback="Could not create the tenancy. Please try again." />
        <div className="flex flex-col-reverse gap-2 md:flex-row md:justify-end">
          <Link
            to={fixedProperty ? `/properties/${fixedProperty}` : "/properties"}
            className="inline-flex h-11 items-center justify-center rounded-xl border border-line bg-white px-4 text-sm font-semibold text-navy hover:bg-surface"
          >
            Cancel
          </Link>
          <Button type="submit" loading={create.isPending}>Create draft tenancy</Button>
        </div>
      </form>
    </div>
  );
}
```

`frontend/src/pages/tenancies/DraftManagement.tsx`:
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { penceToPounds, poundsToPence } from "@/lib/format";
import { Button, Card, Dialog, FormError, useFocusFirstError, useToast } from "@/ui";
import { TenantsEditor, rowsFromTenancy, toTenantIn, validateTenants, type TenantRow } from "./TenantsEditor";
import { TermsFields, validateTerms, type TermsValues } from "./TermsFields";

type TenancyOut = components["schemas"]["TenancyOut"];
type TenancyUpdate = components["schemas"]["TenancyUpdate"];

function useRefresh(tenancy: TenancyOut) {
  const queryClient = useQueryClient();
  return async () => {
    await queryClient.invalidateQueries({ queryKey: ["tenancy", tenancy.id] });
    await queryClient.invalidateQueries({ queryKey: ["tenancies"] });
    await queryClient.invalidateQueries({ queryKey: ["property", tenancy.property_id] });
  };
}

export function DraftManagement({ tenancy }: { tenancy: TenancyOut }) {
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <TermsCard tenancy={tenancy} />
      <TenantsEditCard tenancy={tenancy} />
      <ActivateCard tenancy={tenancy} />
    </div>
  );
}

function TermsCard({ tenancy }: { tenancy: TenancyOut }) {
  const toast = useToast();
  const refresh = useRefresh(tenancy);
  const formRef = useRef<HTMLFormElement>(null);
  const [terms, setTerms] = useState<TermsValues>({
    start_date: tenancy.start_date,
    end_date: tenancy.end_date ?? "",
    rent: penceToPounds(tenancy.rent_pence),
    rent_frequency: tenancy.rent_frequency,
    notice_period_days: String(tenancy.notice_period_days),
  });
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);
  const save = useMutation({
    mutationFn: async () => {
      const body: TenancyUpdate = {
        start_date: terms.start_date,
        end_date: terms.end_date || null,
        rent_pence: poundsToPence(terms.rent) ?? 0,
        rent_frequency: terms.rent_frequency as TenancyUpdate["rent_frequency"],
        notice_period_days: Number(terms.notice_period_days),
      };
      return unwrap(await api.PATCH("/api/v1/tenancies/{tenancy_id}", { params: { path: { tenancy_id: tenancy.id } }, body }));
    },
    onSuccess: async () => {
      await refresh();
      toast.show("Tenancy updated");
    },
    onError: () => setAttempt((a) => a + 1),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateTerms(terms);
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    save.mutate();
  };
  return (
    <Card title="Edit draft">
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
        <TermsFields values={terms} onChange={setTerms} errors={{ ...fieldErrors(save.error), ...clientErrors }} />
        <FormError error={save.error} fallback="Could not save the terms" />
        <Button type="submit" className="w-full md:w-auto" loading={save.isPending}>Save terms</Button>
      </form>
    </Card>
  );
}

function TenantsEditCard({ tenancy }: { tenancy: TenancyOut }) {
  const toast = useToast();
  const refresh = useRefresh(tenancy);
  const formRef = useRef<HTMLFormElement>(null);
  const [rows, setRows] = useState<TenantRow[]>(() => rowsFromTenancy(tenancy));
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.PUT("/api/v1/tenancies/{tenancy_id}/tenants", {
          params: { path: { tenancy_id: tenancy.id } },
          body: { tenants: rows.map(toTenantIn) },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Tenants saved");
    },
    onError: () => setAttempt((a) => a + 1),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateTenants(rows);
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    save.mutate();
  };
  return (
    <Card title="Edit tenants">
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
        <TenantsEditor rows={rows} onChange={setRows} errors={{ ...fieldErrors(save.error), ...clientErrors }} />
        <FormError error={save.error} fallback="Could not save the tenants" />
        <Button type="submit" className="w-full md:w-auto" loading={save.isPending}>Save tenants</Button>
      </form>
    </Card>
  );
}

function ActivateCard({ tenancy }: { tenancy: TenancyOut }) {
  const toast = useToast();
  const refresh = useRefresh(tenancy);
  const [confirming, setConfirming] = useState(false);
  const activate = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/tenancies/{tenancy_id}/activate", { params: { path: { tenancy_id: tenancy.id } } })),
    onSuccess: async () => {
      setConfirming(false);
      await refresh();
      toast.show("Tenancy activated");
    },
  });
  const close = () => {
    activate.reset();
    setConfirming(false);
  };
  return (
    <Card title="Start the tenancy">
      <p className="text-sm text-body">Activate when the tenancy is agreed. Save any changes to the terms and tenants first.</p>
      <Button className="mt-3 w-full md:w-auto" onClick={() => setConfirming(true)}>Activate tenancy</Button>
      <Dialog
        open={confirming}
        title="Activate this tenancy?"
        onClose={close}
        actions={
          <>
            <Button variant="secondary" onClick={close}>Cancel</Button>
            <Button loading={activate.isPending} onClick={() => activate.mutate()}>Activate</Button>
          </>
        }
      >
        <p>The rent and dates are locked once the tenancy is active. Tenants with an account get access straight away; anyone else is invited to create one.</p>
        <p className="mt-2">Any open listing for this property is closed.</p>
        {activate.error != null && (
          <p role="alert" className="mt-3 rounded-xl bg-red-50 px-3 py-2 font-medium text-red-700">
            {errorText(activate.error, "Could not activate the tenancy")}
          </p>
        )}
      </Dialog>
    </Card>
  );
}
```

`frontend/src/pages/tenancies/ActiveManagement.tsx`:
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState, type FormEvent } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { formatDate } from "@/lib/format";
import { END_REASON_LABELS, toOptions } from "@/lib/labels";
import { Button, Card, DateField, Dialog, FormError, SelectField, TextField, useFocusFirstError, useToast } from "@/ui";
import { validateNotice } from "./TermsFields";

type TenancyOut = components["schemas"]["TenancyOut"];
type TenancyEndIn = components["schemas"]["TenancyEndIn"];

function useRefresh(tenancy: TenancyOut) {
  const queryClient = useQueryClient();
  return async () => {
    await queryClient.invalidateQueries({ queryKey: ["tenancy", tenancy.id] });
    await queryClient.invalidateQueries({ queryKey: ["tenancies"] });
    await queryClient.invalidateQueries({ queryKey: ["property", tenancy.property_id] });
  };
}

export function ActiveManagement({ tenancy }: { tenancy: TenancyOut }) {
  const withAccounts = tenancy.tenants.filter((t) => t.user_id);
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <NoticeCard tenancy={tenancy} />
      {withAccounts.length > 1 && <LeadCard tenancy={tenancy} />}
      <EndCard tenancy={tenancy} />
    </div>
  );
}

function NoticeCard({ tenancy }: { tenancy: TenancyOut }) {
  const toast = useToast();
  const refresh = useRefresh(tenancy);
  const [value, setValue] = useState(String(tenancy.notice_period_days));
  const [error, setError] = useState<string | undefined>();
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.PATCH("/api/v1/tenancies/{tenancy_id}", {
          params: { path: { tenancy_id: tenancy.id } },
          body: { notice_period_days: Number(value) },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Notice period updated");
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateNotice(value);
    setError(found.notice_period_days);
    if (!found.notice_period_days) save.mutate();
  };
  return (
    <Card title="Notice period">
      <form noValidate onSubmit={submit} className="space-y-3">
        <p className="text-sm text-body">Rent and dates are locked while the tenancy is active. To correct them, end this tenancy and create a new one.</p>
        <TextField
          label="Notice period (days)"
          name="notice_period_days"
          value={value}
          onChange={setValue}
          error={error ?? fieldErrors(save.error).notice_period_days}
          inputMode="numeric"
          maxLength={3}
          required
        />
        <FormError error={save.error} fallback="Could not save the notice period" />
        <Button type="submit" className="w-full md:w-auto" loading={save.isPending}>Save notice period</Button>
      </form>
    </Card>
  );
}

function LeadCard({ tenancy }: { tenancy: TenancyOut }) {
  const toast = useToast();
  const refresh = useRefresh(tenancy);
  const groupName = useId();
  const [lead, setLead] = useState(tenancy.tenants.find((t) => t.is_lead)?.user_id ?? "");
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.PUT("/api/v1/tenancies/{tenancy_id}/tenants", {
          params: { path: { tenancy_id: tenancy.id } },
          body: {
            tenants: tenancy.tenants
              .filter((t) => t.user_id)
              .map((t) => ({ user_id: t.user_id, full_name: null, email: null, is_lead: t.user_id === lead })),
          },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Lead tenant changed");
    },
  });
  return (
    <Card title="Lead tenant">
      <fieldset className="space-y-1">
        <legend className="mb-1 text-sm text-body">Lead tenant</legend>
        {tenancy.tenants
          .filter((t) => t.user_id)
          .map((t) => (
            <label key={t.id} className="flex min-h-11 items-center gap-2 text-sm font-semibold text-navy">
              <input type="radio" name={groupName} checked={lead === t.user_id} onChange={() => setLead(t.user_id ?? "")} className="h-5 w-5" />
              {t.full_name}
            </label>
          ))}
      </fieldset>
      <FormError error={save.error} fallback="Could not change the lead tenant" />
      <Button className="mt-3 w-full md:w-auto" loading={save.isPending} onClick={() => save.mutate()}>Change lead tenant</Button>
    </Card>
  );
}

function EndCard({ tenancy }: { tenancy: TenancyOut }) {
  const toast = useToast();
  const refresh = useRefresh(tenancy);
  const formRef = useRef<HTMLFormElement>(null);
  const [open, setOpen] = useState(false);
  const [endedOn, setEndedOn] = useState("");
  const [reason, setReason] = useState("notice_given");
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);
  const end = useMutation({
    mutationFn: async () => {
      const body: TenancyEndIn = { ended_on: endedOn, end_reason: reason as TenancyEndIn["end_reason"] };
      return unwrap(await api.POST("/api/v1/tenancies/{tenancy_id}/end", { params: { path: { tenancy_id: tenancy.id } }, body }));
    },
    onSuccess: async () => {
      setOpen(false);
      await refresh();
      toast.show("Tenancy ended");
    },
    onError: () => setAttempt((a) => a + 1),
  });
  const close = () => {
    end.reset();
    setClientErrors({});
    setOpen(false);
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found: FieldErrors = {};
    if (!endedOn) found.ended_on = "Choose the last day of the tenancy";
    else if (endedOn < tenancy.start_date) found.ended_on = `The end date can't be before the start date (${formatDate(tenancy.start_date)})`;
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    end.mutate();
  };
  const errors = { ...fieldErrors(end.error), ...clientErrors };
  return (
    <Card title="End the tenancy">
      <p className="text-sm text-body">Tenants lose access when they have no other active tenancy with your agency.</p>
      <Button variant="destructive" className="mt-3 w-full md:w-auto" onClick={() => setOpen(true)}>End tenancy</Button>
      <Dialog open={open} title="End this tenancy?" onClose={close}>
        <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
          <DateField label="Last day of the tenancy" name="ended_on" value={endedOn} onChange={setEndedOn} min={tenancy.start_date} error={errors.ended_on} required />
          <SelectField label="Reason" name="end_reason" value={reason} onChange={setReason} options={toOptions(END_REASON_LABELS)} error={errors.end_reason} />
          <FormError error={end.error} fallback="Could not end the tenancy" />
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="secondary" onClick={close}>Cancel</Button>
            <Button type="submit" variant="destructive" loading={end.isPending}>End tenancy</Button>
          </div>
        </form>
      </Dialog>
    </Card>
  );
}
```

`frontend/src/pages/tenancies/TenancyDetail.tsx`:
```tsx
import { Link, useParams } from "react-router-dom";
import type { components } from "@/api/schema";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatRent } from "@/lib/format";
import { END_REASON_LABELS, JURISDICTION_LABELS, label } from "@/lib/labels";
import { Badge, Card, KeyValue, LoadError, PageHeader, Spinner, StatusBadge } from "@/ui";
import { Forbidden } from "../Forbidden";
import { ActiveManagement } from "./ActiveManagement";
import { DraftManagement } from "./DraftManagement";
import { termText, useTenancyQuery } from "./queries";

type TenancyOut = components["schemas"]["TenancyOut"];

export function TenancyDetail() {
  const { tenancyId = "" } = useParams();
  const { can } = useAuth();
  if (!can("tenancies.view")) return <Forbidden />;
  return <TenancyDetailBody tenancyId={tenancyId} />;
}

function TenantsCard({ tenancy }: { tenancy: TenancyOut }) {
  const { can } = useAuth();
  return (
    <Card title="Tenants">
      <ul className="divide-y divide-surface">
        {tenancy.tenants.map((t) => (
          <li key={t.id} className="flex flex-wrap items-center gap-2 py-2.5">
            <div className="min-w-0 flex-1">
              {t.user_id && can("people.view") ? (
                <Link to={`/people/${t.user_id}`} className="block truncate text-sm font-semibold text-primary">{t.full_name}</Link>
              ) : (
                <p className="truncate text-sm font-semibold text-navy">{t.full_name}</p>
              )}
              {t.email && <p className="truncate text-xs text-body">{t.email}</p>}
            </div>
            {t.is_lead && <Badge tone="blue">Lead</Badge>}
            {t.pending_invite && <Badge tone="amber">Invite pending</Badge>}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function TenancyDetailBody({ tenancyId }: { tenancyId: string }) {
  const query = useTenancyQuery(tenancyId);
  if (query.isPending) return <Spinner />;
  if (query.isError) return <LoadError error={query.error} thing="tenancy" />;
  const t = query.data;
  return (
    <div className="space-y-4">
      <PageHeader back={`/properties/${t.property_id}`} title={t.property_address} subtitle={termText(t, formatDate)} />
      <StatusBadge status={t.status} />
      <div className="grid gap-4 md:grid-cols-2">
        <Card title="Tenancy details">
          <KeyValue
            rows={[
              { label: "Start", value: formatDate(t.start_date) },
              { label: "End", value: t.end_date ? formatDate(t.end_date) : "Periodic (no fixed end)" },
              { label: "Rent", value: formatRent(t.rent_pence, t.rent_frequency) },
              { label: "Notice period", value: `${t.notice_period_days} days` },
              { label: "Jurisdiction", value: label(JURISDICTION_LABELS, t.jurisdiction) },
              { label: "Landlord", value: t.landlord_names.join(", ") || "-" },
              ...(t.ended_on ? [{ label: "Ended on", value: formatDate(t.ended_on) }] : []),
              ...(t.end_reason ? [{ label: "End reason", value: label(END_REASON_LABELS, t.end_reason) }] : []),
            ]}
          />
        </Card>
        <TenantsCard tenancy={t} />
      </div>
      {t.can_manage && t.status === "draft" && <DraftManagement key={`${t.id}-draft`} tenancy={t} />}
      {t.can_manage && t.status === "active" && <ActiveManagement key={`${t.id}-active`} tenancy={t} />}
    </div>
  );
}
```

`frontend/src/pages/tenancies/TenanciesCard.tsx`:
```tsx
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatRent } from "@/lib/format";
import { Card, StatusBadge } from "@/ui";
import { termText } from "./queries";

type PropertyOut = components["schemas"]["PropertyOut"];

export function TenanciesCard({ property }: { property: PropertyOut }) {
  const { can } = useAuth();
  const canManage = can("tenancies.manage");
  const list = useQuery({
    queryKey: ["tenancies", { property_id: property.id }],
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/tenancies", { params: { query: { property_id: property.id, limit: 25 } } })).items,
  });
  return (
    <Card title="Tenancies">
      {list.isPending ? (
        <p className="text-sm text-body">Loading tenancies</p>
      ) : (list.data ?? []).length === 0 ? (
        <p className="text-sm text-body">No tenancies yet.</p>
      ) : (
        <ul className="divide-y divide-surface">
          {(list.data ?? []).map((t) => {
            const body = (
              <>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-semibold text-navy">{t.lead_tenant_name ?? "No lead tenant yet"}</span>
                  <span className="block text-xs text-body">{termText(t, formatDate)}</span>
                  <span className="block text-xs text-body">{formatRent(t.rent_pence, t.rent_frequency)}</span>
                </span>
                <StatusBadge status={t.status} />
              </>
            );
            return (
              <li key={t.id}>
                {canManage ? (
                  <Link to={`/tenancies/${t.id}`} className="flex items-center gap-3 py-2.5 hover:bg-surface">{body}</Link>
                ) : (
                  <div className="flex items-center gap-3 py-2.5">{body}</div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {canManage && !property.archived_at && (
        <Link to={`/tenancies/new?property=${property.id}`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
          Create tenancy
        </Link>
      )}
    </Card>
  );
}
```

`frontend/src/pages/tenancies/MyTenancy.tsx`:
```tsx
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatMoney } from "@/lib/format";
import { JURISDICTION_LABELS, PROPERTY_TYPE_LABELS, label } from "@/lib/labels";
import { Badge, Card, EmptyState, KeyValue, LoadError, PageHeader, SelectField, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { termText, useTenancyQuery } from "./queries";

export function MyTenancy() {
  const { can } = useAuth();
  if (!can("tenancies.view")) return <Forbidden />;
  return <MyTenancyBody />;
}

function MyTenancyBody() {
  const [selected, setSelected] = useState("");
  const list = useQuery({
    queryKey: ["tenancies", { status: "active", mine: true }],
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/tenancies", { params: { query: { status: "active", limit: 25 } } }));
      return [...page.items].sort((a, b) => a.start_date.localeCompare(b.start_date));
    },
  });
  const items = list.data ?? [];
  const tenancyId = selected || items[0]?.id || "";
  const detail = useTenancyQuery(tenancyId, items.length > 0);

  if (list.isPending) return <Spinner />;
  if (list.isError) return <EmptyState title="Couldn't load your tenancy" text={errorText(list.error, "Please try again.")} />;
  if (items.length === 0) {
    return (
      <div className="space-y-4">
        <PageHeader title="My tenancy" />
        <EmptyState title="You don't have an active tenancy" text="When your agency starts your tenancy, its details appear here." />
      </div>
    );
  }
  const t = detail.data;
  return (
    <div className="space-y-4">
      <PageHeader title="My tenancy" subtitle={t ? termText(t, formatDate) : undefined} />
      {items.length > 1 && (
        <SelectField
          label="Tenancy"
          name="tenancy"
          value={tenancyId}
          onChange={setSelected}
          options={items.map((i) => ({ value: i.id, label: i.property_address }))}
        />
      )}
      {detail.isPending ? (
        <Spinner />
      ) : detail.isError ? (
        <LoadError error={detail.error} thing="tenancy" />
      ) : t ? (
        <div className="grid gap-4 md:grid-cols-2">
          <Card title="Tenancy details">
            <KeyValue
              rows={[
                { label: "Start", value: formatDate(t.start_date) },
                { label: "End", value: t.end_date ? formatDate(t.end_date) : "Periodic (no fixed end)" },
                { label: t.rent_frequency === "weekly" ? "Weekly rent" : "Monthly rent", value: formatMoney(t.rent_pence) },
                { label: "Jurisdiction", value: label(JURISDICTION_LABELS, t.jurisdiction) },
                { label: "Notice period", value: `${t.notice_period_days} days` },
              ]}
            />
          </Card>
          <Card title="Agreement documents">
            <div className="flex items-center gap-3">
              <div className="min-w-0 flex-1">
                <p className="text-sm font-semibold text-navy">Residential tenancy agreement</p>
                <p className="text-xs text-body">Your signed agreement will appear here.</p>
              </div>
              <Badge tone="gray">Coming soon</Badge>
            </div>
          </Card>
          <Card title="Property information">
            <KeyValue
              rows={[
                { label: "Address", value: t.property_address },
                { label: "Type", value: label(PROPERTY_TYPE_LABELS, t.property_type) },
              ]}
            />
          </Card>
          <Card title="Landlord details">
            <KeyValue
              rows={[
                { label: "Landlord", value: t.landlord_names.join(", ") || "-" },
                { label: "Contact", value: "Through your agency" },
              ]}
            />
          </Card>
          <Card title="Your agency">
            <KeyValue rows={[{ label: "Agency", value: t.agency_name }]} />
          </Card>
          {t.tenants.length > 1 && (
            <Card title="Tenants">
              <ul className="divide-y divide-surface">
                {t.tenants.map((x) => (
                  <li key={x.id} className="flex items-center gap-2 py-2.5 text-sm font-semibold text-navy">
                    <span className="flex-1">{x.full_name}</span>
                    {x.is_lead && <Badge tone="blue">Lead</Badge>}
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>
      ) : null}
    </div>
  );
}
```

In `frontend/src/pages/properties/PropertyDetail.tsx` add `import { TenanciesCard } from "../tenancies/TenanciesCard";` and append inside the grid, after the last card:
```tsx
        {can("tenancies.view") && <TenanciesCard property={p} />}
```

In `frontend/src/routes.tsx` add
```tsx
import { MyTenancy } from "@/pages/tenancies/MyTenancy";
import { TenancyDetail } from "@/pages/tenancies/TenancyDetail";
import { TenancyNew } from "@/pages/tenancies/TenancyNew";
```
and inside the layout block:
```tsx
        <Route path="/tenancies/new" element={<TenancyNew />} />
        <Route path="/tenancies/:tenancyId" element={<TenancyDetail />} />
        <Route path="/tenancy" element={<MyTenancy />} />
```
In `frontend/src/layout/nav.ts` delete `{ path: "/tenancy", title: "My tenancy" },` from `COMING_SOON_ROUTES`.

- [ ] **Step 6: Run the tests to verify they pass**

Run: `npx vitest run src/pages/tenancies && npm test`
Expected: PASS (the property tests stay green through the default `GET /tenancies` handler).

- [ ] **Step 7: Gate**

Run: `npm run lint && npm run typecheck && npm run build`
Expected: all pass.

- [ ] **Step 8: Check by eye**

Compare `/tenancy` as a tenant with `/Users/satishvanga/Desktop/Dev/screenshots/mobile-tenant-2-my-tenancy.png` at 390x844 (and `web-tenant-02-my-tenancy.png` at 1280x900). As agency: create a draft with an existing and an invited tenant, change the lead, activate (try an overlapping second tenancy to see the 409 message), change the notice period, end it. Keyboard only, including the radio buttons (arrow keys move the lead choice).

- [ ] **Step 9: Commit**

```bash
git add frontend/openapi.json frontend/src/api/schema.d.ts frontend/src/pages/tenancies frontend/src/pages/properties/PropertyDetail.tsx frontend/src/routes.tsx frontend/src/layout/nav.ts frontend/src/test/handlers.ts frontend/src/test/fixtures.ts
git commit -m "feat(frontend): tenancy drafts, activation and ending, and the tenant's My tenancy page

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---
### Task F7: Apply page, My applications, login return-to, no-access link

**Depends on:** F1, B5, B10

**Files:**
- Create: `frontend/src/pages/apply/ApplyPage.tsx`, `frontend/src/pages/apply/ListingSummary.tsx`, `frontend/src/pages/apply/ApplyForm.tsx`, `frontend/src/pages/apply/apply.test.tsx`, `frontend/src/pages/apply/validate.test.ts`, `frontend/src/pages/MyApplications.tsx`, `frontend/src/pages/my-applications.test.tsx`, `frontend/src/auth/loginRedirect.test.ts`
- Modify: `frontend/src/auth/loginRedirect.ts`, `frontend/src/pages/AccessChanged.tsx`, `frontend/src/routes.tsx`, `frontend/src/layout/nav.ts` (remove `/my-applications` from `COMING_SOON_ROUTES`), `frontend/src/test/handlers.ts`, `frontend/src/test/fixtures.ts`, `frontend/src/api/schema.d.ts` and `frontend/openapi.json` (regenerated)

**Interfaces:**
- Consumes: F1 helpers. Backend (B5): `GET /api/v1/auth/login?return_to=/apply/{slug}` (only `^/apply/[A-Za-z0-9]{12}$` honoured), `/auth/me` returning `memberships: []` and `active_membership_id: null` for a user-only session, `POST /api/v1/auth/switch-membership` accepting a user-only session. Backend (B9, B10): `GET /api/v1/public/listings/{slug}` -> `PublicListingOut` (404 unless published); `POST /api/v1/apply/{slug}` (`ApplyIn`) -> 201; `GET /api/v1/applications` -> `Page[ApplicationListItem]` (own, for applicants); `POST /api/v1/applications/{application_id}/withdraw`.
- Produces:
  - `src/auth/loginRedirect.ts`: `loginUrl(returnTo?: string): string`; `loginRedirect.go(returnTo?: string): void` (a `returnTo` that is not `/apply/<12 letters or digits>` is dropped).
  - Route `/apply/:slug` (`ApplyPage`) matched before any sign-in branching, so it works signed out, signed in without memberships, and signed in with memberships; it stays mounted while `/me` changes.
  - Route `/my-applications` (`MyApplications`).
  - `validateApplication(v: ApplyValues, ctx: { today: string; myEmail: string }): FieldErrors` exported from `ApplyForm.tsx`.
  - `AccessChanged` shows a "My applications" button when the user has an `applicant` membership.
  - Default MSW handler `GET */api/v1/applications` -> empty page.
  - Fixtures `PUBLIC_LISTING`, `MY_APPLICATIONS`.

- [ ] **Step 1: Regenerate the API types**

Run: `cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json && cd ../frontend && npm run gen:api && grep -c "PublicListingOut\|PublicAgency\|PublicPhoto\|ApplyIn\|LeadApplicantIn\|JointApplicantIn\|OccupierIn" src/api/schema.d.ts`
Expected: at least 7. Confirm `"/api/v1/public/listings/{slug}"` and `"/api/v1/apply/{slug}"` exist.

- [ ] **Step 2: Add fixtures and the default handler**

Append to `frontend/src/test/fixtures.ts`:
```ts
// ---- Apply (F7) ----
export const PUBLIC_LISTING: Schemas["PublicListingOut"] = {
  slug: "k3J9xQ2mP0aZ",
  agency: { name: "Prime Property Management", slug: "prime-property-management" },
  headline: "Bright two-bed flat near the river",
  description: "A bright flat with a balcony and river views.\nFive minutes from the station.",
  area_label: "Canary Wharf",
  postcode_district: "E14",
  property_type: "flat",
  bedrooms: 2,
  bathrooms: 1,
  furnishing: "furnished",
  rent_pence: 145000,
  rent_frequency: "monthly",
  available_from: "2027-01-15",
  accepting_applications: true,
  photos: [
    {
      large_url: "https://cdn.test/media/k3J9xQ2mP0aZ/ph-1/large.webp",
      thumb_url: "https://cdn.test/media/k3J9xQ2mP0aZ/ph-1/thumb.webp",
      width: 1600,
      height: 1067,
    },
  ],
};

// An applicant's own applications (F5 has its own staff-side APPLICATION_LIST; F7 does not depend on F5).
export const MY_APPLICATIONS: Schemas["ApplicationListItem"][] = [
  {
    id: "a-amelia",
    listing_id: "l-alder",
    property_id: "p-alder",
    property_address: "Canary Wharf",
    headline: "Bright two-bed flat near the river",
    lead_name: "Emma Carter",
    status: "submitted",
    created_at: "2026-11-27T10:00:00Z",
  },
  {
    id: "a-old",
    listing_id: "l-battersea",
    property_id: "p-battersea",
    property_address: "Battersea",
    headline: "Garden flat",
    lead_name: "Emma Carter",
    status: "rejected",
    created_at: "2026-10-02T10:00:00Z",
  },
];
```

In `frontend/src/test/handlers.ts` add to the `handlers` array:
```ts
  http.get("*/api/v1/applications", () => HttpResponse.json({ items: [], next_cursor: null })),
```

- [ ] **Step 3: Write the failing tests**

`frontend/src/auth/loginRedirect.test.ts`:
```ts
import { LOGIN_URL, loginUrl } from "./loginRedirect";

test("only apply paths are passed as return_to", () => {
  expect(loginUrl()).toBe(LOGIN_URL);
  expect(loginUrl("/apply/k3J9xQ2mP0aZ")).toBe("/api/v1/auth/login?return_to=%2Fapply%2Fk3J9xQ2mP0aZ");
  for (const bad of ["https://evil.test/apply/k3J9xQ2mP0aZ", "//evil.test/apply/k3J9xQ2mP0aZ", "/apply/short", "/apply/k3J9xQ2mP0aZ/x", "/home", "/apply/k3J9xQ2mP0a!"]) {
    expect(loginUrl(bad)).toBe(LOGIN_URL);
  }
});
```

`frontend/src/pages/apply/validate.test.ts`:
```ts
import { validateApplication, type ApplyValues } from "./ApplyForm";

const base: ApplyValues = {
  moveIn: "2027-02-01",
  children: "0",
  hasPets: false,
  petsDetail: "",
  message: "",
  lead: { fullName: "Amelia Grant", employment: "employed", income: "42,000" },
  joint: [],
  occupiers: [],
};
const ctx = { today: "2026-12-12", myEmail: "amelia@example.test" };

test("a complete application has no errors", () => {
  expect(validateApplication(base, ctx)).toEqual({});
});

test("move-in date, children, pets and income rules", () => {
  expect(validateApplication({ ...base, moveIn: "" }, ctx)).toEqual({ move_in_date: "Choose your move-in date" });
  expect(validateApplication({ ...base, moveIn: "2026-12-11" }, ctx)).toEqual({ move_in_date: "The move-in date can't be in the past" });
  expect(validateApplication({ ...base, moveIn: "2026-12-12" }, ctx)).toEqual({});
  expect(validateApplication({ ...base, children: "21" }, ctx)).toEqual({ children_count: "Enter a number from 0 to 20" });
  expect(validateApplication({ ...base, hasPets: true }, ctx)).toEqual({ pets_detail: "Tell us what pets you have" });
  expect(validateApplication({ ...base, lead: { ...base.lead, fullName: " ", income: "lots" } }, ctx)).toEqual({
    "lead.full_name": "Enter your full name",
    "lead.annual_income_pence": "Enter an amount in pounds, like 32000",
  });
});

test("joint applicants and occupiers", () => {
  const v: ApplyValues = {
    ...base,
    joint: [
      { key: "j1", fullName: "Noah Bennett", email: "AMELIA@example.test", employment: "employed", income: "" },
      { key: "j2", fullName: "", email: "noah@example", employment: "student", income: "" },
    ],
    occupiers: [
      { key: "o1", fullName: "Ben Grant", email: "" },
      { key: "o2", fullName: "Kim Lee", email: "not-an-email" },
    ],
  };
  expect(validateApplication(v, ctx)).toEqual({
    "joint_applicants.0.email": "Use a different email from your own",
    "joint_applicants.1.full_name": "Enter their full name",
    "joint_applicants.1.email": "Enter a valid email address, like name@example.com",
    "occupiers.1.email": "Enter a valid email address, or leave it blank",
  });
});

test("people may not share an email and at most 10 people apply", () => {
  const twin = { key: "a", fullName: "A", email: "same@example.test", employment: "employed", income: "" };
  expect(validateApplication({ ...base, joint: [twin, { ...twin, key: "b" }] }, ctx)).toEqual({
    "joint_applicants.1.email": "Each person needs their own email address",
  });
  const many = Array.from({ length: 10 }, (_, i) => ({ key: `o${i}`, fullName: `Adult ${i}`, email: "" }));
  expect(validateApplication({ ...base, occupiers: many }, ctx)).toEqual({ people: "An application can include at most 10 people, including you" });
});
```

`frontend/src/pages/apply/apply.test.tsx`:
```tsx
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { loginRedirect } from "@/auth/loginRedirect";
import { AppRoutes } from "@/routes";
import { meFixture, MY_APPLICATIONS, PUBLIC_LISTING } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const ROUTE = "/apply/k3J9xQ2mP0aZ";
const APPLICANT_MEMBERSHIP = { id: "m-app", agency_id: "00000000-0000-0000-0000-00000000aa01", agency_name: "Prime Property Management", role: "applicant" };

afterEach(() => vi.restoreAllMocks());

function listing(overrides: Partial<typeof PUBLIC_LISTING> = {}) {
  server.use(http.get("*/api/v1/public/listings/k3J9xQ2mP0aZ", () => HttpResponse.json({ ...PUBLIC_LISTING, ...overrides })));
}

test("signed-out visitors see the listing summary and can sign in to apply", async () => {
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => {});
  listing();
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  expect(await screen.findByRole("heading", { level: 1, name: "Bright two-bed flat near the river" })).toBeInTheDocument();
  expect(screen.getByText("Canary Wharf, E14")).toBeInTheDocument();
  expect(screen.getByText("£1,450 / month")).toBeInTheDocument();
  expect(screen.getByText("15 Jan 2027")).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Photo 1 of 1" })).toHaveAttribute("src", PUBLIC_LISTING.photos[0].large_url);
  expect(screen.queryByRole("button", { name: "Log in" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Sign in to apply" }));
  expect(go).toHaveBeenCalledWith(ROUTE);
});

test("unpublished or unknown listings are not available", async () => {
  server.use(
    http.get("*/api/v1/public/listings/k3J9xQ2mP0aZ", () => HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 })),
  );
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  expect(await screen.findByText("This listing isn't available")).toBeInTheDocument();
});

test("a malformed link is rejected without calling the API", async () => {
  renderWithProviders(<AppRoutes />, { route: "/apply/not-a-slug" });
  expect(await screen.findByText("This listing isn't available")).toBeInTheDocument();
});

test("listings that are not accepting applications say so", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant"))));
  listing({ accepting_applications: false });
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  expect(await screen.findByText("This property isn't accepting applications at the moment.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Send application" })).toBeNull();
});

test("a new user applies, then opens My applications", async () => {
  let phase: "new" | "applied" | "switched" = "new";
  let body: unknown = null;
  let switchedTo: unknown = null;
  server.use(
    http.get("*/api/v1/auth/me", () =>
      HttpResponse.json(
        phase === "new"
          ? meFixture("applicant", { memberships: [], active_membership_id: null, permissions: [] })
          : phase === "applied"
            ? meFixture("applicant", { memberships: [APPLICANT_MEMBERSHIP], active_membership_id: null, permissions: [] })
            : meFixture("applicant", { memberships: [APPLICANT_MEMBERSHIP], active_membership_id: "m-app" }),
      ),
    ),
    http.post("*/api/v1/apply/k3J9xQ2mP0aZ", async ({ request }) => {
      body = await request.json();
      phase = "applied";
      return HttpResponse.json({ id: "a-new" }, { status: 201 });
    }),
    http.post("*/api/v1/auth/switch-membership", async ({ request }) => {
      switchedTo = await request.json();
      phase = "switched";
      return new HttpResponse(null, { status: 204 });
    }),
    http.get("*/api/v1/applications", () => HttpResponse.json({ items: [MY_APPLICATIONS[0]], next_cursor: null })),
  );
  listing();
  renderWithProviders(<AppRoutes />, { route: ROUTE });

  const name = await screen.findByLabelText("Your full name");
  expect(name).toHaveValue("Emma Carter");
  fireEvent.change(screen.getByLabelText("Move-in date"), { target: { value: "2020-01-01" } });
  await userEvent.click(screen.getByLabelText("I have pets"));
  await userEvent.click(screen.getByRole("button", { name: "Add a joint applicant" }));
  const joint = screen.getByRole("group", { name: "Joint applicant 1" });
  await userEvent.type(within(joint).getByLabelText("Full name"), "Noah Bennett");
  await userEvent.type(within(joint).getByLabelText("Email"), "emma.carter@example.test");
  await userEvent.click(screen.getByRole("button", { name: "Send application" }));
  expect(screen.getByLabelText("Move-in date")).toHaveFocus();
  expect(screen.getByLabelText("Move-in date")).toHaveAccessibleDescription("The move-in date can't be in the past");
  expect(screen.getByLabelText("About your pets")).toHaveAccessibleDescription("0 of 500 characters Tell us what pets you have");
  expect(within(joint).getByLabelText("Email")).toHaveAccessibleDescription("Use a different email from your own");

  fireEvent.change(screen.getByLabelText("Move-in date"), { target: { value: "2099-02-01" } });
  await userEvent.clear(screen.getByLabelText("Number of children"));
  await userEvent.type(screen.getByLabelText("Number of children"), "1");
  await userEvent.type(screen.getByLabelText("About your pets"), "One cat");
  await userEvent.type(screen.getByLabelText("Your annual income (£, optional)"), "42,000");
  await userEvent.clear(within(joint).getByLabelText("Email"));
  await userEvent.type(within(joint).getByLabelText("Email"), "noah@example.test");
  await userEvent.selectOptions(within(joint).getByLabelText("Employment status"), "self_employed");
  await userEvent.click(screen.getByRole("button", { name: "Add another adult who will live here" }));
  await userEvent.type(within(screen.getByRole("group", { name: "Other adult 1" })).getByLabelText("Full name"), "Ben Grant");
  await userEvent.click(screen.getByRole("button", { name: "Send application" }));

  const done = await screen.findByRole("heading", { name: "Application sent" });
  expect(done).toHaveFocus();
  expect(body).toEqual({
    move_in_date: "2099-02-01",
    children_count: 1,
    has_pets: true,
    pets_detail: "One cat",
    message: null,
    lead: { full_name: "Emma Carter", employment_status: "employed", annual_income_pence: 4200000 },
    joint_applicants: [{ full_name: "Noah Bennett", email: "noah@example.test", employment_status: "self_employed", annual_income_pence: null }],
    occupiers: [{ full_name: "Ben Grant", email: null }],
  });

  await userEvent.click(screen.getByRole("button", { name: "View my applications" }));
  expect(await screen.findByRole("heading", { level: 1, name: "My applications" })).toBeInTheDocument();
  expect(switchedTo).toEqual({ membership_id: "m-app" });
  expect(await screen.findByText("Submitted")).toBeInTheDocument();
});

test("duplicate or rate-limited applications show the server's message", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant", { memberships: [], active_membership_id: null, permissions: [] }))),
    http.post("*/api/v1/apply/k3J9xQ2mP0aZ", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "you already have an open application for this listing" }, { status: 409 }),
    ),
  );
  listing();
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  fireEvent.change(await screen.findByLabelText("Move-in date"), { target: { value: "2099-02-01" } });
  await userEvent.click(screen.getByRole("button", { name: "Send application" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("you already have an open application for this listing");
});

test("the add buttons stop at 10 people", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant", { memberships: [], active_membership_id: null, permissions: [] }))));
  listing();
  renderWithProviders(<AppRoutes />, { route: ROUTE });
  const addAdult = await screen.findByRole("button", { name: "Add another adult who will live here" });
  for (let i = 0; i < 9; i += 1) await userEvent.click(addAdult);
  expect(addAdult).toBeDisabled();
  expect(screen.getByRole("button", { name: "Add a joint applicant" })).toBeDisabled();
  expect(screen.getByText("10 of 10 people, including you.")).toBeInTheDocument();
});
```

`frontend/src/pages/my-applications.test.tsx`:
```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, MY_APPLICATIONS } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const MINE = [{ ...MY_APPLICATIONS[0], status: "under_review" as const }, MY_APPLICATIONS[1]];

test("applicants see plain statuses and can withdraw an open application", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant"))),
    http.get("*/api/v1/applications", () => HttpResponse.json({ items: MINE, next_cursor: null })),
  );
  let withdrawn = "";
  server.use(
    http.post("*/api/v1/applications/:id/withdraw", ({ params }) => {
      withdrawn = String(params.id);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/my-applications" });
  expect(await screen.findByRole("heading", { level: 1, name: "My applications" })).toBeInTheDocument();
  const open = await screen.findByRole("listitem", { name: "Bright two-bed flat near the river" });
  expect(within(open).getByText("Canary Wharf · applied 27 Nov 2026")).toBeInTheDocument();
  expect(within(open).getByText("Under review")).toBeInTheDocument();
  const old = screen.getByRole("listitem", { name: "Garden flat" });
  expect(within(old).getByText("Unsuccessful")).toBeInTheDocument();
  expect(within(old).queryByRole("button", { name: /Withdraw/ })).toBeNull();

  await userEvent.click(within(open).getByRole("button", { name: "Withdraw application for Bright two-bed flat near the river" }));
  const dialog = screen.getByRole("dialog", { name: "Withdraw this application?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Withdraw" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Application withdrawn");
  expect(withdrawn).toBe("a-amelia");
});

test("no applications yet", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant"))));
  renderWithProviders(<AppRoutes />, { route: "/my-applications" });
  expect(await screen.findByText("You haven't applied for any properties yet")).toBeInTheDocument();
});

test("the no-access screen offers My applications to applicants", async () => {
  let active: string | null = null;
  server.use(
    http.get("*/api/v1/auth/me", () =>
      HttpResponse.json(
        meFixture("applicant", {
          memberships: [{ id: "m-app", agency_id: "a1", agency_name: "Prime Property Management", role: "applicant" }],
          active_membership_id: active,
          permissions: active ? ["applications.apply", "applications.view", "profile.view"] : [],
        }),
      ),
    ),
    http.post("*/api/v1/auth/switch-membership", () => {
      active = "m-app";
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  await userEvent.click(await screen.findByRole("button", { name: "My applications" }));
  expect(await screen.findByRole("heading", { level: 1, name: "My applications" })).toBeInTheDocument();
});

test("a signed-in user with no memberships is told how to continue", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("applicant", { memberships: [], active_membership_id: null, permissions: [] }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByText("No access to any agency")).toBeInTheDocument();
  expect(screen.getByText(/open that link again to continue/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "My applications" })).toBeNull();
});
```

- [ ] **Step 4: Run the tests to verify they fail**

Run: `npx vitest run src/pages/apply src/pages/my-applications.test.tsx src/auth/loginRedirect.test.ts`
Expected: FAIL - `loginUrl` is not exported; `Cannot find module './ApplyForm'`; `/apply/...` renders the welcome screen (signed out) or the access-changed screen; `/my-applications` renders "Coming soon"; no "My applications" button on the access-changed screen.

- [ ] **Step 5: Implement**

`frontend/src/auth/loginRedirect.ts` (replace):
```ts
export const LOGIN_URL = "/api/v1/auth/login";
const RETURN_TO = /^\/apply\/[A-Za-z0-9]{12}$/;

export function loginUrl(returnTo?: string): string {
  return returnTo && RETURN_TO.test(returnTo) ? `${LOGIN_URL}?return_to=${encodeURIComponent(returnTo)}` : LOGIN_URL;
}

export const loginRedirect = {
  go(returnTo?: string): void {
    window.location.assign(loginUrl(returnTo));
  },
};
```

`frontend/src/pages/apply/ListingSummary.tsx`:
```tsx
import { useState } from "react";
import type { components } from "@/api/schema";
import { formatDate, formatRent } from "@/lib/format";
import { FURNISHING_LABELS, PROPERTY_TYPE_LABELS, label } from "@/lib/labels";
import { Card } from "@/ui";

type PublicListingOut = components["schemas"]["PublicListingOut"];

export function ListingSummary({ listing }: { listing: PublicListingOut }) {
  const [current, setCurrent] = useState(0);
  const photos = listing.photos;
  const main = photos[current];
  const facts = [
    { label: "Rent", value: formatRent(listing.rent_pence, listing.rent_frequency) },
    { label: "Available from", value: formatDate(listing.available_from) },
    { label: "Bedrooms", value: String(listing.bedrooms) },
    { label: "Bathrooms", value: String(listing.bathrooms) },
    { label: "Type", value: label(PROPERTY_TYPE_LABELS, listing.property_type) },
    { label: "Furnishing", value: label(FURNISHING_LABELS, listing.furnishing) },
  ];
  return (
    <article className="space-y-4">
      {main && (
        <figure>
          <img
            src={main.large_url}
            alt={`Photo ${current + 1} of ${photos.length}`}
            width={main.width}
            height={main.height}
            className="aspect-[3/2] w-full rounded-card object-cover"
          />
          {photos.length > 1 && (
            <ul className="mt-2 flex gap-2 overflow-x-auto" aria-label="More photos">
              {photos.map((p, i) => (
                <li key={p.thumb_url}>
                  <button
                    type="button"
                    aria-label={`Show photo ${i + 1}`}
                    aria-current={i === current ? "true" : undefined}
                    onClick={() => setCurrent(i)}
                    className={`block h-16 w-24 overflow-hidden rounded-lg border-2 ${i === current ? "border-primary" : "border-transparent"}`}
                  >
                    <img src={p.thumb_url} alt="" className="h-full w-full object-cover" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </figure>
      )}
      <div>
        <h1 className="text-2xl font-bold text-navy">{listing.headline}</h1>
        <p className="text-sm text-body">{`${listing.area_label}, ${listing.postcode_district}`}</p>
      </div>
      <Card>
        <dl className="grid grid-cols-2 gap-3 md:grid-cols-3">
          {facts.map((f) => (
            <div key={f.label}>
              <dt className="text-xs text-body">{f.label}</dt>
              <dd className="text-sm font-semibold text-navy">{f.value}</dd>
            </div>
          ))}
        </dl>
      </Card>
      <p className="whitespace-pre-line text-sm text-navy">{listing.description}</p>
      <p className="text-xs text-body">Listed by {listing.agency.name}</p>
    </article>
  );
}
```

`frontend/src/pages/apply/ApplyForm.tsx`:
```tsx
import { useMutation } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { poundsToPence, todayIso } from "@/lib/format";
import { EMPLOYMENT_STATUS_LABELS, toOptions } from "@/lib/labels";
import { isEmail } from "@/lib/validation";
import { Button, Card, CheckboxField, DateField, FormError, SelectField, TextArea, TextField, useFocusFirstError } from "@/ui";

type ApplyIn = components["schemas"]["ApplyIn"];
type Employment = ApplyIn["lead"]["employment_status"];

export type Joint = { key: string; fullName: string; email: string; employment: string; income: string };
export type Occupier = { key: string; fullName: string; email: string };
export type ApplyValues = {
  moveIn: string;
  children: string;
  hasPets: boolean;
  petsDetail: string;
  message: string;
  lead: { fullName: string; employment: string; income: string };
  joint: Joint[];
  occupiers: Occupier[];
};

export const MAX_PEOPLE = 10;
const EMPLOYMENT_OPTIONS = toOptions(EMPLOYMENT_STATUS_LABELS);
const CHILDREN = /^\d{1,2}$/;
let keyCounter = 0;
const nextKey = () => `p${(keyCounter += 1)}`;

function incomeError(value: string): string | null {
  if (!value.trim()) return null;
  const pence = poundsToPence(value);
  return pence === null ? "Enter an amount in pounds, like 32000" : null;
}

export function validateApplication(v: ApplyValues, ctx: { today: string; myEmail: string }): FieldErrors {
  const errors: FieldErrors = {};
  if (!v.moveIn) errors.move_in_date = "Choose your move-in date";
  else if (v.moveIn < ctx.today) errors.move_in_date = "The move-in date can't be in the past";
  if (!CHILDREN.test(v.children) || Number(v.children) > 20) errors.children_count = "Enter a number from 0 to 20";
  if (v.hasPets && !v.petsDetail.trim()) errors.pets_detail = "Tell us what pets you have";
  if (!v.lead.fullName.trim()) errors["lead.full_name"] = "Enter your full name";
  const leadIncome = incomeError(v.lead.income);
  if (leadIncome) errors["lead.annual_income_pence"] = leadIncome;

  const seen = new Set<string>([ctx.myEmail.trim().toLowerCase()]);
  const checkEmail = (email: string, key: string) => {
    const normal = email.trim().toLowerCase();
    if (normal === ctx.myEmail.trim().toLowerCase()) errors[key] = "Use a different email from your own";
    else if (seen.has(normal)) errors[key] = "Each person needs their own email address";
    seen.add(normal);
  };
  v.joint.forEach((j, i) => {
    if (!j.fullName.trim()) errors[`joint_applicants.${i}.full_name`] = "Enter their full name";
    if (!isEmail(j.email)) errors[`joint_applicants.${i}.email`] = "Enter a valid email address, like name@example.com";
    else checkEmail(j.email, `joint_applicants.${i}.email`);
    const income = incomeError(j.income);
    if (income) errors[`joint_applicants.${i}.annual_income_pence`] = income;
  });
  v.occupiers.forEach((o, i) => {
    if (!o.fullName.trim()) errors[`occupiers.${i}.full_name`] = "Enter their full name";
    if (o.email.trim()) {
      if (!isEmail(o.email)) errors[`occupiers.${i}.email`] = "Enter a valid email address, or leave it blank";
      else checkEmail(o.email, `occupiers.${i}.email`);
    }
  });
  if (1 + v.joint.length + v.occupiers.length > MAX_PEOPLE) errors.people = `An application can include at most ${MAX_PEOPLE} people, including you`;
  return errors;
}

function toBody(v: ApplyValues): ApplyIn {
  const income = (value: string) => (value.trim() ? poundsToPence(value) : null);
  return {
    move_in_date: v.moveIn,
    children_count: Number(v.children),
    has_pets: v.hasPets,
    pets_detail: v.hasPets ? v.petsDetail.trim() : null,
    message: v.message.trim() || null,
    lead: { full_name: v.lead.fullName.trim(), employment_status: v.lead.employment as Employment, annual_income_pence: income(v.lead.income) },
    joint_applicants: v.joint.map((j) => ({
      full_name: j.fullName.trim(),
      email: j.email.trim(),
      employment_status: j.employment as Employment,
      annual_income_pence: income(j.income),
    })),
    occupiers: v.occupiers.map((o) => ({ full_name: o.fullName.trim(), email: o.email.trim() || null })),
  };
}

export function ApplyForm({ slug, onSubmitted }: { slug: string; onSubmitted: () => Promise<void> | void }) {
  const { me } = useAuth();
  const formRef = useRef<HTMLFormElement>(null);
  const [values, setValues] = useState<ApplyValues>(() => ({
    moveIn: "",
    children: "0",
    hasPets: false,
    petsDetail: "",
    message: "",
    lead: { fullName: me?.user.full_name ?? "", employment: "employed", income: "" },
    joint: [],
    occupiers: [],
  }));
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);

  const submit = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/apply/{slug}", { params: { path: { slug } }, body: toBody(values) })),
    onSuccess: () => onSubmitted(),
    onError: () => setAttempt((a) => a + 1),
  });
  const errors: FieldErrors = { ...fieldErrors(submit.error), ...clientErrors };
  const people = 1 + values.joint.length + values.occupiers.length;
  const full = people >= MAX_PEOPLE;

  const patch = (change: Partial<ApplyValues>) => setValues((prev) => ({ ...prev, ...change }));
  const patchLead = (change: Partial<ApplyValues["lead"]>) => setValues((prev) => ({ ...prev, lead: { ...prev.lead, ...change } }));
  const patchJoint = (i: number, change: Partial<Joint>) =>
    setValues((prev) => ({ ...prev, joint: prev.joint.map((j, k) => (k === i ? { ...j, ...change } : j)) }));
  const patchOccupier = (i: number, change: Partial<Occupier>) =>
    setValues((prev) => ({ ...prev, occupiers: prev.occupiers.map((o, k) => (k === i ? { ...o, ...change } : o)) }));

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateApplication(values, { today: todayIso(), myEmail: me?.user.email ?? "" });
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    submit.mutate();
  };

  return (
    <form ref={formRef} noValidate onSubmit={onSubmit} className="space-y-4">
      <Card title="Your application">
        <div className="grid gap-3 md:grid-cols-2">
          <DateField label="Move-in date" name="move_in_date" value={values.moveIn} onChange={(moveIn) => patch({ moveIn })} min={todayIso()} error={errors.move_in_date} required />
          <TextField
            label="Number of children"
            name="children_count"
            value={values.children}
            onChange={(children) => patch({ children })}
            error={errors.children_count}
            hint="We only ask how many. Please don't include any details about them."
            inputMode="numeric"
            maxLength={2}
          />
          <div className="md:col-span-2">
            <CheckboxField label="I have pets" name="has_pets" checked={values.hasPets} onChange={(hasPets) => patch({ hasPets })} />
            {values.hasPets && (
              <TextArea label="About your pets" name="pets_detail" value={values.petsDetail} onChange={(petsDetail) => patch({ petsDetail })} maxLength={500} rows={2} error={errors.pets_detail} required />
            )}
          </div>
          <div className="md:col-span-2">
            <TextArea label="Message to the agency (optional)" name="message" value={values.message} onChange={(message) => patch({ message })} maxLength={2000} rows={4} error={errors.message} />
          </div>
        </div>
      </Card>

      <Card title="About you">
        <div className="grid gap-3 md:grid-cols-2">
          <TextField label="Your full name" name="lead.full_name" value={values.lead.fullName} onChange={(fullName) => patchLead({ fullName })} error={errors["lead.full_name"]} maxLength={200} autoComplete="name" required />
          <SelectField label="Your employment status" name="lead.employment_status" value={values.lead.employment} onChange={(employment) => patchLead({ employment })} options={EMPLOYMENT_OPTIONS} error={errors["lead.employment_status"]} />
          <TextField label="Your annual income (£, optional)" name="lead.annual_income_pence" value={values.lead.income} onChange={(income) => patchLead({ income })} error={errors["lead.annual_income_pence"]} inputMode="decimal" maxLength={13} />
        </div>
        <p className="mt-2 text-xs text-body">We use your account email, {me?.user.email}, to contact you.</p>
      </Card>

      <Card title="Other people">
        <p className="text-sm text-body">
          Add everyone aged 18 or over who will live in the property. Joint applicants sign the tenancy with you; other adults live there but don't sign. Every adult needs a Right to Rent check.
        </p>
        <p className="mt-1 text-xs text-body">{people} of {MAX_PEOPLE} people, including you.</p>
        {errors.people && <p role="alert" className="mt-1 text-xs font-semibold text-red-700">{errors.people}</p>}
        <div className="mt-3 space-y-3">
          {values.joint.map((j, i) => (
            <fieldset key={j.key} className="space-y-3 rounded-xl border border-line p-3">
              <legend className="px-1 text-sm font-semibold text-navy">Joint applicant {i + 1}</legend>
              <div className="grid gap-3 md:grid-cols-2">
                <TextField label="Full name" name={`joint_applicants.${i}.full_name`} value={j.fullName} onChange={(fullName) => patchJoint(i, { fullName })} error={errors[`joint_applicants.${i}.full_name`]} maxLength={200} autoComplete="off" required />
                <TextField label="Email" name={`joint_applicants.${i}.email`} type="email" inputMode="email" value={j.email} onChange={(email) => patchJoint(i, { email })} error={errors[`joint_applicants.${i}.email`]} autoComplete="off" required />
                <SelectField label="Employment status" name={`joint_applicants.${i}.employment_status`} value={j.employment} onChange={(employment) => patchJoint(i, { employment })} options={EMPLOYMENT_OPTIONS} error={errors[`joint_applicants.${i}.employment_status`]} />
                <TextField label="Annual income (£, optional)" name={`joint_applicants.${i}.annual_income_pence`} value={j.income} onChange={(income) => patchJoint(i, { income })} error={errors[`joint_applicants.${i}.annual_income_pence`]} inputMode="decimal" maxLength={13} />
              </div>
              <Button type="button" variant="ghost" aria-label={`Remove joint applicant ${i + 1}`} onClick={() => patch({ joint: values.joint.filter((_, k) => k !== i) })}>Remove</Button>
            </fieldset>
          ))}
          {values.occupiers.map((o, i) => (
            <fieldset key={o.key} className="space-y-3 rounded-xl border border-line p-3">
              <legend className="px-1 text-sm font-semibold text-navy">Other adult {i + 1}</legend>
              <div className="grid gap-3 md:grid-cols-2">
                <TextField label="Full name" name={`occupiers.${i}.full_name`} value={o.fullName} onChange={(fullName) => patchOccupier(i, { fullName })} error={errors[`occupiers.${i}.full_name`]} maxLength={200} autoComplete="off" required />
                <TextField label="Email (optional)" name={`occupiers.${i}.email`} type="email" inputMode="email" value={o.email} onChange={(email) => patchOccupier(i, { email })} error={errors[`occupiers.${i}.email`]} autoComplete="off" />
              </div>
              <Button type="button" variant="ghost" aria-label={`Remove other adult ${i + 1}`} onClick={() => patch({ occupiers: values.occupiers.filter((_, k) => k !== i) })}>Remove</Button>
            </fieldset>
          ))}
        </div>
        <div className="mt-3 flex flex-col gap-2 md:flex-row">
          <Button type="button" variant="secondary" disabled={full} onClick={() => patch({ joint: [...values.joint, { key: nextKey(), fullName: "", email: "", employment: "employed", income: "" }] })}>
            Add a joint applicant
          </Button>
          <Button type="button" variant="secondary" disabled={full} onClick={() => patch({ occupiers: [...values.occupiers, { key: nextKey(), fullName: "", email: "" }] })}>
            Add another adult who will live here
          </Button>
        </div>
      </Card>

      <FormError error={submit.error} fallback="Could not send your application. Please try again." />
      <Button type="submit" className="w-full md:w-auto" loading={submit.isPending}>Send application</Button>
    </form>
  );
}
```

`frontend/src/pages/apply/ApplyPage.tsx`:
```tsx
import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, isNotFound, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { loginRedirect } from "@/auth/loginRedirect";
import { Icon } from "@/layout/Icon";
import { Button, Card, EmptyState, Spinner, useToast } from "@/ui";
import { ApplyForm } from "./ApplyForm";
import { ListingSummary } from "./ListingSummary";

type PublicListingOut = components["schemas"]["PublicListingOut"];
const SLUG = /^[A-Za-z0-9]{12}$/;

export function ApplyPage() {
  const { slug = "" } = useParams();
  const valid = SLUG.test(slug);
  const listing = useQuery({
    queryKey: ["public-listing", slug],
    enabled: valid,
    retry: false,
    queryFn: async () => unwrap(await api.GET("/api/v1/public/listings/{slug}", { params: { path: { slug } } })),
  });
  return (
    <div className="min-h-screen bg-surface/40">
      <header className="bg-navy px-5 py-4 text-white">
        <div className="mx-auto flex max-w-3xl items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary" aria-hidden>
            <Icon name="home" />
          </span>
          <p className="truncate text-sm font-semibold">{listing.data?.agency.name ?? "Apply for a property"}</p>
        </div>
      </header>
      <main className="mx-auto max-w-3xl space-y-4 px-5 py-6 pb-16">
        {!valid || (listing.isError && isNotFound(listing.error)) ? (
          <EmptyState title="This listing isn't available" text="It may have been let or withdrawn. Ask the agency for an up-to-date link." />
        ) : listing.isError ? (
          <EmptyState title="Couldn't load this listing" text={errorText(listing.error, "Please try again.")} />
        ) : listing.isPending ? (
          <Spinner />
        ) : (
          <ApplyContent listing={listing.data} slug={slug} />
        )}
      </main>
    </div>
  );
}

function ApplyContent({ listing, slug }: { listing: PublicListingOut; slug: string }) {
  const { me, refresh } = useAuth();
  const [submitted, setSubmitted] = useState(false);
  return (
    <>
      <ListingSummary listing={listing} />
      {submitted ? (
        <Submitted listing={listing} />
      ) : !listing.accepting_applications ? (
        <Card>
          <p className="text-sm font-semibold text-navy">This property isn't accepting applications at the moment.</p>
        </Card>
      ) : !me ? (
        <Card title="Apply for this property">
          <p className="text-sm text-body">Sign in or create an account to apply. You'll come straight back here afterwards.</p>
          <Button className="mt-3 w-full md:w-auto" onClick={() => loginRedirect.go(`/apply/${slug}`)}>Sign in to apply</Button>
        </Card>
      ) : (
        <ApplyForm
          slug={slug}
          onSubmitted={async () => {
            await refresh();
            setSubmitted(true);
          }}
        />
      )}
    </>
  );
}

function Submitted({ listing }: { listing: PublicListingOut }) {
  const { me, refresh } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  const open = useMutation({
    mutationFn: async () => {
      const memberships = me?.memberships ?? [];
      const target =
        memberships.find((m) => m.role === "applicant" && m.agency_name === listing.agency.name) ??
        memberships.find((m) => m.role === "applicant");
      if (target && me?.active_membership_id !== target.id) {
        unwrap(await api.POST("/api/v1/auth/switch-membership", { body: { membership_id: target.id } }));
        await refresh();
      }
    },
    onSuccess: () => navigate("/my-applications"),
    onError: (e) => toast.show(errorText(e, "Could not open your applications"), "error"),
  });
  return (
    <Card>
      <h2 ref={heading} tabIndex={-1} className="text-lg font-bold text-navy outline-none">Application sent</h2>
      <p className="mt-1 text-sm text-body">{listing.agency.name} will review your application. You can follow its progress in My applications.</p>
      <Button className="mt-3 w-full md:w-auto" loading={open.isPending} onClick={() => open.mutate()}>View my applications</Button>
    </Card>
  );
}
```

`frontend/src/pages/MyApplications.tsx`:
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, Dialog, EmptyState, PageHeader, Spinner, StatusBadge, useToast } from "@/ui";
import { Forbidden } from "./Forbidden";

type ApplicationListItem = components["schemas"]["ApplicationListItem"];
const OPEN = new Set(["submitted", "under_review"]);

export function MyApplications() {
  const { can } = useAuth();
  if (!can("applications.view")) return <Forbidden />;
  return <MyApplicationsBody canWithdraw={can("applications.apply")} />;
}

function Row({ a, canWithdraw, onWithdraw }: { a: ApplicationListItem; canWithdraw: boolean; onWithdraw: () => void }) {
  const titleId = useId();
  return (
    <li aria-labelledby={titleId} className="flex flex-col gap-2 py-3 md:flex-row md:items-center">
      <div className="min-w-0 flex-1">
        <p id={titleId} className="truncate text-sm font-semibold text-navy">{a.headline}</p>
        <p className="truncate text-xs text-body">{`${a.property_address} · applied ${formatDate(a.created_at)}`}</p>
        <div className="mt-1"><StatusBadge status={a.status} audience="applicant" /></div>
      </div>
      {canWithdraw && OPEN.has(a.status) && (
        <Button variant="destructive" aria-label={`Withdraw application for ${a.headline}`} onClick={onWithdraw}>Withdraw</Button>
      )}
    </li>
  );
}

function MyApplicationsBody({ canWithdraw }: { canWithdraw: boolean }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [toWithdraw, setToWithdraw] = useState<ApplicationListItem | null>(null);
  const list = useCursorList<ApplicationListItem>(["applications", { mine: true }], async (cursor) =>
    unwrap(await api.GET("/api/v1/applications", { params: { query: { cursor: cursor ?? undefined, limit: 25 } } })),
  );
  const withdraw = useMutation({
    mutationFn: async (id: string) =>
      unwrap(await api.POST("/api/v1/applications/{application_id}/withdraw", { params: { path: { application_id: id } } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["applications"] });
      toast.show("Application withdrawn");
    },
    onError: (e) => toast.show(errorText(e, "Could not withdraw the application"), "error"),
    onSettled: () => setToWithdraw(null),
  });
  return (
    <div className="space-y-4">
      <PageHeader title="My applications" />
      {list.isLoading ? (
        <Spinner />
      ) : list.error ? (
        <EmptyState title="Couldn't load your applications" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState title="You haven't applied for any properties yet" text="When an agency shares a property link with you, you can apply from there." />
      ) : (
        <Card>
          <ul className="divide-y divide-surface">
            {list.items.map((a) => (
              <Row key={a.id} a={a} canWithdraw={canWithdraw} onWithdraw={() => setToWithdraw(a)} />
            ))}
          </ul>
          {list.hasMore && (
            <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>Load more</Button>
          )}
        </Card>
      )}
      <Dialog
        open={toWithdraw !== null}
        title="Withdraw this application?"
        onClose={() => setToWithdraw(null)}
        actions={
          <>
            <Button variant="secondary" onClick={() => setToWithdraw(null)}>Cancel</Button>
            <Button variant="destructive" loading={withdraw.isPending} onClick={() => toWithdraw && withdraw.mutate(toWithdraw.id)}>Withdraw</Button>
          </>
        }
      >
        The agency will stop considering it. You can apply again while the listing is open.
      </Dialog>
    </div>
  );
}
```

`frontend/src/pages/AccessChanged.tsx`: add `import { useNavigate } from "react-router-dom";`, then inside the component after the `switchTo` mutation:
```tsx
  const navigate = useNavigate();
  const openApplications = useMutation({
    mutationFn: async (membershipId: string) =>
      unwrap(await api.POST("/api/v1/auth/switch-membership", { body: { membership_id: membershipId } })),
    onSuccess: async () => {
      navigate("/my-applications");
      await refresh();
    },
    onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not open your applications", "error"),
  });
  const applicant = (me?.memberships ?? []).find((m) => m.role === "applicant");
```
In the `memberships.length > 0` branch, insert before `<Card title="Choose a role">`:
```tsx
          {applicant && (
            <Button className="w-full" loading={openApplications.isPending} onClick={() => openApplications.mutate(applicant.id)}>
              My applications
            </Button>
          )}
```
and change the `EmptyState` text in the no-memberships branch to:
```tsx
          text="You don't have access to any agency yet. If an agency sent you a link to apply for a property, open that link again to continue. If you think this is a mistake, contact your agency."
```

`frontend/src/routes.tsx`: rename the existing `export function AppRoutes()` to `function MainRoutes()`, delete its first five lines (the `useAuth()` destructuring stays but without `loading, error, retry`; the `if (loading)` and `if (error && !me)` blocks move to the new `AppRoutes`), so `MainRoutes` starts with:
```tsx
function MainRoutes() {
  const { me, role } = useAuth();
  if (!me) {
```
Add above it:
```tsx
export function AppRoutes() {
  const { me, loading, error, retry } = useAuth();
  if (loading) return <Spinner />;
  if (error && !me) {
    return (
      <div className="mx-auto max-w-md p-6">
        <EmptyState title="We couldn't reach the server" text="Please check your connection and try again." action={<Button onClick={retry}>Retry</Button>} />
      </div>
    );
  }
  // The apply page sits outside the sign-in branches so it works signed out, without memberships,
  // and stays mounted while /me changes after an application is sent.
  return (
    <Routes>
      <Route path="/apply/:slug" element={me?.mfa_setup_required ? <MfaSetup /> : <ApplyPage />} />
      <Route path="*" element={<MainRoutes />} />
    </Routes>
  );
}
```
Add imports `import { ApplyPage } from "@/pages/apply/ApplyPage";` and `import { MyApplications } from "@/pages/MyApplications";`, and inside the `<Route element={<AppLayout />}>` block:
```tsx
        <Route path="/my-applications" element={<MyApplications />} />
```
In `frontend/src/layout/nav.ts` delete `{ path: "/my-applications", title: "My applications" },` from `COMING_SOON_ROUTES`.

- [ ] **Step 6: Run the tests to verify they pass**

Run: `npx vitest run src/pages/apply src/pages/my-applications.test.tsx src/auth && npm test`
Expected: PASS, including the Foundation auth, access and layout tests (the applicant layout test now renders the real My applications page against the default empty `GET /applications` handler).

- [ ] **Step 7: Gate**

Run: `npm run lint && npm run typecheck && npm run build`
Expected: all pass.

- [ ] **Step 8: Check the journey locally**

With the stack running and a published listing: open `/apply/<slug>` in a private window, choose "Sign in to apply", sign up in the Cognito hosted UI, confirm you return to the same apply page, submit, choose "View my applications", withdraw. Repeat at 390x844. Check the page shows no street address, landlord or reference.

- [ ] **Step 9: Commit**

```bash
git add frontend/openapi.json frontend/src/api/schema.d.ts frontend/src/pages/apply frontend/src/pages/MyApplications.tsx frontend/src/pages/my-applications.test.tsx frontend/src/pages/AccessChanged.tsx frontend/src/auth/loginRedirect.ts frontend/src/auth/loginRedirect.test.ts frontend/src/routes.tsx frontend/src/layout/nav.ts frontend/src/test/handlers.ts frontend/src/test/fixtures.ts
git commit -m "feat(frontend): public apply page with sign-in return, My applications and withdraw

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---
### Task F8: Person record and erasure dialog

**Depends on:** F1, B12

**Files:**
- Create: `frontend/src/pages/people/PersonPage.tsx`, `frontend/src/pages/people/EraseDialog.tsx`, `frontend/src/pages/people/people.test.tsx`
- Modify: `frontend/src/routes.tsx`, `frontend/src/test/fixtures.ts`, `frontend/src/api/schema.d.ts` and `frontend/openapi.json` (regenerated)

**Interfaces:**
- Consumes: F1 helpers (`PageHeader`, `Card`, `KeyValue`, `StatusBadge`, `LoadError`, `TextField`, `FormError`, `Dialog`, `ROLE_LABELS`). Backend (B12): `GET /api/v1/people/{user_id}` -> `PersonOut` (`people.view`); `POST /api/v1/people/{user_id}/erase` (`EraseIn`) (`personal_data.erase`; 409 when refused).
- Produces:
  - Route `/people/:userId` (`PersonPage`, requires `people.view`). F3 (landlords) and F6 (tenants) already link here.
  - Erase section for users with `personal_data.erase`: the button when `can_erase`, otherwise the `erase_blockers` explained in words.
  - Query key `["person", userId]`.
  - Fixture `personFixture(overrides?)`.

- [ ] **Step 1: Regenerate the API types**

Run: `cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json && cd ../frontend && npm run gen:api && grep -c "PersonOut\|PersonMembershipOut\|PersonTenancyOut\|PersonApplicationOut\|EraseIn" src/api/schema.d.ts`
Expected: at least 5.

- [ ] **Step 2: Add the fixture**

Append to `frontend/src/test/fixtures.ts`:
```ts
// ---- People (F8) ----
export function personFixture(overrides: Partial<Schemas["PersonOut"]> = {}): Schemas["PersonOut"] {
  return {
    user_id: "u-amelia",
    full_name: "Amelia Grant",
    email: "amelia@example.test",
    phone: "07700 900123",
    erased: false,
    memberships: [{ role_key: "applicant", status: "active" }],
    tenancies: [],
    applications: [{ id: "a-amelia", property_address: "15 Alder Court, London E14 9XY", status: "rejected" }],
    can_erase: true,
    erase_blockers: [],
    ...overrides,
  };
}
```

- [ ] **Step 3: Write the failing tests**

`frontend/src/pages/people/people.test.tsx`:
```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, personFixture, type Role, type Schemas } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function setup(role: Role, person: Schemas["PersonOut"] = personFixture()) {
  const state = { person };
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/people/u-amelia", () => HttpResponse.json(state.person)),
  );
  return state;
}

test("landlords cannot open person records", async () => {
  setup("landlord");
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});

test("staff see the record but cannot erase", async () => {
  setup("agency_staff", personFixture({ tenancies: [{ id: "t-riverside", property_address: "24 Riverside Apartments, London E14 2AB", status: "ended" }] }));
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  expect(await screen.findByRole("heading", { level: 1, name: "Amelia Grant" })).toBeInTheDocument();
  const contact = screen.getByRole("region", { name: "Contact details" });
  expect(within(contact).getByText("amelia@example.test")).toBeInTheDocument();
  expect(within(contact).getByText("07700 900123")).toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "Access in this agency" })).getByText("Applicant")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /24 Riverside Apartments/ })).toHaveAttribute("href", "/tenancies/t-riverside");
  expect(screen.getByRole("link", { name: /15 Alder Court/ })).toHaveAttribute("href", "/applications/a-amelia");
  expect(screen.queryByRole("region", { name: "Personal data" })).toBeNull();
});

test("admin erases personal data after typing the exact name", async () => {
  const state = setup("agency_admin");
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/people/u-amelia/erase", async ({ request }) => {
      body = await request.json();
      state.person = personFixture({
        full_name: "Erased person",
        email: null,
        phone: null,
        erased: true,
        memberships: [],
        can_erase: false,
        erase_blockers: ["already_erased"],
      });
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  const section = await screen.findByRole("region", { name: "Personal data" });
  const open = within(section).getByRole("button", { name: "Erase personal data" });
  await userEvent.click(open);
  const dialog = screen.getByRole("dialog", { name: "Erase Amelia Grant's personal data?" });
  const confirm = within(dialog).getByLabelText('Type "Amelia Grant" to confirm');
  expect(confirm).toHaveFocus();
  const erase = within(dialog).getByRole("button", { name: "Erase personal data" });
  expect(erase).toBeDisabled();
  await userEvent.type(confirm, "amelia grant");
  expect(erase).toBeDisabled();
  await userEvent.clear(confirm);
  await userEvent.type(confirm, " Amelia Grant ");
  expect(erase).toBeEnabled();
  await userEvent.click(erase);
  expect(await screen.findByRole("status")).toHaveTextContent("Personal data erased");
  expect(body).toEqual({ confirm_name: "Amelia Grant" });
  expect(await screen.findByRole("heading", { level: 1, name: "Erased person" })).toBeInTheDocument();
  expect(screen.getByText("Erased")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Erase personal data" })).toBeNull();
});

test("server refusals stay in the dialog", async () => {
  setup("agency_admin");
  server.use(
    http.post("*/api/v1/people/u-amelia/erase", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "the person has an open application" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  await userEvent.click(await screen.findByRole("button", { name: "Erase personal data" }));
  const dialog = screen.getByRole("dialog");
  await userEvent.type(within(dialog).getByLabelText('Type "Amelia Grant" to confirm'), "Amelia Grant");
  await userEvent.click(within(dialog).getByRole("button", { name: "Erase personal data" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("the person has an open application");
});

test("blockers are explained when erasure is not possible", async () => {
  setup("agency_admin", personFixture({ can_erase: false, erase_blockers: ["active_tenancy", "other_agency"] }));
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  const section = await screen.findByRole("region", { name: "Personal data" });
  expect(within(section).getByText("They have an active tenancy with your agency.")).toBeInTheDocument();
  expect(within(section).getByText("They have access to another agency.")).toBeInTheDocument();
  expect(within(section).queryByRole("button")).toBeNull();
});

test("unknown people show not found", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/people/nobody", () => HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/nobody" });
  expect(await screen.findByText("Person not found")).toBeInTheDocument();
});
```

- [ ] **Step 4: Run the tests to verify they fail**

Run: `npx vitest run src/pages/people`
Expected: FAIL - `/people/u-amelia` renders "Page not found".

- [ ] **Step 5: Implement**

`frontend/src/pages/people/EraseDialog.tsx`:
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { Button, Dialog, FormError, TextField, useToast } from "@/ui";

type PersonOut = components["schemas"]["PersonOut"];

export function EraseDialog({ person, onClose }: { person: PersonOut; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [typed, setTyped] = useState("");
  const matches = typed.trim() === person.full_name;
  const erase = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/people/{user_id}/erase", {
          params: { path: { user_id: person.user_id } },
          body: { confirm_name: typed.trim() },
        }),
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["person", person.user_id] });
      toast.show("Personal data erased");
      onClose();
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (matches) erase.mutate();
  };
  return (
    <Dialog open title={`Erase ${person.full_name}'s personal data?`} onClose={onClose}>
      <form noValidate onSubmit={submit} className="space-y-3">
        <TextField
          label={`Type "${person.full_name}" to confirm`}
          name="confirm_name"
          value={typed}
          onChange={setTyped}
          autoComplete="off"
          hint="This can't be undone."
          required
        />
        <ul className="list-disc space-y-1 pl-5">
          <li>Their name, email address and phone number are removed.</li>
          <li>Personal details in their applications are removed.</li>
          <li>Their access to this agency ends and their sign-in account is disabled.</li>
          <li>Records stay, shown as "Erased person".</li>
        </ul>
        <FormError error={erase.error} fallback="Could not erase the personal data" />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="destructive" disabled={!matches} loading={erase.isPending}>Erase personal data</Button>
        </div>
      </form>
    </Dialog>
  );
}
```

`frontend/src/pages/people/PersonPage.tsx`:
```tsx
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { ROLE_LABELS } from "@/layout/nav";
import { Badge, Button, Card, KeyValue, LoadError, PageHeader, Spinner, StatusBadge } from "@/ui";
import { Forbidden } from "../Forbidden";
import { EraseDialog } from "./EraseDialog";

type PersonOut = components["schemas"]["PersonOut"];

const BLOCKERS: Record<string, string> = {
  active_tenancy: "They have an active tenancy with your agency.",
  open_application: "They have an open application.",
  other_agency: "They have access to another agency.",
  staff_member: "They are a member of agency staff.",
  already_erased: "Their personal data has already been erased.",
};

export function PersonPage() {
  const { userId = "" } = useParams();
  const { can } = useAuth();
  if (!can("people.view")) return <Forbidden />;
  return <PersonBody userId={userId} canErase={can("personal_data.erase")} />;
}

function LinkList({ items, to }: { items: { id: string; property_address: string; status: string }[]; to: (id: string) => string }) {
  if (items.length === 0) return <p className="text-sm text-body">None.</p>;
  return (
    <ul className="divide-y divide-surface">
      {items.map((i) => (
        <li key={i.id}>
          <Link to={to(i.id)} className="flex min-h-11 items-center gap-3 py-2 hover:bg-surface">
            <span className="min-w-0 flex-1 truncate text-sm font-semibold text-primary">{i.property_address}</span>
            <StatusBadge status={i.status} />
          </Link>
        </li>
      ))}
    </ul>
  );
}

function PersonalDataCard({ person }: { person: PersonOut }) {
  const [open, setOpen] = useState(false);
  return (
    <Card title="Personal data">
      {person.can_erase ? (
        <>
          <p className="text-sm text-body">You can erase this person's personal data when they ask, or when you no longer need it.</p>
          <Button variant="destructive" className="mt-3 w-full md:w-auto" onClick={() => setOpen(true)}>Erase personal data</Button>
          {open && <EraseDialog person={person} onClose={() => setOpen(false)} />}
        </>
      ) : (
        <>
          <p className="text-sm text-body">Personal data can't be erased yet:</p>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-navy">
            {person.erase_blockers.map((b) => <li key={b}>{BLOCKERS[b] ?? b}</li>)}
          </ul>
        </>
      )}
    </Card>
  );
}

function PersonBody({ userId, canErase }: { userId: string; canErase: boolean }) {
  const query = useQuery({
    queryKey: ["person", userId],
    queryFn: async () => unwrap(await api.GET("/api/v1/people/{user_id}", { params: { path: { user_id: userId } } })),
  });
  if (query.isPending) return <Spinner />;
  if (query.isError) return <LoadError error={query.error} thing="person" />;
  const p = query.data;
  return (
    <div className="space-y-4">
      <PageHeader title={p.erased ? "Erased person" : p.full_name} />
      {p.erased && (
        <div className="flex items-center gap-2">
          <Badge tone="gray">Erased</Badge>
          <p className="text-sm text-body">Records are kept without names or contact details.</p>
        </div>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        <Card title="Contact details">
          <KeyValue rows={[{ label: "Email", value: p.email ?? "-" }, { label: "Phone", value: p.phone ?? "-" }]} />
        </Card>
        <Card title="Access in this agency">
          {p.memberships.length === 0 ? (
            <p className="text-sm text-body">No current access.</p>
          ) : (
            <ul className="divide-y divide-surface">
              {p.memberships.map((m) => (
                <li key={`${m.role_key}-${m.status}`} className="flex items-center justify-between py-2 text-sm">
                  <span className="font-semibold text-navy">{ROLE_LABELS[m.role_key] ?? m.role_key}</span>
                  <StatusBadge status={m.status} />
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Tenancies">
          <LinkList items={p.tenancies} to={(id) => `/tenancies/${id}`} />
        </Card>
        <Card title="Applications">
          <LinkList items={p.applications} to={(id) => `/applications/${id}`} />
        </Card>
        {canErase && !p.erased && <PersonalDataCard person={p} />}
      </div>
    </div>
  );
}
```

In `frontend/src/routes.tsx` add `import { PersonPage } from "@/pages/people/PersonPage";` and inside the layout block:
```tsx
        <Route path="/people/:userId" element={<PersonPage />} />
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `npx vitest run src/pages/people && npm test`
Expected: PASS.

- [ ] **Step 7: Gate**

Run: `npm run lint && npm run typecheck && npm run build && npm audit --audit-level=high`
Expected: all pass; `npm audit` reports no high or critical issues (no dependencies were added in this plan).

- [ ] **Step 8: Check by eye and keyboard**

As the seeded agency admin open a person from a property's landlord list and from a tenancy; open the erase dialog with the keyboard, confirm focus lands in the name field, Escape closes it and focus returns to "Erase personal data". Check 390x844 and 1280x900.

- [ ] **Step 9: Commit**

```bash
git add frontend/openapi.json frontend/src/api/schema.d.ts frontend/src/pages/people frontend/src/routes.tsx frontend/src/test/fixtures.ts
git commit -m "feat(frontend): person record with personal data erasure

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

## Could not resolve while planning

- **Content Security Policy for media.** `infra/pp_infra/web.py` sets `connect-src 'self'` and `img-src 'self' data:`. Browser uploads (presigned POST to the S3 bucket) and staff previews (presigned GET URLs on the bucket) are blocked in deployed environments until the infra plan adds the bucket's regional S3 origin to `connect-src` and `img-src`. Public listing photos are served through CloudFront `/media/*` on the same origin, so they are not affected. Raised for the infra plan (I1/I2); the frontend code does not change.
- **Backend route shapes** (Decisions 1-3) are confirmed by backend part A, including `POST /apply/{slug}` -> 201 `ApplicationOut`, `GET /listings` -> `Page[ListingOut]`, `GET /properties?archived=true` (archived only), and switch-membership from a user-only session. The nested landlord invite model is `LandlordInviteIn`; the frontend only names `LandlordAddIn`, so nothing changes. The regenerate step in each task stays the source of truth.
