# Agency onboarding, People and the operator console (Sub-project 12) Implementation Plan - Part 02: Frontend

> **For the builder:** work through the tasks in order, one commit per task. Steps use checkbox (`- [ ]`) syntax for tracking. No process skill is needed or expected for this plan: build, review and test directly.

**Goal:** The Start an agency page and the changed no-access screen, pending invites and the Join page, the Home notices and the Get started list, the People area with its dialogs, the Access cards on the person page, "Your workspaces" on Profile, Agency settings, the suspended banner, and the operator console (Overview, Agencies, the workspace page and its dialogs, Create an agency, Operators, Activity, Accounts).

**Architecture:** Nine tasks in order F-1 to F-9, on the client types regenerated in B-10. New files are given in full where they carry logic; a screen that is only layout is given as its component contract plus the exact wording, and follows the page pattern of `src/pages/operator/ReportsQueue.tsx` (PageHeader, Spinner, LoadError, Card, EmptyState, Previous/Next). Changes to existing files are **Edits** (`Find` exactly once, `Replace with`). New folders: `src/pages/agency/`, more files in `src/pages/people/` and `src/pages/operator/`, and `src/layout/WorkspaceBanner.tsx` (overview, Shared contracts).

**Tech Stack:** See `2026-12-22-agency-onboarding-00-overview.md`.

**Spec:** `docs/superpowers/specs/2026-12-22-agency-onboarding-people-design.md` (D1 to D44, section 9 screens, section 13 accessibility). The overview's Global Constraints and Shared contracts apply to every task here. Every shell that runs `npm` first runs `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"`; run commands from `frontend/`.

**Wording rule (all tasks):** the screen text is the spec's, word for word. No agency-facing text says verified, compliant, compliance, accredited, regulated, vetted or approved; an empty item reads "Not recorded"; the operator's screens may say "Approve". Status is always a word, never colour alone. F-9 checks this with a test.

**Shared test setup (all tasks):** tests render `<AppRoutes />` with `renderWithProviders(..., { route })`, answer `/api/v1/auth/me` with `meFixture(...)` through `server.use(...)`, and find things by role and name, as `src/pages/operator/operator.test.tsx` does. Every mutation test also asserts the request body it sent.

---

### Task F-1: Foundations - types, fixtures, return paths, labels, the suspended banner

**Files:**

- Modify: `src/api/client.ts`, `src/test/fixtures.ts`, `src/test/handlers.ts`, `src/auth/loginRedirect.ts`, `src/auth/loginRedirect.test.ts`, `src/layout/AppLayout.tsx`, `src/layout/layout.test.tsx`
- Create: `src/pages/people/labels.ts`, `src/pages/people/labels.test.ts`, `src/pages/agency/queries.ts`, `src/layout/WorkspaceBanner.tsx`

**Interfaces:**

- Consumes: the regenerated `schema.d.ts` (B-10): `MeOut.pending_invites`, `MeOut.support_email`, `MembershipOut.agency_status` and `advertising_status`, `WorkspaceOut`, `PeopleRowOut`.
- Produces: types `Workspace`, `PendingInvite`, `PeopleRow`; fixtures `workspaceFixture`, `peopleRow`, `peoplePage`, `gettingStarted`, `OPERATOR_PERMS`, `operatorMe`; `loginUrl` accepting `/start-agency` and `/join`; `labels.ts` (`STATE_LABELS`, `STATE_TONES`, `STATE_FILTER`, `dateLine`, `countLine`, `INVITE_ROLES`, `historyLabel`, `GROUPS`); `useWorkspace(enabled)`; `<WorkspaceBanner />` on every page of the app layout.

- [ ] **Step 1: Write the failing tests**

In `src/auth/loginRedirect.test.ts` replace the test "only apply paths are passed as return_to" with:

```ts
test("only the known paths are passed as return_to", () => {
  expect(loginUrl()).toBe("/api/v1/auth/login");
  expect(loginUrl("/apply/k3J9xQ2mP0aZ")).toBe("/api/v1/auth/login?return_to=%2Fapply%2Fk3J9xQ2mP0aZ");
  expect(loginUrl("/start-agency")).toBe("/api/v1/auth/login?return_to=%2Fstart-agency");
  expect(loginUrl("/join")).toBe("/api/v1/auth/login?return_to=%2Fjoin");
  for (const path of ["/home", "/start-agency/x", "/join?next=/home", "//evil.example", "/apply/short"]) {
    expect(loginUrl(path)).toBe("/api/v1/auth/login");
  }
});
```

(Keep the file's other assertions; **Confirm** its imports.)

Create `src/pages/people/labels.test.ts`:

```ts
import { countLine, dateLine, historyLabel, INVITE_ROLES, STATE_LABELS } from "./labels";

const base = { invited_at: "2026-12-20T10:00:00Z", invite_expires_at: "2026-12-27T10:00:00Z", since: "2026-12-20T10:00:00Z" };

test("each state has its words and its line of dates", () => {
  expect(STATE_LABELS).toEqual({
    not_invited: "Not invited",
    invited: "Invited",
    invite_expired: "Invite expired",
    active: "Active",
    removed: "Access removed",
  });
  expect(dateLine({ ...base, state: "invited" })).toBe("Invited 20 Dec 2026 - expires 27 Dec 2026");
  expect(dateLine({ ...base, state: "invite_expired" })).toBe("Invite expired 27 Dec 2026");
  expect(dateLine({ ...base, state: "not_invited", invited_at: null, invite_expires_at: null })).toBe("Added 20 Dec 2026 - not invited");
  expect(dateLine({ ...base, state: "active" })).toBe("Active since 20 Dec 2026");
  expect(dateLine({ ...base, state: "removed" })).toBe("Access removed 20 Dec 2026");
});

test("landlords and tenants show what they are linked to", () => {
  expect(countLine("landlords", { properties: 0, tenancies: 0 })).toBe("No properties yet");
  expect(countLine("landlords", { properties: 1, tenancies: 0 })).toBe("1 property");
  expect(countLine("landlords", { properties: 3, tenancies: 0 })).toBe("3 properties");
  expect(countLine("tenants", { properties: 0, tenancies: 1 })).toBe("1 tenancy");
  expect(countLine("tenants", { properties: 0, tenancies: 2 })).toBe("2 tenancies");
  expect(countLine("team", { properties: 0, tenancies: 0 })).toBeNull();
});

test("access history is put into words", () => {
  expect(historyLabel("member.invite")).toBe("Invited");
  expect(historyLabel("membership.activate")).toBe("Joined");
  expect(historyLabel("member.role_change", "agency_admin")).toBe("Made admin");
  expect(historyLabel("member.role_change", "agency_staff")).toBe("Made staff");
  expect(historyLabel("member.leave")).toBe("Left");
});

test("the invite choices explain each role", () => {
  expect(INVITE_ROLES.map((r) => [r.role, r.title])).toEqual([
    ["agency_admin", "Admin"],
    ["agency_staff", "Staff"],
    ["landlord", "Landlord"],
  ]);
  expect(INVITE_ROLES[1].help).toBe(
    "Manages properties, tenancies, listings, repairs and rent. Can add landlords. Cannot invite or remove team members or change agency settings.",
  );
});
```

Append to `src/layout/layout.test.tsx` (it already imports `screen`, `http`, `HttpResponse`, `AppRoutes`, `meFixture`, `renderWithProviders`, `server`; add `workspaceFixture` to the fixtures import):

```tsx
function suspended(role: "agency_admin" | "tenant", support_email: string | null) {
  const me = meFixture(role);
  me.memberships[0] = { ...me.memberships[0], agency_status: "suspended" };
  return { ...me, support_email };
}

test("a suspended workspace says so on every page, with the reason for people who manage it", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(suspended("agency_admin", "help@example.test"))),
    http.get("*/api/v1/workspaces/current", () =>
      HttpResponse.json(workspaceFixture({ status: "suspended", details: { ...workspaceFixture().details!, suspension_note: "Reports about adverts" } })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const banner = await screen.findByRole("status", { name: "Workspace suspended" });
  expect(banner).toHaveTextContent("This workspace is suspended. You can read your records but cannot change anything.");
  expect(await screen.findByText("Reason: Reports about adverts")).toBeInTheDocument();
  expect(screen.getByText("Contact support: help@example.test")).toBeInTheDocument();
});

test("a tenant of a suspended workspace reads the banner without the reason", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(suspended("tenant", null))));
  renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByRole("status", { name: "Workspace suspended" })).toBeInTheDocument();
  expect(screen.queryByText(/^Reason:/)).toBeNull();
  expect(screen.queryByText(/Contact support/)).toBeNull();
});

test("an active workspace has no banner", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))));
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  expect(await screen.findByRole("heading", { name: "Profile" })).toBeInTheDocument();
  expect(screen.queryByRole("status", { name: "Workspace suspended" })).toBeNull();
});
```

- [ ] **Step 2: Run them and see them fail**

Run: `npx vitest run src/auth/loginRedirect.test.ts src/pages/people/labels.test.ts src/layout/layout.test.tsx`
Expected: FAIL (no `labels` module, `workspaceFixture` is not exported, `/start-agency` is not passed on).

- [ ] **Step 3: Write the code**

**Edit `src/api/client.ts`.** Below the `Member` type add:

```ts
export type Workspace = components["schemas"]["WorkspaceOut"];
export type PendingInvite = components["schemas"]["PendingInviteOut"];
export type PeopleRow = components["schemas"]["PeopleRowOut"];
```

**Edit `src/auth/loginRedirect.ts`.** Replace the `RETURN_TO` line with:

```ts
// The same three shapes the API accepts (backend `RETURN_TO_PATTERN`); anything else is dropped.
const RETURN_TO = /^(\/apply\/[A-Za-z0-9]{12}|\/start-agency|\/join)$/;
```

**Edit `src/test/fixtures.ts`.**

1. In `AGENCY_PERMS` add `"people.manage"` (after `"people.view"`).
2. Replace the `ADMIN_PERMS` line with `const ADMIN_PERMS = [...AGENCY_PERMS, "audit.view", "personal_data.erase", "staff.invite", "staff.remove", "workspace.manage"].sort();` and, in the `owner_landlord` line, remove `"workspace.manage"` from the added keys (it now comes with `ADMIN_PERMS`).
3. In `meFixture`, add to the `membership` literal `agency_status: "active", advertising_status: "approved",` and to the returned object `pending_invites: [], support_email: null,`. Give `OWNER_MEMBERSHIP` and every other `Membership` literal in the test files the same two fields (the type check lists them).
4. Append:

```ts
export function workspaceFixture(overrides: Partial<Schemas["WorkspaceOut"]> = {}): Schemas["WorkspaceOut"] {
  return {
    id: "00000000-0000-0000-0000-00000000aa01",
    name: "Prime Property Management",
    kind: "agency",
    public_label: "Prime Lettings",
    status: "active",
    advertising_status: "approved",
    details: {
      advertising_note: "",
      suspension_note: "",
      contact_email: "office@prime.example.test",
      contact_phone: "020 7946 0000",
      office_address: "1 High Street, London",
      office_postcode: "E14 5AB",
      redress_scheme: "tpo",
      redress_number: "T01234",
      cmp_state: "member",
      cmp_scheme: "propertymark",
      cmp_number: "C0123",
      fees_url: "https://prime.example.test/fees",
      terms_accepted_at: "2026-12-01T09:00:00Z",
    },
    ...overrides,
  };
}

export function peopleRow(overrides: Partial<Schemas["PeopleRowOut"]> = {}): Schemas["PeopleRowOut"] {
  return {
    membership_id: "m-sam",
    user_id: "u-sam",
    full_name: "Sam Staff",
    email: "sam@example.test",
    role: "agency_staff",
    state: "active",
    invited_at: "2026-12-01T09:00:00Z",
    invite_expires_at: null,
    since: "2026-12-02T09:00:00Z",
    properties: 0,
    tenancies: 0,
    is_you: false,
    ...overrides,
  };
}

export function peoplePage(items: Schemas["PeopleRowOut"][], overrides: Partial<Schemas["PeoplePageOut"]> = {}): Schemas["PeoplePageOut"] {
  const pending = items.filter((i) => i.state === "invited" || i.state === "invite_expired").length;
  return { items, page: 1, total: items.length, total_pages: 1, pending, ...overrides };
}

export function gettingStarted(done: string[] = [], dismissed = false): Schemas["GettingStartedOut"] {
  const keys = ["details", "team", "landlord", "property", "tenancy", "listing"];
  return { dismissed, steps: keys.map((key) => ({ key, done: done.includes(key) })) };
}

export const OPERATOR_PERMS = [
  "marketplace.listings.moderate", "marketplace.listings.view", "marketplace.reports.view",
  "platform.accounts.lookup", "platform.activity.view", "platform.operators.manage",
  "platform.workspaces.manage", "platform.workspaces.view",
];

/** An operator: with no membership by default (they land on the operator Overview). */
export function operatorMe(withMembership = false, operator_permissions: string[] = OPERATOR_PERMS): Me {
  const base = meFixture("agency_admin");
  return withMembership
    ? { ...base, operator_permissions }
    : { ...base, memberships: [], active_membership_id: null, permissions: [], operator_permissions };
}
```

**Edit `src/test/handlers.ts`.** Import `workspaceFixture` and add to the `handlers` list (so existing page tests need no change; a test that cares overrides them):

```ts
  // Onboarding (sub-project 12): Home asks for the list only when it is not dismissed.
  http.get("*/api/v1/workspaces/current/getting-started", () => HttpResponse.json({ dismissed: true, steps: [] })),
  http.get("*/api/v1/workspaces/current", () => HttpResponse.json(workspaceFixture())),
```

**Create `src/pages/people/labels.ts`:**

```ts
import { formatDate } from "@/lib/format";
import type { BadgeTone } from "@/ui";

export type PeopleState = "not_invited" | "invited" | "invite_expired" | "active" | "removed";
export type PeopleGroup = "team" | "landlords" | "tenants";

export const GROUPS: { key: PeopleGroup; label: string }[] = [
  { key: "team", label: "Team" },
  { key: "landlords", label: "Landlords" },
  { key: "tenants", label: "Tenants" },
];

export const STATE_LABELS: Record<PeopleState, string> = {
  not_invited: "Not invited",
  invited: "Invited",
  invite_expired: "Invite expired",
  active: "Active",
  removed: "Access removed",
};

export const STATE_TONES: Record<PeopleState, BadgeTone> = {
  not_invited: "gray",
  invited: "amber",
  invite_expired: "red",
  active: "green",
  removed: "gray",
};

export const STATE_FILTER = [{ value: "", label: "All" }, ...Object.entries(STATE_LABELS).map(([value, label]) => ({ value, label }))];

type Dated = { state: string; invited_at?: string | null; invite_expires_at?: string | null; since: string };

/** The one line of dates under a person's name (spec 9.4). */
export function dateLine(row: Dated): string {
  switch (row.state) {
    case "invited":
      return `Invited ${formatDate(row.invited_at ?? row.since)} - expires ${formatDate(row.invite_expires_at ?? row.since)}`;
    case "invite_expired":
      return `Invite expired ${formatDate(row.invite_expires_at ?? row.since)}`;
    case "not_invited":
      return `Added ${formatDate(row.since)} - not invited`;
    case "removed":
      return `Access removed ${formatDate(row.since)}`;
    default:
      return `Active since ${formatDate(row.since)}`;
  }
}

export function countLine(group: PeopleGroup, row: { properties: number; tenancies: number }): string | null {
  if (group === "landlords") {
    if (row.properties === 0) return "No properties yet";
    return `${row.properties} ${row.properties === 1 ? "property" : "properties"}`;
  }
  if (group === "tenants") return `${row.tenancies} ${row.tenancies === 1 ? "tenancy" : "tenancies"}`;
  return null;
}

export const INVITE_ROLES = [
  {
    role: "agency_admin",
    title: "Admin",
    help: "Can do everything, including inviting and removing team members and changing agency settings.",
  },
  {
    role: "agency_staff",
    title: "Staff",
    help: "Manages properties, tenancies, listings, repairs and rent. Can add landlords. Cannot invite or remove team members or change agency settings.",
  },
  {
    role: "landlord",
    title: "Landlord",
    help: "Sees their own properties, tenancies, rent and reports, and decides applications when a property is set up that way.",
  },
] as const;
export type InviteRole = (typeof INVITE_ROLES)[number]["role"];
export const TENANT_INVITE_NOTE = "Tenants are invited when their tenancy is made active.";

const HISTORY_LABELS: Record<string, string> = {
  "member.invite": "Invited",
  "member.resend_invite": "Invite resent",
  "membership.activate": "Joined",
  "member.remove": "Access removed",
  "member.restore": "Access restored",
  "member.leave": "Left",
};

/** Access history (spec 9.5): the audit action, and for a role change the new role, in words. */
export function historyLabel(action: string, role?: string | null): string {
  if (action === "member.role_change") return role === "agency_admin" ? "Made admin" : "Made staff";
  return HISTORY_LABELS[action] ?? action;
}
```

**Create `src/pages/agency/queries.ts`:**

```ts
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";

export const WORKSPACE_KEY = ["workspace", "current"] as const;

/** The active workspace. `details` is filled only for people who hold `workspace.manage`. */
export function useWorkspace(enabled = true) {
  return useQuery({
    queryKey: WORKSPACE_KEY,
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/workspaces/current")),
  });
}
```

**Create `src/layout/WorkspaceBanner.tsx`:**

```tsx
import { useAuth } from "@/auth/AuthProvider";
import { useWorkspace } from "@/pages/agency/queries";

/** Shown on every page of a suspended workspace, to every role (spec 9.8). The reason and the
 * support address are for the people who manage the workspace. */
export function WorkspaceBanner() {
  const { me, activeMembership, can } = useAuth();
  const isSuspended = activeMembership?.agency_status === "suspended";
  const manages = can("workspace.manage");
  const workspace = useWorkspace(isSuspended && manages);
  if (!isSuspended) return null;
  const reason = workspace.data?.details?.suspension_note;
  return (
    <div role="status" aria-label="Workspace suspended" className="mb-4 rounded-card border border-red-200 bg-red-50 p-4 text-sm text-red-900">
      <p>
        <strong>This workspace is suspended.</strong> You can read your records but cannot change anything.
      </p>
      {manages && reason && <p className="mt-1">Reason: {reason}</p>}
      {manages && <p className="mt-1">{me?.support_email ? `Contact support: ${me.support_email}` : "Contact support."}</p>}
    </div>
  );
}
```

**Edit `src/layout/AppLayout.tsx`.** Import `WorkspaceBanner` and render it as the first child of `<main>`, just above `<Outlet />`.

- [ ] **Step 4: Run the tests and the gate**

Run: `npx vitest run src/auth/loginRedirect.test.ts src/pages/people/labels.test.ts src/layout/layout.test.tsx`, then `npm run lint && npm run typecheck && npm test`.
Expected: all pass. The type check is the first one on the regenerated types: fix any `Membership` or `Me` literal it lists by adding the new fields.

- [ ] **Step 5: Commit**

```bash
git add frontend/src
git commit -m "feat(onboarding-ui): types, fixtures, return paths, people labels and the suspended banner" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task F-2: Start an agency, the no-access screen, pending invites and Join

**Files:**

- Create: `src/pages/agency/agencyForm.ts`, `src/pages/agency/AgencyFields.tsx`, `src/pages/agency/StartAgency.tsx`, `src/pages/agency/PendingInvites.tsx`, `src/pages/agency/Join.tsx`, `src/pages/agency/agency.test.tsx`
- Modify: `src/pages/AccessChanged.tsx`, `src/routes.tsx`, `src/pages/my-applications.test.tsx` and `src/pages/workspaces/start-workspace.test.tsx` (only where they assert the old empty-state text)

**Interfaces:**

- Consumes: `POST /api/v1/agencies` (`AgencyIn` to 201 `WorkspaceCreatedOut`; 422 per field; 409 `agency-limit`), `POST /api/v1/auth/me/invites/accept` (204), `MeOut.pending_invites`, `useAuth().switchMembership` and `refresh`.
- Produces: `AgencyValues`, `EMPTY_AGENCY`, `validateAgency(values, { terms })`, `agencyBody(values)`, `cleanFieldErrors(error)`, the option lists; `<AgencyFields values errors onChange />` (reused by Agency settings in F-6); routes `/start-agency` and `/join` in all three branches (signed out, no membership, signed in).

- [ ] **Step 1: Write the failing tests**

Create `src/pages/agency/agency.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { Me } from "@/api/client";
import { loginRedirect } from "@/auth/loginRedirect";
import { AppRoutes } from "@/routes";
import { meFixture, workspaceCreatedFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { agencyBody, EMPTY_AGENCY, validateAgency } from "./agencyForm";

const NO_ACCESS: Me = meFixture("tenant", { memberships: [], active_membership_id: null, permissions: [] });
const INVITE = {
  membership_id: "m-invite",
  agency_name: "Prime Property Management",
  agency_kind: "agency" as const,
  role: "agency_staff",
  invited_at: "2026-12-20T10:00:00Z",
  expires_at: "2026-12-27T10:00:00Z",
};
const FILLED = {
  ...EMPTY_AGENCY,
  name: "Prime Property Management",
  public_label: "Prime Lettings",
  contact_email: "office@prime.example.test",
  contact_phone: "020 7946 0000",
  office_postcode: "E14 5AB",
};

test("validateAgency asks for the required fields and the terms", () => {
  expect(validateAgency(EMPTY_AGENCY, { terms: false })).toEqual({
    name: "Enter your agency's name",
    public_label: "Enter the name shown on listings",
    contact_email: "Enter a contact email",
    contact_phone: "Enter a contact phone number",
    office_postcode: "Enter your office postcode",
    accept_terms: "You must agree to the terms to continue",
  });
  expect(validateAgency(FILLED, { terms: true })).toEqual({});
  expect(validateAgency({ ...FILLED, cmp_state: "member" }, { terms: true })).toEqual({ cmp_scheme: "Choose a scheme" });
  expect(validateAgency({ ...FILLED, name: "x" }, { terms: true })).toEqual({ name: "Use between 2 and 120 characters" });
});

test("agencyBody sends empty optional fields as null and a scheme only for a member", () => {
  expect(agencyBody({ ...FILLED, cmp_state: "no_client_money", cmp_scheme: "rics", fees_url: " " })).toEqual({
    name: "Prime Property Management",
    public_label: "Prime Lettings",
    contact_email: "office@prime.example.test",
    contact_phone: "020 7946 0000",
    office_postcode: "E14 5AB",
    office_address: null,
    redress_scheme: null,
    redress_number: null,
    cmp_state: "no_client_money",
    cmp_scheme: null,
    cmp_number: null,
    fees_url: null,
  });
});

test("the no-access screen offers both ways to start and explains invites", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(NO_ACCESS)));
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { name: "Welcome to Property Platform" })).toBeInTheDocument();
  expect(
    screen.getByText("If a letting agent or landlord invited you, use the email address they invited. You can also start your own workspace."),
  ).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Manage my own properties" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Set up a letting agency" }));
  expect(await screen.findByRole("heading", { name: "Set up your letting agency" })).toBeInTheDocument();
});

test("creating an agency sends the form, opens the agency and says it is ready", async () => {
  let created: unknown = null;
  let switched = false;
  const after = meFixture("agency_admin");
  after.memberships[0] = { ...after.memberships[0], advertising_status: "waiting" };
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(switched ? after : NO_ACCESS)),
    http.post("*/api/v1/agencies", async ({ request }) => {
      created = await request.json();
      return HttpResponse.json(workspaceCreatedFixture(), { status: 201 });
    }),
    http.post("*/api/v1/auth/switch-membership", () => {
      switched = true;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/start-agency" });
  await userEvent.type(await screen.findByLabelText(/^Agency name/), "Prime Property Management");
  await userEvent.type(screen.getByLabelText(/^Name shown on listings/), "Prime Lettings");
  await userEvent.type(screen.getByLabelText(/^Contact email/), "office@prime.example.test");
  await userEvent.type(screen.getByLabelText(/^Contact phone/), "020 7946 0000");
  await userEvent.type(screen.getByLabelText(/^Office postcode/), "E14 5AB");
  await userEvent.click(screen.getByRole("button", { name: "Create agency" }));
  expect(await screen.findByText("You must agree to the terms to continue")).toBeInTheDocument();
  expect(created).toBeNull();
  expect(screen.getByRole("link", { name: "terms of use" })).toHaveAttribute("href", "/terms");
  await userEvent.click(screen.getByRole("checkbox", { name: /I agree to the terms of use/ }));
  await userEvent.click(screen.getByRole("button", { name: "Create agency" }));
  expect(await screen.findByText("Your agency is ready")).toBeInTheDocument();
  expect(created).toMatchObject({ name: "Prime Property Management", public_label: "Prime Lettings", cmp_state: "not_recorded", accept_terms: true });
  expect(await screen.findByRole("heading", { name: /Emma/ })).toBeInTheDocument();
});

test("the API's refusals are shown on the field or above the button", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(NO_ACCESS)),
    http.post("*/api/v1/agencies", () =>
      HttpResponse.json(
        { type: "validation-error", title: "Validation error", status: 422, errors: [{ loc: ["body", "office_postcode"], msg: "Value error, Enter a full UK postcode" }] },
        { status: 422 },
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/start-agency" });
  for (const [label, value] of [["Agency name", "Prime"], ["Name shown on listings", "Prime"], ["Contact email", "a@b.test"], ["Contact phone", "020 7946 0000"], ["Office postcode", "nope"]]) {
    await userEvent.type(await screen.findByLabelText(new RegExp(`^${label}`)), value);
  }
  await userEvent.click(screen.getByRole("checkbox", { name: /I agree to the terms of use/ }));
  await userEvent.click(screen.getByRole("button", { name: "Create agency" }));
  expect(await screen.findByText("Enter a full UK postcode")).toBeInTheDocument();
});

test("a pending invite is offered on the no-access screen and accepting it opens the workspace", async () => {
  let accepted = false;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(accepted ? meFixture("agency_staff") : { ...NO_ACCESS, pending_invites: [INVITE] })),
    http.post("*/api/v1/auth/me/invites/accept", () => {
      accepted = true;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/" });
  const card = (await screen.findByRole("heading", { name: "You have been invited" })).closest("section")!;
  expect(within(card).getByText("Prime Property Management - Agency staff, invited 20 Dec 2026")).toBeInTheDocument();
  await userEvent.click(within(card).getByRole("button", { name: "Accept" }));
  expect(await screen.findByRole("heading", { name: /Emma/ })).toBeInTheDocument();
});

test("the join link accepts a pending invite, and says so when there is none", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(NO_ACCESS)));
  renderWithProviders(<AppRoutes />, { route: "/join" });
  expect(await screen.findByRole("heading", { name: "Nothing to accept" })).toBeInTheDocument();
  expect(
    screen.getByText("This invite has already been used, has expired or was cancelled. Ask the person who invited you to send it again."),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Go to Home" })).toHaveAttribute("href", "/");
});

test("signed out, the join and start-agency links go to sign-in and come back", async () => {
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => undefined);
  renderWithProviders(<AppRoutes />, { route: "/join" });
  await vi.waitFor(() => expect(go).toHaveBeenCalledWith("/join"));
  go.mockRestore();
});
```

Update the two existing tests that assert the old empty-state sentence ("If you were sent a link to apply ...") to the new one; the title "You don't have access to any properties yet" and the button "Manage my own properties" are unchanged.

- [ ] **Step 2: Run them and see them fail**

Run: `npx vitest run src/pages/agency/agency.test.tsx`
Expected: FAIL (no `agencyForm` module).

- [ ] **Step 3: Write the form module and the fields**

Create `src/pages/agency/agencyForm.ts`:

```ts
import type { components } from "@/api/schema";
import { fieldErrors, type FieldErrors } from "@/api/errors";

export type AgencyBody = Omit<components["schemas"]["AgencyIn"], "accept_terms">;
export type AgencyValues = {
  name: string;
  public_label: string;
  contact_email: string;
  contact_phone: string;
  office_postcode: string;
  office_address: string;
  redress_scheme: string; // "" is "Not recorded"
  redress_number: string;
  cmp_state: string;
  cmp_scheme: string;
  cmp_number: string;
  fees_url: string;
};

export const EMPTY_AGENCY: AgencyValues = {
  name: "",
  public_label: "",
  contact_email: "",
  contact_phone: "",
  office_postcode: "",
  office_address: "",
  redress_scheme: "",
  redress_number: "",
  cmp_state: "not_recorded",
  cmp_scheme: "",
  cmp_number: "",
  fees_url: "",
};

export const REDRESS_OPTIONS = [
  { value: "", label: "Not recorded" },
  { value: "tpo", label: "The Property Ombudsman" },
  { value: "property_redress", label: "Property Redress" },
  { value: "other", label: "Another scheme" },
];
export const CMP_STATE_OPTIONS = [
  { value: "not_recorded", label: "Not recorded" },
  { value: "member", label: "We are a member of a scheme" },
  { value: "no_client_money", label: "We do not hold client money" },
];
export const CMP_SCHEME_OPTIONS = [
  { value: "", label: "Choose a scheme" },
  { value: "client_money_protect", label: "Client Money Protect" },
  { value: "money_shield", label: "Money Shield" },
  { value: "propertymark", label: "Propertymark" },
  { value: "rics", label: "RICS" },
  { value: "safeagent", label: "Safeagent" },
  { value: "ukala", label: "UKALA" },
  { value: "other", label: "Another scheme" },
];
/** The words for a stored value; "Not recorded" for none (settings, operator and public pages). */
export const optionLabel = (options: { value: string; label: string }[], value: string | null | undefined) =>
  options.find((o) => o.value === (value ?? ""))?.label ?? "Not recorded";

const length = (value: string, min: number, max: number) => value.trim().length >= min && value.trim().length <= max;

/** The checks that need no server: what is required, the two lengths and the scheme that goes with
 * "member". Everything else (characters, postcode, phone, link) is the API's answer, shown per field. */
export function validateAgency(v: AgencyValues, { terms }: { terms: boolean | null }): FieldErrors {
  const errors: FieldErrors = {};
  if (!v.name.trim()) errors.name = "Enter your agency's name";
  else if (!length(v.name, 2, 120)) errors.name = "Use between 2 and 120 characters";
  if (!v.public_label.trim()) errors.public_label = "Enter the name shown on listings";
  else if (!length(v.public_label, 2, 80)) errors.public_label = "Use between 2 and 80 characters";
  if (!v.contact_email.trim()) errors.contact_email = "Enter a contact email";
  if (!v.contact_phone.trim()) errors.contact_phone = "Enter a contact phone number";
  if (!v.office_postcode.trim()) errors.office_postcode = "Enter your office postcode";
  if (v.cmp_state === "member" && !v.cmp_scheme) errors.cmp_scheme = "Choose a scheme";
  if (terms === false) errors.accept_terms = "You must agree to the terms to continue";
  return errors;
}

const orNull = (value: string) => value.trim() || null;

export function agencyBody(v: AgencyValues): AgencyBody {
  return {
    name: v.name.trim(),
    public_label: v.public_label.trim(),
    contact_email: v.contact_email.trim(),
    contact_phone: v.contact_phone.trim(),
    office_postcode: v.office_postcode.trim(),
    office_address: orNull(v.office_address),
    redress_scheme: orNull(v.redress_scheme),
    redress_number: orNull(v.redress_number),
    cmp_state: v.cmp_state,
    cmp_scheme: v.cmp_state === "member" ? orNull(v.cmp_scheme) : null,
    cmp_number: v.cmp_state === "member" ? orNull(v.cmp_number) : null,
    fees_url: orNull(v.fees_url),
  } as AgencyBody;
}

/** The API's per-field messages without the validator's "Value error, " prefix. */
export function cleanFieldErrors(error: unknown): FieldErrors {
  return Object.fromEntries(Object.entries(fieldErrors(error)).map(([key, msg]) => [key, msg.replace(/^Value error, /, "")]));
}
```

(`terms: null` means "this form has no terms box", used by Agency settings.)

Create `src/pages/agency/AgencyFields.tsx`:

```tsx
import type { FieldErrors } from "@/api/errors";
import { Card, SelectField, TextField } from "@/ui";
import { CMP_SCHEME_OPTIONS, CMP_STATE_OPTIONS, REDRESS_OPTIONS, type AgencyValues } from "./agencyForm";

export const STATED_INTRO =
  "You can add these now or later. They are shown on your adverts as stated by you. Agencies that leave them empty usually wait longer for review.";

/** The agency's fields, shared by Start an agency and Agency settings (spec 9.2, 9.6). */
export function AgencyFields({ values, errors, onChange }: { values: AgencyValues; errors: FieldErrors; onChange: (key: keyof AgencyValues, value: string) => void }) {
  const text = (key: keyof AgencyValues, label: string, extra: { hint?: string; required?: boolean; maxLength?: number; type?: string; autoComplete?: string } = {}) => (
    <TextField label={label} name={key} value={values[key]} onChange={(v) => onChange(key, v)} error={errors[key]} {...extra} />
  );
  return (
    <>
      <Card>
        <div className="space-y-3">
          {text("name", "Agency name", { hint: "The name your team, landlords and tenants will see.", required: true, maxLength: 120 })}
          {text("public_label", "Name shown on listings", {
            hint: "The name the public sees on your adverts. We look at it before your first listing goes live.",
            required: true,
            maxLength: 80,
          })}
          {text("contact_email", "Contact email", { required: true, type: "email", autoComplete: "email" })}
          {text("contact_phone", "Contact phone", { required: true, type: "tel", autoComplete: "tel" })}
          {text("office_postcode", "Office postcode", { required: true, autoComplete: "postal-code" })}
          {text("office_address", "Office address (optional)", { maxLength: 200 })}
        </div>
      </Card>
      <Card title="Details shown on your listings">
        <fieldset className="space-y-3">
          <legend className="sr-only">Details shown on your listings</legend>
          <p className="text-sm text-body">{STATED_INTRO}</p>
          <SelectField label="Redress scheme" name="redress_scheme" value={values.redress_scheme} onChange={(v) => onChange("redress_scheme", v)} options={REDRESS_OPTIONS} error={errors.redress_scheme} />
          {values.redress_scheme && text("redress_number", "Membership number", { maxLength: 40 })}
          <SelectField label="Client money protection" name="cmp_state" value={values.cmp_state} onChange={(v) => onChange("cmp_state", v)} options={CMP_STATE_OPTIONS} error={errors.cmp_state} />
          {values.cmp_state === "member" && (
            <>
              <SelectField label="Scheme" name="cmp_scheme" value={values.cmp_scheme} onChange={(v) => onChange("cmp_scheme", v)} options={CMP_SCHEME_OPTIONS} error={errors.cmp_scheme} required />
              {text("cmp_number", "Client money scheme membership number", { maxLength: 40 })}
            </>
          )}
          {text("fees_url", "Link to your fees", { hint: "The page on your website that lists your fees.", type: "url" })}
        </fieldset>
      </Card>
    </>
  );
}
```

(The second **Membership number** is labelled "Client money scheme membership number" so that the two fields have different accessible names; spec 9.2 is amended to match in the self-review commit.)

- [ ] **Step 4: Write the pages and wire the routes**

Create `src/pages/agency/StartAgency.tsx`. It follows `src/pages/workspaces/StartWorkspace.tsx` line for line (focus on the heading, `useFocusFirstError`, client errors merged over server errors, `noValidate`), with these differences:

```tsx
import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import { unwrap, type FieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { Button, FormError, useFocusFirstError, useToast } from "@/ui";
import { AgencyFields } from "./AgencyFields";
import { agencyBody, cleanFieldErrors, EMPTY_AGENCY, validateAgency, type AgencyValues } from "./agencyForm";

export function StartAgency() {
  const { switchMembership } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const formRef = useRef<HTMLFormElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [values, setValues] = useState<AgencyValues>(EMPTY_AGENCY);
  const [terms, setTerms] = useState(false);
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);
  useEffect(() => heading.current?.focus(), []);

  const create = useMutation({
    mutationFn: async () => {
      const body = { ...agencyBody(values), accept_terms: true as const };
      const created = unwrap(await api.POST("/api/v1/agencies", { body }));
      await switchMembership(created.membership_id);
    },
    onSuccess: () => {
      toast.show("Your agency is ready");
      navigate("/home", { replace: true });
    },
    onError: () => setAttempt((a) => a + 1),
  });

  const errors: FieldErrors = { ...cleanFieldErrors(create.error), ...clientErrors };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (create.isPending) return;
    const found = validateAgency(values, { terms });
    setClientErrors(found);
    if (Object.keys(found).length > 0) return setAttempt((a) => a + 1);
    create.mutate();
  };

  return (
    <div className="mx-auto max-w-xl space-y-4 p-6">
      <h1 ref={heading} tabIndex={-1} className="text-2xl font-bold text-navy outline-none">Set up your letting agency</h1>
      <p className="text-sm text-body">This takes about two minutes. You will be the admin and can invite your team straight away.</p>
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-4">
        <AgencyFields values={values} errors={errors} onChange={(key, v) => setValues((prev) => ({ ...prev, [key]: v }))} />
        <div>
          <label className="flex items-start gap-3 text-sm text-navy">
            <input type="checkbox" name="accept_terms" className="mt-1 h-5 w-5" checked={terms} onChange={(e) => setTerms(e.target.checked)} aria-describedby={errors.accept_terms ? "accept_terms-error" : undefined} aria-invalid={Boolean(errors.accept_terms)} />
            <span>
              I agree to the <a href="/terms" target="_blank" rel="noreferrer" className="font-semibold text-primary underline">terms of use</a>
            </span>
          </label>
          {errors.accept_terms && <p id="accept_terms-error" className="mt-1 text-sm text-red-700">{errors.accept_terms}</p>}
        </div>
        <FormError error={Object.keys(cleanFieldErrors(create.error)).length ? null : create.error} fallback="Could not create your agency. Please try again." />
        <Button type="submit" className="w-full" loading={create.isPending}>Create agency</Button>
      </form>
    </div>
  );
}
```

The 409 `agency-limit` and the 429 answers carry their sentence in `detail`, which `FormError` shows. (**Confirm** the class names the existing `Field.tsx` uses for an error line and reuse them for the terms box.)

Create `src/pages/agency/PendingInvites.tsx`:

```tsx
import { useMutation } from "@tanstack/react-query";
import { api, type PendingInvite } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { ROLE_LABELS } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { Button, useToast } from "@/ui";

export const inviteLine = (i: PendingInvite) =>
  `${i.agency_kind === "self_managed" ? "A private landlord" : i.agency_name} - ${ROLE_LABELS[i.role] ?? i.role}, invited ${formatDate(i.invited_at)}`;

/** Accept every pending invite, then reload who the person is. Returns the mutation for callers. */
export function useAcceptInvites(onAccepted?: () => void) {
  const { refresh } = useAuth();
  const toast = useToast();
  return useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/auth/me/invites/accept")),
    onSuccess: async () => {
      await refresh();
      onAccepted?.();
    },
    onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not accept the invite", "error"),
  });
}

/** "You have been invited" (spec 9.1, 9.7). Renders nothing when there are no invites. */
export function PendingInvites() {
  const { me } = useAuth();
  const accept = useAcceptInvites();
  const invites = me?.pending_invites ?? [];
  if (invites.length === 0) return null;
  return (
    <section aria-labelledby="pending-invites" className="rounded-card border border-primary/30 bg-primary-soft p-4">
      <h2 id="pending-invites" className="text-base font-semibold text-navy">You have been invited</h2>
      <ul className="mt-1 space-y-0.5 text-sm text-body">
        {invites.map((i) => (
          <li key={i.membership_id}>{inviteLine(i)}</li>
        ))}
      </ul>
      <Button className="mt-3" loading={accept.isPending} onClick={() => accept.mutate()}>Accept</Button>
    </section>
  );
}
```

(**Confirm** that `useAuth()` exposes `refresh` as `Home.tsx` uses it, and that after it the app opens the new membership: B-6 makes `/auth/me` activate the session's membership when the person had none. If `/me` still reports no active membership, call `switchMembership` with the first membership id after `refresh`.)

Create `src/pages/agency/Join.tsx`:

```tsx
import { useEffect, useRef } from "react";
import { Link, Navigate } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { Spinner } from "@/ui";
import { useAcceptInvites } from "./PendingInvites";

/** The link in the platform's invite email (spec 9.9, D21). */
export function Join() {
  const { me } = useAuth();
  const accept = useAcceptInvites();
  const started = useRef(false);
  const waiting = (me?.pending_invites ?? []).length > 0;
  useEffect(() => {
    if (waiting && !started.current) {
      started.current = true; // once, also when React mounts the page twice in development
      accept.mutate();
    }
  }, [waiting, accept]);
  if (accept.isSuccess) return <Navigate to="/home" replace />;
  if (waiting || accept.isPending) return <Spinner />;
  return (
    <div className="mx-auto max-w-md space-y-3 p-6">
      <h1 className="text-2xl font-bold text-navy">Nothing to accept</h1>
      <p className="text-sm text-body">This invite has already been used, has expired or was cancelled. Ask the person who invited you to send it again.</p>
      <Link to="/" className="font-semibold text-primary underline">Go to Home</Link>
    </div>
  );
}
```

**Edit `src/pages/AccessChanged.tsx`.** Import `PendingInvites`. Render `<PendingInvites />` directly under the `<h1>`. In the `EmptyState` of the no-memberships branch replace the `text` with `"If a letting agent or landlord invited you, use the email address they invited. You can also start your own workspace."` and put this button first in the `action` column:

```tsx
              <Button className="w-full" onClick={() => navigate("/start-agency")}>
                Set up a letting agency
              </Button>
```

and change "Manage my own properties" to `variant="secondary"`.

**Edit `src/routes.tsx`.** Import `StartAgency`, `Join` and `loginRedirect`, and add:

```tsx
/** Signed out on a page that needs sign-in: go to sign-in and come back to the same page. */
function SignInFirst({ to }: { to: string }) {
  useEffect(() => loginRedirect.go(to), [to]);
  return <Spinner />;
}
```

Routes: in the signed-out branch, before `path="*"`, add `<Route path="/start-agency" element={<SignInFirst to="/start-agency" />} />` and `<Route path="/join" element={<SignInFirst to="/join" />} />`. In the no-membership branch add `<Route path="/start-agency" element={<StartAgency />} />` and `<Route path="/join" element={<Join />} />` next to `/start-workspace`. In the signed-in branch add the same two routes inside the `AppLayout` group next to `/start-workspace`.

- [ ] **Step 5: Run the tests and the gate**

Run: `npx vitest run src/pages/agency src/pages/workspaces src/pages/my-applications.test.tsx src/auth`, then the frontend gate.
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add frontend/src
git commit -m "feat(onboarding-ui): start an agency, pending invites and the join link" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task F-3: Home notices and Get started

**Files:**

- Create: `src/pages/agency/AdvertisingNotice.tsx`, `src/pages/agency/GetStarted.tsx`, `src/pages/agency/get-started.test.tsx`
- Modify: `src/pages/agency/queries.ts`, `src/pages/Home.tsx`, `src/routes.tsx`, `src/layout/nav.ts`

**Interfaces:**

- Consumes: `GET /api/v1/workspaces/current/getting-started`, `POST .../getting-started/dismiss`, `POST /api/v1/workspaces/current/advertising-review`, `useWorkspace`, `activeMembership.advertising_status`.
- Produces: `useGettingStarted()`, `useDismissGettingStarted()`, `useAskForReview()`; `<AdvertisingNotice />` (also used on the Listings pages in F-6); `<GetStartedCard />` and the page `<GetStartedPage />` at `/get-started`; the menu item **Get started** for holders of `workspace.manage`.

- [ ] **Step 1: Write the failing tests**

Create `src/pages/agency/get-started.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { gettingStarted, meFixture, workspaceFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function admin(advertising_status: string, role: "agency_admin" | "owner_landlord" | "agency_staff" = "agency_admin") {
  const me = meFixture(role);
  me.memberships[0] = { ...me.memberships[0], advertising_status };
  return me;
}

test("a new agency sees that it is waiting and what is left to set up", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(admin("waiting"))),
    http.get("*/api/v1/workspaces/current/getting-started", () => HttpResponse.json(gettingStarted(["property"]))),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const notice = await screen.findByRole("region", { name: "Advertising" });
  expect(notice).toHaveTextContent(
    "Waiting for review. Your agency can be used now. Listings can be published once we have looked at your agency. We will email you.",
  );
  expect(await within(notice).findByRole("link", { name: "Complete your agency details" })).toHaveAttribute("href", "/settings/agency");
  const card = (await screen.findByRole("heading", { name: "Get started" })).closest("section")!;
  expect(within(card).getByText("1 of 6 done")).toBeInTheDocument();
  expect(within(card).getByRole("link", { name: "Invite your team" })).toHaveAttribute("href", "/people?tab=team");
  expect(within(card).getByRole("link", { name: "Add a landlord" })).toHaveAttribute("href", "/people?tab=landlords");
  expect(within(card).getByRole("link", { name: "Create a tenancy and invite the tenant" })).toHaveAttribute("href", "/tenancies");
  expect(within(card).getByText("Add a property")).toBeInTheDocument();
  expect(within(card).getByText("Done")).toBeInTheDocument();
});

test("the list can be hidden and is still under Get started in the menu", async () => {
  let dismissed = false;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(admin("approved"))),
    http.get("*/api/v1/workspaces/current/getting-started", () => HttpResponse.json(gettingStarted([], dismissed))),
    http.post("*/api/v1/workspaces/current/getting-started/dismiss", () => {
      dismissed = true;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  await userEvent.click(await screen.findByRole("button", { name: "Hide this" }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText("You can always find this list under Get started in the menu.")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Hide this" }));
  await vi.waitFor(() => expect(screen.queryByRole("heading", { name: "Get started" })).toBeNull());
  await userEvent.click(screen.getAllByRole("link", { name: "Get started" })[0]);
  expect(await screen.findByRole("heading", { name: "Get started", level: 1 })).toBeInTheDocument();
  expect(screen.getByText("Each step is ticked when it is really done.")).toBeInTheDocument();
});

test("a refused agency reads the reason and can ask for another review", async () => {
  let asked = false;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(admin(asked ? "waiting" : "refused"))),
    http.get("*/api/v1/workspaces/current", () =>
      HttpResponse.json(workspaceFixture({ advertising_status: "refused", details: { ...workspaceFixture().details!, advertising_note: "Add your redress scheme" } })),
    ),
    http.post("*/api/v1/workspaces/current/advertising-review", () => {
      asked = true;
      return HttpResponse.json(workspaceFixture({ advertising_status: "waiting" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const notice = await screen.findByRole("region", { name: "Advertising" });
  expect(notice).toHaveTextContent("Your agency cannot advertise yet.");
  expect(await within(notice).findByText("Reason: Add your redress scheme")).toBeInTheDocument();
  expect(within(notice).getByRole("link", { name: "Open agency settings" })).toHaveAttribute("href", "/settings/agency");
  await userEvent.click(within(notice).getByRole("button", { name: "Ask for another review" }));
  expect(await screen.findByText(/^Waiting for review\./)).toBeInTheDocument();
});

test("an owner whose listing name is being looked at is told so; staff and approved agencies see nothing", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(admin("waiting", "owner_landlord"))));
  const first = renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByRole("region", { name: "Advertising" })).toHaveTextContent(
    "Waiting for review. The name shown on your listings is being looked at. Your listings are off the public site until then.",
  );
  first.unmount();
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(admin("waiting", "agency_staff"))));
  renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByRole("heading", { name: /Emma/ })).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Advertising" })).toBeNull();
  expect(screen.queryByRole("heading", { name: "Get started" })).toBeNull();
});
```

- [ ] **Step 2: Run them and see them fail**

Run: `npx vitest run src/pages/agency/get-started.test.tsx`
Expected: FAIL (no notice, no card, no route).

- [ ] **Step 3: Write the code**

**Append to `src/pages/agency/queries.ts`** (add `useMutation`, `useQueryClient` and `ME_KEY` from `@/auth/AuthProvider` to the imports):

```ts
export const GETTING_STARTED_KEY = ["getting-started"] as const;

export function useGettingStarted(enabled = true) {
  return useQuery({
    queryKey: GETTING_STARTED_KEY,
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/workspaces/current/getting-started")),
  });
}

export function useDismissGettingStarted() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/workspaces/current/getting-started/dismiss")),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: GETTING_STARTED_KEY }),
  });
}

/** Ask for another look after a refusal. The state lives on the membership in /me, so that reloads too. */
export function useAskForReview() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/workspaces/current/advertising-review")),
    onSuccess: async (workspace) => {
      queryClient.setQueryData(WORKSPACE_KEY, workspace);
      await queryClient.invalidateQueries({ queryKey: ME_KEY });
    },
  });
}
```

**Create `src/pages/agency/AdvertisingNotice.tsx`:**

```tsx
import { Link } from "react-router-dom";
import { ApiError } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { Button, useToast } from "@/ui";
import { useAskForReview, useGettingStarted, useWorkspace } from "./queries";

const LINK = "font-semibold text-primary underline";

/** Why the workspace's listings are not public yet (spec 9.3, 9.8). Only for people who manage it. */
export function AdvertisingNotice() {
  const { activeMembership, can } = useAuth();
  const selfManaged = useSelfManaged();
  const toast = useToast();
  const state = activeMembership?.advertising_status;
  const manages = can("workspace.manage");
  const show = manages && (state === "waiting" || state === "refused");
  const workspace = useWorkspace(show && state === "refused");
  const steps = useGettingStarted(show && state === "waiting" && !selfManaged);
  const ask = useAskForReview();
  if (!show) return null;
  const detailsLeft = steps.data?.steps.some((s) => s.key === "details" && !s.done) ?? false;
  const settings = selfManaged ? "Open workspace settings" : "Open agency settings";
  return (
    <section aria-label="Advertising" className="rounded-card border border-amber-200 bg-amber-50 p-4 text-sm text-navy">
      {state === "refused" ? (
        <>
          <p>
            <strong>{selfManaged ? "Your listings cannot be advertised yet." : "Your agency cannot advertise yet."}</strong>
          </p>
          {workspace.data?.details?.advertising_note && <p className="mt-1">Reason: {workspace.data.details.advertising_note}</p>}
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <Link to="/settings/agency" className={LINK}>{settings}</Link>
            <Button
              variant="secondary"
              loading={ask.isPending}
              onClick={() => ask.mutate(undefined, { onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not ask for a review", "error") })}
            >
              Ask for another review
            </Button>
          </div>
        </>
      ) : selfManaged ? (
        <p>
          <strong>Waiting for review.</strong> The name shown on your listings is being looked at. Your listings are off the public site until then.
        </p>
      ) : (
        <>
          <p>
            <strong>Waiting for review.</strong> Your agency can be used now. Listings can be published once we have looked at your agency. We will email you.
          </p>
          {detailsLeft && (
            <p className="mt-2">
              <Link to="/settings/agency" className={LINK}>Complete your agency details</Link>
            </p>
          )}
        </>
      )}
    </section>
  );
}
```

(The refused heading for a self-managed workspace, "Your listings cannot be advertised yet.", is added to spec 9.3 in the self-review commit: owners never read the word "agency".)

**Create `src/pages/agency/GetStarted.tsx`:**

```tsx
import { useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { Button, Dialog, LoadError, PageHeader, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { useDismissGettingStarted, useGettingStarted } from "./queries";

export const STEPS: Record<string, { label: string; to: string }> = {
  details: { label: "Complete your agency details", to: "/settings/agency" },
  team: { label: "Invite your team", to: "/people?tab=team" },
  landlord: { label: "Add a landlord", to: "/people?tab=landlords" },
  property: { label: "Add a property", to: "/properties/new" },
  tenancy: { label: "Create a tenancy and invite the tenant", to: "/tenancies" },
  listing: { label: "Publish a listing", to: "/listings" },
};

type Step = { key: string; done: boolean };

function StepList({ steps }: { steps: Step[] }) {
  return (
    <ul className="mt-2 space-y-2 text-sm">
      {steps.map((s) => (
        <li key={s.key} className="flex items-center gap-2">
          <span aria-hidden="true" className={`flex h-5 w-5 items-center justify-center rounded-full border text-xs ${s.done ? "border-success bg-green-50 text-success" : "border-line"}`}>
            {s.done ? "\u2713" : ""}
          </span>
          {s.done ? (
            <span className="text-body">
              {STEPS[s.key]?.label ?? s.key} <span className="font-semibold text-success">Done</span>
            </span>
          ) : (
            <Link to={STEPS[s.key]?.to ?? "/home"} className="font-semibold text-primary underline">{STEPS[s.key]?.label ?? s.key}</Link>
          )}
        </li>
      ))}
    </ul>
  );
}

const doneCount = (steps: Step[]) => steps.filter((s) => s.done).length;

/** The card on Home: hidden once dismissed or finished (spec 9.3). */
export function GetStartedCard() {
  const { can } = useAuth();
  const list = useGettingStarted(can("workspace.manage"));
  const dismiss = useDismissGettingStarted();
  const [confirming, setConfirming] = useState(false);
  const steps = list.data?.steps ?? [];
  if (!list.data || list.data.dismissed || steps.length === 0 || doneCount(steps) === steps.length) return null;
  return (
    <section aria-labelledby="get-started" className="rounded-card border border-line bg-white p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 id="get-started" className="text-base font-semibold text-navy">Get started</h2>
          <p className="text-sm text-body">{`${doneCount(steps)} of ${steps.length} done`}</p>
        </div>
        <Button variant="ghost" onClick={() => setConfirming(true)}>Hide this</Button>
      </div>
      <StepList steps={steps} />
      <Dialog
        open={confirming}
        title="Hide this list?"
        onClose={() => setConfirming(false)}
        actions={
          <>
            <Button variant="secondary" onClick={() => setConfirming(false)}>Keep it</Button>
            <Button loading={dismiss.isPending} onClick={() => dismiss.mutate(undefined, { onSettled: () => setConfirming(false) })}>Hide this</Button>
          </>
        }
      >
        <p className="text-sm text-body">You can always find this list under Get started in the menu.</p>
      </Dialog>
    </section>
  );
}

/** The same list as a page, always there (spec 9.3). */
export function GetStartedPage() {
  const { can } = useAuth();
  const allowed = can("workspace.manage");
  const list = useGettingStarted(allowed);
  if (!allowed) return <Forbidden />;
  const steps = list.data?.steps ?? [];
  return (
    <div className="space-y-4">
      <PageHeader title="Get started" subtitle="Each step is ticked when it is really done." />
      {list.isPending ? <Spinner /> : list.error ? <LoadError error={list.error} thing="this list" onRetry={() => list.refetch()} /> : (
        <section className="rounded-card border border-line bg-white p-4">
          <p className="text-sm text-body">{doneCount(steps) === steps.length ? "Everything is set up." : `${doneCount(steps)} of ${steps.length} done`}</p>
          <StepList steps={steps} />
        </section>
      )}
    </div>
  );
}
```

(The dialog title "Hide this list?" and its second button "Keep it" are added to spec 9.3 in the self-review commit.)

**Edit `src/pages/Home.tsx`.** Import `AdvertisingNotice` and `GetStartedCard` and render both directly under `<NewAccessNotice />`, in that order. In the "What you can do now" card replace the last sentence of the agency branch, "Agency admins can invite their team, landlords and tenants.", with "Agency admins invite the team and landlords under People."

**Edit `src/routes.tsx`.** Import `GetStartedPage`; add `<Route path="/get-started" element={<GetStartedPage />} />` inside the `AppLayout` group.

**Edit `src/layout/nav.ts`.** In `SIDEBAR.agency` and `SIDEBAR.owner`, directly above the `Profile` item, add `{ label: "Get started", to: "/get-started", icon: "clip", permission: "workspace.manage" },`.

- [ ] **Step 4: Run the tests and the gate**

Run: `npx vitest run src/pages/agency src/layout src/pages/owner.test.tsx`, then the frontend gate.
Expected: all pass. A menu test that lists the exact sidebar items gains "Get started" for the admin and the owner.

- [ ] **Step 5: Commit**

```bash
git add frontend/src
git commit -m "feat(onboarding-ui): advertising notices and the Get started list" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task F-4: People - tabs, list, search, filter, row actions and the invite dialog

**Files:**

- Create: `src/pages/people/queries.ts`, `src/pages/people/PeoplePage.tsx`, `src/pages/people/PeopleRow.tsx`, `src/pages/people/InviteDialog.tsx`, `src/pages/people/PeopleDialogs.tsx`, `src/pages/people/people-page.test.tsx`
- Delete: `src/pages/Team.tsx`, `src/pages/InviteDialog.tsx`, `src/pages/team.test.tsx`
- Modify: `src/routes.tsx`, `src/layout/nav.ts`, `src/layout/layout.test.tsx`, `src/pages/owner.test.tsx`, `src/pages/Profile.tsx` (the Team link only; the rest of Profile is F-5)

**Interfaces:**

- Consumes: `GET /api/v1/people?group=&q=&state=&page=`, `POST /api/v1/members/invite` (`send_invite`), `POST /api/v1/members/{id}/resend-invite`, `POST /api/v1/members/resend-pending`, `DELETE /api/v1/members/{id}`, `POST /api/v1/members/{id}/restore`, `POST /api/v1/members/{id}/role`; `labels.ts`.
- Produces: `usePeople(group, q, state, page)` with key `["people", group, q, state, page]`; `usePeopleActions()` (one mutation per action, each invalidating `["people"]` and `["person"]`); `rowActions(row, group, can, selfManaged)`; `<PeopleRowActions />` (reused by the person page in F-5); the page at `/people`; `/team` redirects to `/people?tab=team`.

**Who sees what (D27, mirrored from the API; the API is the authority):**

| Tab | Opens for | Invite button | Row actions |
|---|---|---|---|
| Team | `staff.view` | `staff.invite` (never in a self-managed workspace: the tab is not shown there) | Resend and cancel: `staff.invite`; remove and restore: `staff.remove`; make admin or staff: both |
| Landlords | `people.view` | `people.manage`, not in a self-managed workspace | `people.manage` |
| Tenants | `people.view` | never | `people.manage` |

- [ ] **Step 1: Write the failing tests**

Create `src/pages/people/people-page.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, peoplePage, peopleRow } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { rowActions } from "./PeopleRow";

const EMMA = peopleRow({ membership_id: "m-emma", user_id: "u1", full_name: "Emma Carter", email: "emma.carter@example.test", role: "agency_admin", is_you: true });
const SAM = peopleRow();
const INVITED = peopleRow({ membership_id: "m-ivy", user_id: "u-ivy", full_name: "Ivy Invited", email: "ivy@example.test", state: "invited", invited_at: "2026-12-20T10:00:00Z", invite_expires_at: "2026-12-27T10:00:00Z", since: "2026-12-20T10:00:00Z" });
const GONE = peopleRow({ membership_id: "m-gone", user_id: "u-gone", full_name: "Gone Person", email: "gone@example.test", state: "removed" });
const QUIET = peopleRow({ membership_id: "m-lara", user_id: "u-lara", full_name: "Lara Landlord", email: "lara@example.test", role: "landlord", state: "not_invited", properties: 2 });

/** Serves the people list from `rows`, remembers each query, and answers the given mutation. */
function peopleApi(rows: ReturnType<typeof peopleRow>[], role: "agency_admin" | "agency_staff" | "owner_landlord" = "agency_admin") {
  const seen: Record<string, string>[] = [];
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/people", ({ request }) => {
      const query = Object.fromEntries(new URL(request.url).searchParams);
      seen.push(query);
      const shown = rows.filter((r) => (query.state ? r.state === query.state : r.state !== "removed"));
      return HttpResponse.json(peoplePage(shown));
    }),
  );
  return seen;
}

test("rowActions follows the state, the tab and the permissions", () => {
  const admin = (p: string) => ["staff.invite", "staff.remove", "people.manage"].includes(p);
  const staff = (p: string) => p === "people.manage";
  expect(rowActions(SAM, "team", admin, false)).toEqual(["remove", "make_admin"]);
  expect(rowActions({ ...SAM, role: "agency_admin" }, "team", admin, false)).toEqual(["remove", "make_staff"]);
  expect(rowActions(EMMA, "team", admin, false)).toEqual([]); // your own row: use Leave on Profile
  expect(rowActions(INVITED, "team", admin, false)).toEqual(["resend", "cancel"]);
  expect(rowActions(GONE, "team", admin, false)).toEqual(["restore"]);
  expect(rowActions(QUIET, "landlords", admin, false)).toEqual(["send", "remove_record"]);
  expect(rowActions(SAM, "team", staff, false)).toEqual([]);
  expect(rowActions({ ...SAM, role: "applicant" }, "tenants", admin, false)).toEqual([]);
  expect(rowActions(QUIET, "landlords", staff, false)).toEqual(["send", "remove_record"]);
});

test("the team tab lists people with their state in words and their dates", async () => {
  const seen = peopleApi([EMMA, SAM, INVITED, GONE]);
  renderWithProviders(<AppRoutes />, { route: "/people" });
  expect(await screen.findByRole("heading", { name: "People", level: 1 })).toBeInTheDocument();
  expect(screen.getByText("Everyone with access to Prime Property Management")).toBeInTheDocument();
  const emma = (await screen.findByRole("link", { name: "Emma Carter" })).closest("li")!;
  expect(within(emma).getByText("You")).toBeInTheDocument();
  expect(within(emma).getByText("Agency admin")).toBeInTheDocument();
  expect(within(emma).getByText("Active")).toBeInTheDocument();
  const ivy = screen.getByRole("link", { name: "Ivy Invited" }).closest("li")!;
  expect(within(ivy).getByText("Invited")).toBeInTheDocument();
  expect(within(ivy).getByText("Invited 20 Dec 2026 - expires 27 Dec 2026")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Gone Person" })).toBeNull();
  expect(seen[0]).toEqual({ group: "team", page: "1" });
  expect(screen.getByRole("link", { name: "Team" })).toHaveAttribute("aria-current", "page");
  expect(screen.getByRole("button", { name: "Resend all pending (1)" })).toBeInTheDocument();
});

test("search waits for two letters, and the state filter is sent to the API", async () => {
  const seen = peopleApi([EMMA, SAM, GONE]);
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  await screen.findByRole("link", { name: "Sam Staff" });
  await userEvent.type(screen.getByRole("searchbox", { name: "Search by name or email" }), "sa");
  await vi.waitFor(() => expect(seen.at(-1)).toEqual({ group: "team", q: "sa", page: "1" }));
  expect(seen.some((q) => q.q === "s")).toBe(false);
  await userEvent.selectOptions(screen.getByLabelText("State"), "Access removed");
  expect(await screen.findByRole("link", { name: "Gone Person" })).toBeInTheDocument();
  expect(seen.at(-1)).toMatchObject({ state: "removed" });
});

test("the tabs explain where landlords and tenants come from", async () => {
  peopleApi([]);
  const first = renderWithProviders(<AppRoutes />, { route: "/people?tab=tenants" });
  expect(await screen.findByText("Tenants are invited when their tenancy is made active.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Go to tenancies" })).toHaveAttribute("href", "/tenancies");
  expect(await screen.findByText("No tenants yet")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Invite" })).toBeNull();
  first.unmount();
  renderWithProviders(<AppRoutes />, { route: "/people?tab=landlords" });
  expect(await screen.findByText("No landlords yet")).toBeInTheDocument();
  expect(screen.getByText("Add the landlords whose properties you manage.")).toBeInTheDocument();
});

test("inviting a landlord without sending adds them to the records", async () => {
  peopleApi([]);
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/members/invite", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json({ membership_id: "m-lara", user_id: "u-lara", email: "lara@example.test", full_name: "Lara Landlord", role: "landlord", status: "pending", state: "not_invited", created_at: "2026-12-23T09:00:00Z" }, { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/people?tab=landlords" });
  await userEvent.click((await screen.findAllByRole("button", { name: "Invite" }))[0]);
  const dialog = await screen.findByRole("dialog", { name: "Invite someone" });
  expect(within(dialog).getByRole("radio", { name: /^Landlord/ })).toBeChecked();
  expect(within(dialog).getByText("Tenants are invited when their tenancy is made active.")).toBeInTheDocument();
  expect(within(dialog).getByText("The invite can be used for 7 days.")).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText(/^Full name/), "Lara Landlord");
  await userEvent.type(within(dialog).getByLabelText(/^Email/), "lara@example.test");
  await userEvent.click(within(dialog).getByRole("checkbox", { name: "Send the invite now" }));
  await userEvent.click(within(dialog).getByRole("button", { name: "Add landlord" }));
  expect(await screen.findByText("Lara Landlord added. They have not been invited.")).toBeInTheDocument();
  expect(body).toEqual({ full_name: "Lara Landlord", email: "lara@example.test", role: "landlord", send_invite: false });
});

test("staff can add landlords only, and see no team actions", async () => {
  peopleApi([EMMA, SAM], "agency_staff");
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  await screen.findByRole("link", { name: "Sam Staff" });
  expect(screen.queryByRole("button", { name: "Invite" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Remove access" })).toBeNull();
  await userEvent.click(screen.getByRole("link", { name: "Landlords" }));
  await userEvent.click((await screen.findAllByRole("button", { name: "Invite" }))[0]);
  const dialog = await screen.findByRole("dialog", { name: "Invite someone" });
  expect(within(dialog).queryByRole("radio", { name: /^Admin/ })).toBeNull();
  expect(within(dialog).getByRole("radio", { name: /^Landlord/ })).toBeChecked();
});

test("each row action asks first, sends its request and reports the result", async () => {
  peopleApi([EMMA, SAM, INVITED, GONE]);
  const calls: string[] = [];
  server.use(
    http.post("*/api/v1/members/:id/role", async ({ params, request }) => {
      calls.push(`role ${params.id} ${JSON.stringify(await request.json())}`);
      return HttpResponse.json({});
    }),
    http.delete("*/api/v1/members/:id", ({ params }) => {
      calls.push(`delete ${params.id}`);
      return new HttpResponse(null, { status: 204 });
    }),
    http.post("*/api/v1/members/:id/resend-invite", ({ params }) => {
      calls.push(`resend ${params.id}`);
      return HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "An invite was sent to this person in the last 10 minutes. Try again shortly." }, { status: 409 });
    }),
    http.post("*/api/v1/members/resend-pending", async ({ request }) => {
      calls.push(`resend-pending ${JSON.stringify(await request.json())}`);
      return HttpResponse.json({ sent: 3, skipped: 1, failed: 0 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/people?tab=team" });
  const sam = (await screen.findByRole("link", { name: "Sam Staff" })).closest("li")!;
  await userEvent.click(within(sam).getByRole("button", { name: "Make admin" }));
  let dialog = await screen.findByRole("dialog", { name: "Make Sam Staff an admin?" });
  expect(within(dialog).getByText("Admins can do everything, including inviting and removing team members.")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Make admin" }));
  await vi.waitFor(() => expect(calls).toContain('role m-sam {"role":"agency_admin"}'));

  await userEvent.click(within(sam).getByRole("button", { name: "Remove access" }));
  dialog = await screen.findByRole("dialog", { name: "Remove access?" });
  expect(within(dialog).getByText("Sam Staff will no longer be able to open Prime Property Management. Their records stay. You can restore their access later.")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Remove access" }));
  await vi.waitFor(() => expect(calls).toContain("delete m-sam"));

  const ivy = screen.getByRole("link", { name: "Ivy Invited" }).closest("li")!;
  await userEvent.click(within(ivy).getByRole("button", { name: "Resend invite" }));
  expect(await screen.findByText("An invite was sent to this person in the last 10 minutes. Try again shortly.")).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "Resend all pending (1)" }));
  dialog = await screen.findByRole("dialog", { name: "Resend all pending invites?" });
  expect(within(dialog).getByText("1 person will be sent a new invite. Earlier invites stop working.")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Resend all" }));
  expect(await screen.findByText("3 sent, 1 skipped because they were sent one in the last 10 minutes")).toBeInTheDocument();
  expect(calls).toContain('resend-pending {"group":"team"}');
});

test("the old Team address opens People, and an owner has no Team tab", async () => {
  peopleApi([EMMA]);
  const first = renderWithProviders(<AppRoutes />, { route: "/team" });
  expect(await screen.findByRole("heading", { name: "People", level: 1 })).toBeInTheDocument();
  first.unmount();
  peopleApi([], "owner_landlord");
  renderWithProviders(<AppRoutes />, { route: "/people" });
  expect(await screen.findByText("Add a joint landlord from the property's page.")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Team" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Invite" })).toBeNull();
});
```

(For one person the dialog reads "1 person will be sent a new invite."; spec 9.4 is amended to say so in the self-review commit. If the page header also shows the signed-in person's name as a link, scope the row lookups to `within(screen.getByRole("main"))`.)

Update `src/layout/layout.test.tsx` and `src/pages/owner.test.tsx`: the agency sidebar lists "People" where it listed "Team"; a tenant has no "People" link; the owner test "owners cannot open the Team page" becomes "the old Team address opens People for an owner" (heading "People"); `/team` leaves any list of pages that must answer "no access". Move what `team.test.tsx` covered that is still true (a tenant opening `/people` reads "You don't have access to this page") into the new test file as one more test, then delete `team.test.tsx`.

- [ ] **Step 2: Run them and see them fail**

Run: `npx vitest run src/pages/people/people-page.test.tsx`
Expected: FAIL (no `PeopleRow` module).

- [ ] **Step 3: Write the queries and the row**

Create `src/pages/people/queries.ts`:

```ts
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import type { PeopleGroup } from "./labels";

export const PEOPLE_KEY = "people";

export function usePeople(group: PeopleGroup, q: string, state: string, page: number, enabled = true) {
  return useQuery({
    queryKey: [PEOPLE_KEY, group, q, state, page],
    enabled,
    placeholderData: keepPreviousData,
    queryFn: async () =>
      unwrap(
        await api.GET("/api/v1/people", {
          params: { query: { group, page, ...(q ? { q } : {}), ...(state ? { state: state as never } : {}) } },
        }),
      ),
  });
}

/** Every write on a membership. Each one reloads the lists, the person pages and the Get started list. */
export function usePeopleActions() {
  const queryClient = useQueryClient();
  const reload = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: [PEOPLE_KEY] }),
      queryClient.invalidateQueries({ queryKey: ["person"] }),
      queryClient.invalidateQueries({ queryKey: ["getting-started"] }),
    ]);
  };
  const path = (membership_id: string) => ({ params: { path: { membership_id } } });
  return {
    invite: useMutation({
      mutationFn: async (body: { full_name: string; email: string; role: string; send_invite: boolean }) =>
        unwrap(await api.POST("/api/v1/members/invite", { body: body as never })),
      onSuccess: reload,
    }),
    resend: useMutation({
      mutationFn: async (id: string) => unwrap(await api.POST("/api/v1/members/{membership_id}/resend-invite", path(id))),
      onSuccess: reload,
    }),
    remove: useMutation({
      mutationFn: async (id: string) => unwrap(await api.DELETE("/api/v1/members/{membership_id}", path(id))),
      onSuccess: reload,
    }),
    restore: useMutation({
      mutationFn: async (id: string) => unwrap(await api.POST("/api/v1/members/{membership_id}/restore", path(id))),
      onSuccess: reload,
    }),
    changeRole: useMutation({
      mutationFn: async ({ id, role }: { id: string; role: "agency_admin" | "agency_staff" }) =>
        unwrap(await api.POST("/api/v1/members/{membership_id}/role", { ...path(id), body: { role } })),
      onSuccess: reload,
    }),
    resendPending: useMutation({
      mutationFn: async (group: PeopleGroup) => unwrap(await api.POST("/api/v1/members/resend-pending", { body: { group } })),
      onSuccess: reload,
    }),
  };
}
```

(`["person", userId]` is the person page's existing query key.)

Create `src/pages/people/PeopleRow.tsx`:

```tsx
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ROLE_LABELS } from "@/layout/nav";
import { Badge, Button } from "@/ui";
import { countLine, dateLine, STATE_LABELS, STATE_TONES, type PeopleGroup, type PeopleState } from "./labels";

export type RowAction = "send" | "resend" | "cancel" | "remove_record" | "remove" | "restore" | "make_admin" | "make_staff";
export type ActionTarget = { membership_id: string; full_name: string; role: string; state: string; is_you?: boolean };

export const ACTION_LABELS: Record<RowAction, string> = {
  send: "Send invite",
  resend: "Resend invite",
  cancel: "Cancel invite",
  remove_record: "Remove",
  remove: "Remove access",
  restore: "Restore access",
  make_admin: "Make admin",
  make_staff: "Make staff",
};

const TEAM = new Set(["agency_admin", "agency_staff"]);
const PEOPLE = new Set(["landlord", "tenant"]);

/** The actions a row offers (spec 9.4, D27). The API decides again on every request. Your own row
 * has none (use Leave on Profile), and nor has an applicant's or an owner's. */
export function rowActions(row: ActionTarget, group: PeopleGroup, can: (permission: string) => boolean, selfManaged: boolean): RowAction[] {
  if (row.is_you || !(TEAM.has(row.role) || PEOPLE.has(row.role))) return [];
  const team = TEAM.has(row.role);
  const invite = team ? can("staff.invite") : can("people.manage");
  const remove = team ? can("staff.remove") : can("people.manage");
  const out: RowAction[] = [];
  if (row.state === "not_invited") {
    if (invite) out.push("send");
    if (remove) out.push("remove_record");
  } else if (row.state === "invited" || row.state === "invite_expired") {
    if (invite) out.push("resend");
    if (remove) out.push("cancel");
  } else if (row.state === "active") {
    if (remove) out.push("remove");
    if (group === "team" && team && !selfManaged && can("staff.invite") && can("staff.remove")) {
      out.push(row.role === "agency_admin" ? "make_staff" : "make_admin");
    }
  } else if (row.state === "removed" && invite) {
    out.push("restore"); // restoring sends a new invite, so it needs the invite permission
  }
  return out;
}

const WIDE = "(min-width: 768px)";

/** True from the `md` breakpoint up (and where the browser cannot say, as in the tests). */
function useWide(): boolean {
  const query = useMemo(() => (typeof window.matchMedia === "function" ? window.matchMedia(WIDE) : null), []);
  const [wide, setWide] = useState(query ? query.matches : true);
  useEffect(() => {
    if (!query) return;
    const onChange = () => setWide(query.matches);
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, [query]);
  return wide;
}

/** The row's buttons: in a line on a wide screen, under an Actions menu on a small one. */
export function PeopleRowActions({ actions, onAction, busy }: { actions: RowAction[]; onAction: (action: RowAction) => void; busy?: boolean }) {
  const wide = useWide();
  if (actions.length === 0) return null;
  const buttons = actions.map((a) => (
    <Button key={a} variant="secondary" disabled={busy} onClick={() => onAction(a)}>{ACTION_LABELS[a]}</Button>
  ));
  if (wide) return <div className="flex flex-wrap gap-2">{buttons}</div>;
  return (
    <details>
      <summary className="inline-flex h-11 cursor-pointer items-center rounded-xl border border-line px-4 text-sm font-semibold text-navy">Actions</summary>
      <div className="mt-2 flex flex-col gap-2">{buttons}</div>
    </details>
  );
}

type Row = ActionTarget & { user_id: string; email: string; invited_at?: string | null; invite_expires_at?: string | null; since: string; properties: number; tenancies: number };

export function PeopleRow({ row, group, actions, onAction, busy }: { row: Row; group: PeopleGroup; actions: RowAction[]; onAction: (action: RowAction) => void; busy?: boolean }) {
  const state = row.state as PeopleState;
  const counts = countLine(group, row);
  return (
    <li className="flex flex-col gap-3 py-3 md:flex-row md:items-center md:justify-between">
      <div className="min-w-0">
        <p className="flex flex-wrap items-center gap-2">
          <Link to={`/people/${row.user_id}`} className="truncate font-semibold text-navy underline">{row.full_name || "Name removed"}</Link>
          {row.is_you && <Badge tone="blue">You</Badge>}
          <Badge tone={STATE_TONES[state] ?? "gray"}>{STATE_LABELS[state] ?? row.state}</Badge>
        </p>
        <p className="truncate text-sm text-body">{row.email}</p>
        <p className="text-sm text-body">{ROLE_LABELS[row.role] ?? row.role}</p>
        <p className="text-sm text-body">{[dateLine(row), counts].filter(Boolean).join(" - ")}</p>
      </div>
      <PeopleRowActions actions={actions} onAction={onAction} busy={busy} />
    </li>
  );
}
```

(One copy of the buttons is rendered, so a row has each button once. The test environment has no `matchMedia`, so the tests see the wide layout; the small-screen menu is checked by hand in V-1.)

- [ ] **Step 4: Write the dialogs**

Create `src/pages/people/PeopleDialogs.tsx`. One confirm dialog driven by a table, so each wording is in one place:

```tsx
import { ApiError } from "@/api/errors";
import { Button, Dialog, useToast } from "@/ui";
import type { PeopleGroup } from "./labels";
import type { ActionTarget, RowAction } from "./PeopleRow";
import { usePeopleActions } from "./queries";

type Confirm = { title: (name: string) => string; text: (name: string, workspace: string) => string; yes: string; no: string; done: string };

/** Spec 9.4, word for word. "send" and "resend" need no confirmation. */
export const CONFIRMS: Partial<Record<RowAction, Confirm>> = {
  remove: {
    title: () => "Remove access?",
    text: (name, workspace) => `${name} will no longer be able to open ${workspace}. Their records stay. You can restore their access later.`,
    yes: "Remove access",
    no: "Keep",
    done: "Access removed",
  },
  remove_record: {
    title: () => "Remove access?",
    text: (name, workspace) => `${name} will no longer be able to open ${workspace}. Their records stay. You can restore their access later.`,
    yes: "Remove access",
    no: "Keep",
    done: "Removed",
  },
  cancel: {
    title: () => "Cancel this invite?",
    text: (name) => `${name} will not be able to join with the invite they were sent.`,
    yes: "Cancel invite",
    no: "Keep",
    done: "Invite cancelled",
  },
  make_admin: {
    title: (name) => `Make ${name} an admin?`,
    text: () => "Admins can do everything, including inviting and removing team members.",
    yes: "Make admin",
    no: "Cancel",
    done: "Role changed",
  },
  make_staff: {
    title: (name) => `Make ${name} staff?`,
    text: () => "They will no longer be able to invite or remove team members or change agency settings.",
    yes: "Make staff",
    no: "Cancel",
    done: "Role changed",
  },
  restore: {
    title: () => "Restore access?",
    text: (name) => `${name} will be sent a new invite.`,
    yes: "Restore access",
    no: "Cancel",
    done: "Access restored. A new invite was sent.",
  },
};

export type Pending = { action: RowAction; target: ActionTarget } | null;

/** Runs a row action: at once for send and resend, after a confirmation for the rest. */
export function useRowAction(workspace: string) {
  const actions = usePeopleActions();
  const toast = useToast();
  const failed = (e: unknown) => toast.show(e instanceof ApiError ? e.message : "Could not do that. Please try again.", "error");
  const run = (action: RowAction, target: ActionTarget, after?: () => void) => {
    const id = target.membership_id;
    const done = (text: string) => ({ onSuccess: () => toast.show(text), onError: failed, onSettled: after });
    if (action === "send" || action === "resend") return actions.resend.mutate(id, done("Invite sent"));
    const words = CONFIRMS[action]!.done;
    if (action === "restore") return actions.restore.mutate(id, done(words));
    if (action === "make_admin") return actions.changeRole.mutate({ id, role: "agency_admin" }, done(words));
    if (action === "make_staff") return actions.changeRole.mutate({ id, role: "agency_staff" }, done(words));
    return actions.remove.mutate(id, done(words));
  };
  const busy = actions.resend.isPending || actions.remove.isPending || actions.restore.isPending || actions.changeRole.isPending;
  return { run, busy, workspace };
}

export function ConfirmAction({ pending, workspace, busy, onConfirm, onClose }: { pending: Pending; workspace: string; busy: boolean; onConfirm: () => void; onClose: () => void }) {
  const confirm = pending ? CONFIRMS[pending.action] : undefined;
  if (!pending || !confirm) return null;
  const name = pending.target.full_name || "This person";
  return (
    <Dialog
      open
      title={confirm.title(name)}
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>{confirm.no}</Button>
          <Button loading={busy} onClick={onConfirm}>{confirm.yes}</Button>
        </>
      }
    >
      <p className="text-sm text-body">{confirm.text(name, workspace)}</p>
    </Dialog>
  );
}

export function resendAllResult(r: { sent: number; skipped: number; failed: number }): string {
  return [
    `${r.sent} sent`,
    r.skipped > 0 ? `${r.skipped} skipped because they were sent one in the last 10 minutes` : "",
    r.failed > 0 ? `${r.failed} could not be sent` : "",
  ]
    .filter(Boolean)
    .join(", ");
}

export function ResendAllDialog({ open, group, count, onClose }: { open: boolean; group: PeopleGroup; count: number; onClose: () => void }) {
  const { resendPending } = usePeopleActions();
  const toast = useToast();
  return (
    <Dialog
      open={open}
      title="Resend all pending invites?"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            loading={resendPending.isPending}
            onClick={() =>
              resendPending.mutate(group, {
                onSuccess: (r) => toast.show(resendAllResult(r)),
                onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not resend the invites", "error"),
                onSettled: onClose,
              })
            }
          >
            Resend all
          </Button>
        </>
      }
    >
      <p className="text-sm text-body">
        {count === 1 ? "1 person will be sent a new invite." : `${count} people will be sent a new invite.`} Earlier invites stop working.
      </p>
    </Dialog>
  );
}
```

Create `src/pages/people/InviteDialog.tsx`:

```tsx
import { useEffect, useState, type FormEvent } from "react";
import { fieldErrors } from "@/api/errors";
import { Button, CheckboxField, Dialog, FormError, TextField, useToast } from "@/ui";
import { INVITE_ROLES, TENANT_INVITE_NOTE, type InviteRole } from "./labels";
import { usePeopleActions } from "./queries";

/** Invite someone (spec 9.4). `roles` are the roles the caller may invite; `initial` follows the tab. */
export function InviteDialog({ open, roles, initial, onClose }: { open: boolean; roles: InviteRole[]; initial: InviteRole; onClose: () => void }) {
  const { invite } = usePeopleActions();
  const toast = useToast();
  const [role, setRole] = useState<InviteRole>(initial);
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [sendNow, setSendNow] = useState(true);
  const [noName, setNoName] = useState(false);
  useEffect(() => {
    if (open) setRole(roles.includes(initial) ? initial : roles[0]);
  }, [open, initial, roles]);

  const close = () => {
    setFullName("");
    setEmail("");
    setSendNow(true);
    setNoName(false);
    invite.reset();
    onClose();
  };
  const send = role !== "landlord" || sendNow;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    invite.reset();
    setNoName(!fullName.trim());
    if (!fullName.trim()) return;
    invite.mutate(
      { full_name: fullName.trim(), email: email.trim(), role, send_invite: send },
      {
        onSuccess: (member) => {
          toast.show(send ? `Invite sent to ${member.email}` : `${member.full_name} added. They have not been invited.`);
          close();
        },
      },
    );
  };
  const server = fieldErrors(invite.error);
  const emailError = server.email?.replace(/^value is not a valid email address: /, "Enter a valid email address. ");

  return (
    <Dialog open={open} title="Invite someone" onClose={close}>
      <form onSubmit={submit} noValidate className="space-y-3">
        <fieldset>
          <legend className="text-sm font-semibold text-navy">Role</legend>
          <div className="mt-1 space-y-2">
            {INVITE_ROLES.filter((r) => roles.includes(r.role)).map((r) => (
              <label key={r.role} className="flex cursor-pointer items-start gap-3 rounded-xl border border-line p-3">
                <input type="radio" name="role" className="mt-1 h-5 w-5" value={r.role} checked={role === r.role} onChange={() => setRole(r.role)} aria-describedby={`role-${r.role}-help`} />
                <span>
                  <span className="block text-sm font-semibold text-navy">{r.title}</span>
                  <span id={`role-${r.role}-help`} className="block text-sm text-body">{r.help}</span>
                </span>
              </label>
            ))}
            <p className="text-sm text-body">{TENANT_INVITE_NOTE}</p>
          </div>
        </fieldset>
        <TextField label="Full name" name="full_name" value={fullName} onChange={setFullName} error={noName ? "Enter their full name" : server.full_name} maxLength={200} required />
        <TextField label="Email" name="email" type="email" value={email} onChange={setEmail} error={emailError} required />
        {role === "landlord" && (
          <CheckboxField label="Send the invite now" name="send_invite" checked={sendNow} onChange={setSendNow} hint="Untick to add the landlord to your records without giving them access yet." />
        )}
        <FormError error={server.full_name || server.email ? null : invite.error} fallback="Could not send the invite" />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={close}>Cancel</Button>
          <Button type="submit" loading={invite.isPending}>{send ? "Send invite" : "Add landlord"}</Button>
        </div>
        <p className="text-sm text-body">The invite can be used for 7 days.</p>
      </form>
    </Dialog>
  );
}
```

(The radio's accessible name is its title, with the explanation as its description, so `getByRole("radio", { name: /^Landlord/ })` finds it. "7 days" is fixed wording; the release check in part 03 keeps `PP_INVITE_VALID_DAYS` at 7.)

- [ ] **Step 5: Write the page and wire it**

Create `src/pages/people/PeoplePage.tsx`:

```tsx
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { Button, Card, EmptyState, LoadError, PageHeader, SelectField, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { InviteDialog } from "./InviteDialog";
import { GROUPS, STATE_FILTER, type InviteRole, type PeopleGroup } from "./labels";
import { ConfirmAction, CONFIRMS, ResendAllDialog, useRowAction, type Pending } from "./PeopleDialogs";
import { PeopleRow, rowActions, type ActionTarget, type RowAction } from "./PeopleRow";
import { usePeople } from "./queries";

const EMPTY: Record<PeopleGroup, { title: string; text: string }> = {
  team: { title: "Only you so far", text: "Invite the people who work with you." },
  landlords: { title: "No landlords yet", text: "Add the landlords whose properties you manage." },
  tenants: { title: "No tenants yet", text: "Tenants appear here when you create their tenancy." },
};

export function PeoplePage() {
  const { can, activeMembership } = useAuth();
  const selfManaged = useSelfManaged();
  const [params, setParams] = useSearchParams();
  const groups = GROUPS.filter((g) => (g.key === "team" ? can("staff.view") && !selfManaged : true));
  const asked = params.get("tab") as PeopleGroup | null;
  const group = groups.find((g) => g.key === asked)?.key ?? groups[0]?.key ?? "landlords";
  const state = params.get("state") ?? "";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const [typed, setTyped] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => {
    // Wait for a pause in typing; one letter is not a search.
    const timer = setTimeout(() => setQ(typed.trim().length >= 2 ? typed.trim() : ""), 300);
    return () => clearTimeout(timer);
  }, [typed]);
  const allowed = can("people.view");
  const people = usePeople(group, q, state, q ? 1 : page, allowed);
  const [inviting, setInviting] = useState(false);
  const [resendingAll, setResendingAll] = useState(false);
  const [pending, setPending] = useState<Pending>(null);
  const workspace = activeMembership?.agency_name ?? "this workspace";
  const action = useRowAction(workspace);
  if (!allowed) return <Forbidden />;

  const set = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setParams(next, { replace: true });
  };
  const inviteRoles: InviteRole[] = selfManaged
    ? []
    : [...(can("staff.invite") ? (["agency_admin", "agency_staff"] as const) : []), ...(can("people.manage") ? (["landlord"] as const) : [])];
  const canInviteHere = group !== "tenants" && inviteRoles.length > 0 && (group === "landlords" ? inviteRoles.includes("landlord") : can("staff.invite"));
  const canResendAll = group === "team" ? can("staff.invite") : can("people.manage");
  const onAction = (a: RowAction, target: ActionTarget) => (CONFIRMS[a] ? setPending({ action: a, target }) : action.run(a, target));
  const data = people.data;
  // The team always has at least the person looking at it.
  const onlyYou = group === "team" && !q && !state && data?.items.length === 1 && data.items[0].is_you;
  const inviteButton = canInviteHere ? <Button onClick={() => setInviting(true)}>Invite</Button> : undefined;

  return (
    <div className="space-y-4">
      <PageHeader
        title="People"
        subtitle={`Everyone with access to ${workspace}`}
        actions={
          <>
            {canResendAll && (data?.pending ?? 0) > 0 && (
              <Button variant="secondary" onClick={() => setResendingAll(true)}>{`Resend all pending (${data?.pending})`}</Button>
            )}
            {inviteButton}
          </>
        }
      />
      <nav aria-label="People" className="flex gap-2 border-b border-line">
        {groups.map((g) => (
          <Link
            key={g.key}
            to={`/people?tab=${g.key}`}
            aria-current={g.key === group ? "page" : undefined}
            className={`-mb-px border-b-2 px-3 py-2 text-sm font-semibold ${g.key === group ? "border-primary text-primary" : "border-transparent text-body"}`}
          >
            {g.label}
          </Link>
        ))}
      </nav>
      {group === "tenants" && (
        <p className="text-sm text-body">
          Tenants are invited when their tenancy is made active. <Link to="/tenancies" className="font-semibold text-primary underline">Go to tenancies</Link>
        </p>
      )}
      {group === "landlords" && selfManaged && <p className="text-sm text-body">Add a joint landlord from the property's page.</p>}
      <div className="grid gap-3 md:grid-cols-[1fr_14rem]">
        <div>
          <label htmlFor="people-search" className="block text-sm font-semibold text-navy">Search by name or email</label>
          <input id="people-search" type="search" value={typed} onChange={(e) => setTyped(e.target.value)} maxLength={100} className="mt-1 h-11 w-full rounded-xl border border-line px-3 text-sm" />
        </div>
        <SelectField label="State" name="state" value={state} onChange={(v) => set({ state: v, page: "" })} options={STATE_FILTER} />
      </div>
      {people.isPending ? (
        <Spinner />
      ) : people.error ? (
        <LoadError error={people.error} thing="the people list" onRetry={() => people.refetch()} />
      ) : data && data.items.length === 0 ? (
        q || state ? (
          <EmptyState title="Nobody matches that search" />
        ) : (
          <EmptyState title={EMPTY[group].title} text={EMPTY[group].text} action={inviteButton} />
        )
      ) : (
        <Card>
          <ul className="divide-y divide-line" aria-live="polite">
            {data?.items.map((row) => (
              <PeopleRow key={row.membership_id} row={row} group={group} actions={rowActions(row, group, can, selfManaged)} onAction={(a) => onAction(a, row)} busy={action.busy} />
            ))}
          </ul>
        </Card>
      )}
      {onlyYou && <EmptyState title={EMPTY.team.title} text={EMPTY.team.text} action={inviteButton} />}
      {data && data.total_pages > 1 && (
        <div className="flex items-center gap-3">
          <Button variant="secondary" disabled={data.page <= 1} onClick={() => set({ page: String(data.page - 1) })}>Previous</Button>
          <span className="text-sm text-body">{`Page ${data.page} of ${data.total_pages}`}</span>
          <Button variant="secondary" disabled={data.page >= data.total_pages} onClick={() => set({ page: String(data.page + 1) })}>Next</Button>
        </div>
      )}
      <InviteDialog open={inviting} roles={inviteRoles} initial={group === "landlords" ? "landlord" : "agency_staff"} onClose={() => setInviting(false)} />
      <ResendAllDialog open={resendingAll} group={group} count={data?.pending ?? 0} onClose={() => setResendingAll(false)} />
      <ConfirmAction
        pending={pending}
        workspace={workspace}
        busy={action.busy}
        onConfirm={() => pending && action.run(pending.action, pending.target, () => setPending(null))}
        onClose={() => setPending(null)}
      />
    </div>
  );
}
```

**Edit `src/routes.tsx`.** Remove the `Team` import and the `PeopleSoon` function. Replace the `/team` route with `<Route path="/team" element={<Navigate to="/people?tab=team" replace />} />` and the `/people` route with `<Route path="/people" element={<PeoplePage />} />`.

**Edit `src/layout/nav.ts`.** In `SIDEBAR.agency` replace the Team item with `{ label: "People", to: "/people", icon: "team", permission: "people.view" },`. In `SIDEBAR.owner` add `permission: "people.view"` to the People item and replace the comment above the list with `// Self-managing landlords: People has no Team tab (co-owners are added from a property's Landlords card).`

**Edit `src/pages/Profile.tsx`.** In the Settings card replace the Team row with `{can("people.view") && <ListRow title="People" subtitle="Invite and manage people" onClick={() => navigate("/people")} />}` and the card's condition `can("staff.view")` with `can("people.view")`.

Delete `src/pages/Team.tsx`, `src/pages/InviteDialog.tsx` and `src/pages/team.test.tsx`. Run `grep -rn "pages/Team\|pages/InviteDialog\|\"/team\"" src` and fix what is left.

- [ ] **Step 6: Run the tests and the gate**

Run: `npx vitest run src/pages src/layout`, then the frontend gate.
Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add -A frontend/src
git commit -m "feat(onboarding-ui): the People area with invites, roles and access" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task F-5: The person page's Access cards and "Your workspaces" on Profile

**Files:**

- Create: `src/pages/people/AccessCard.tsx`, `src/pages/people/access-card.test.tsx`
- Modify: `src/pages/people/PersonPage.tsx`, `src/pages/people/people.test.tsx`, `src/pages/Profile.tsx`, `src/pages/profile.test.tsx`, `src/pages/Home.tsx`, and the sentence in `src/pages/MyApplications.tsx` that names "Switch role" (with its test)

**Interfaces:**

- Consumes: `PersonOut.access` and `PersonOut.history` (B-7), `POST /api/v1/members/leave` (204; 409 for the last admin), `rowActions`, `PeopleRowActions`, `useRowAction`, `ConfirmAction`, `PendingInvites`, `historyLabel`.
- Produces: `<AccessCard person />` and `<AccessHistoryCard person />`; Profile's **Your workspaces** card with **Switch** and **Leave**.

- [ ] **Step 1: Write the failing tests**

Create `src/pages/people/access-card.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, personFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const LANDLORD = personFixture({
  user_id: "u-lara",
  full_name: "Lara Landlord",
  memberships: [{ role_key: "landlord", status: "pending" }],
  access: [{ membership_id: "m-lara", role: "landlord", state: "invite_expired", invited_at: "2026-12-01T09:00:00Z", invite_expires_at: "2026-12-08T09:00:00Z", since: "2026-12-01T09:00:00Z" }],
  history: [
    { at: "2026-12-05T09:00:00Z", action: "member.resend_invite", role: null, by_name: "Emma Carter" },
    { at: "2026-12-01T09:00:00Z", action: "member.invite", role: null, by_name: "" },
  ],
});

test("the person page shows each role's access with its actions, and the history", async () => {
  let resent = "";
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff"))),
    http.get("*/api/v1/people/u-lara", () => HttpResponse.json(LANDLORD)),
    http.post("*/api/v1/members/:id/resend-invite", ({ params }) => {
      resent = String(params.id);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-lara" });
  const access = await screen.findByRole("region", { name: "Access" });
  expect(within(access).getByText("Landlord")).toBeInTheDocument();
  expect(within(access).getByText("Invite expired")).toBeInTheDocument();
  expect(within(access).getByText("Invite expired 08 Dec 2026")).toBeInTheDocument();
  await userEvent.click(within(access).getByRole("button", { name: "Resend invite" }));
  expect(await screen.findByText("Invite sent")).toBeInTheDocument();
  expect(resent).toBe("m-lara");
  const history = screen.getByRole("region", { name: "Access history" });
  expect(within(history).getByText("05 Dec 2026 - Invite resent - Emma Carter")).toBeInTheDocument();
  expect(within(history).getByText("01 Dec 2026 - Invited")).toBeInTheDocument();
});

test("no history reads as none recorded, and an erased person has no actions", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/people/u-lara", () =>
      HttpResponse.json({ ...LANDLORD, erased: true, full_name: "", history: [], access: [{ ...LANDLORD.access![0], state: "removed" }] }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-lara" });
  expect(await screen.findByText("No access changes recorded")).toBeInTheDocument();
  expect(screen.getByText("Access removed")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Restore access" })).toBeNull();
});
```

Append to `src/pages/profile.test.tsx` (add `within` to the testing-library import):

```tsx
test("Your workspaces lists every workspace with Current, Switch, Suspended and Leave", async () => {
  let left = false;
  const me = meFixture("agency_staff", {
    memberships: [
      { id: "m-staff", agency_id: "a1", agency_name: "Prime Property Management", agency_kind: "agency", role: "agency_staff", agency_status: "active", advertising_status: "approved" },
      { id: "m-tenant", agency_id: "a2", agency_name: "Riverside Lettings", agency_kind: "agency", role: "tenant", agency_status: "suspended", advertising_status: "approved" },
    ],
    active_membership_id: "m-staff",
  });
  const after = { ...me, memberships: [me.memberships[1]], active_membership_id: "m-tenant", permissions: meFixture("tenant").permissions };
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(left ? after : me)),
    http.post("*/api/v1/members/leave", () => {
      left = true;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const card = await screen.findByRole("region", { name: "Your workspaces" });
  const mine = within(card).getByText("Prime Property Management").closest("li")!;
  expect(within(mine).getByText("Agency staff")).toBeInTheDocument();
  expect(within(mine).getByText("Current")).toBeInTheDocument();
  const other = within(card).getByText("Riverside Lettings").closest("li")!;
  expect(within(other).getByText("Suspended")).toBeInTheDocument();
  expect(within(other).getByRole("button", { name: "Switch" })).toBeInTheDocument();
  expect(within(other).queryByRole("button", { name: "Leave" })).toBeNull();
  await userEvent.click(within(mine).getByRole("button", { name: "Leave" }));
  const dialog = await screen.findByRole("dialog", { name: "Leave Prime Property Management?" });
  expect(within(dialog).getByText("You will lose access at once. An admin can invite you again.")).toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: "Stay" })).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Leave" }));
  await vi.waitFor(() => expect(left).toBe(true));
});

test("the last admin is told why they cannot leave", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.post("*/api/v1/members/leave", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "An agency must keep at least one admin. Make someone else an admin first." }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  await userEvent.click(await screen.findByRole("button", { name: "Leave" }));
  await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Leave" }));
  expect(await screen.findByText("An agency must keep at least one admin. Make someone else an admin first.")).toBeInTheDocument();
});
```

(The 409 sentence in the second test is only what this fake answers; the real one is B-7's `LAST_ADMIN_MESSAGE`.) In the existing profile test "profile shows details and switches membership", the switch is now the button **Switch** on the other workspace's row: update how it clicks, and give its two membership literals the two new fields.

- [ ] **Step 2: Run them and see them fail**

Run: `npx vitest run src/pages/people/access-card.test.tsx src/pages/profile.test.tsx`
Expected: FAIL (no "Access" region with dates, no "Your workspaces" card).

- [ ] **Step 3: Write the code**

Create `src/pages/people/AccessCard.tsx`:

```tsx
import { useState } from "react";
import type { components } from "@/api/schema";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { ROLE_LABELS } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { Badge, Card } from "@/ui";
import { dateLine, historyLabel, STATE_LABELS, STATE_TONES, type PeopleGroup, type PeopleState } from "./labels";
import { ConfirmAction, CONFIRMS, useRowAction, type Pending } from "./PeopleDialogs";
import { PeopleRowActions, rowActions, type ActionTarget } from "./PeopleRow";

type Person = components["schemas"]["PersonOut"];

const groupOf = (role: string): PeopleGroup => (role === "agency_admin" || role === "agency_staff" ? "team" : role === "tenant" ? "tenants" : "landlords");

/** Each role the person holds here, its state and dates, with the same actions as People (spec 9.5). */
export function AccessCard({ person }: { person: Person }) {
  const { me, can, activeMembership } = useAuth();
  const selfManaged = useSelfManaged();
  const workspace = activeMembership?.agency_name ?? "this workspace";
  const action = useRowAction(workspace);
  const [pending, setPending] = useState<Pending>(null);
  const access = person.access ?? [];
  return (
    <Card title="Access">
      {access.length === 0 ? (
        <p className="text-sm text-body">No current access.</p>
      ) : (
        <ul className="divide-y divide-surface">
          {access.map((a) => {
            const target: ActionTarget = { membership_id: a.membership_id, full_name: person.full_name, role: a.role, state: a.state, is_you: person.user_id === me?.user.id };
            const actions = person.erased ? [] : rowActions(target, groupOf(a.role), can, selfManaged);
            const state = a.state as PeopleState;
            return (
              <li key={a.membership_id} className="space-y-2 py-3 text-sm">
                <p className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-navy">{ROLE_LABELS[a.role] ?? a.role}</span>
                  <Badge tone={STATE_TONES[state] ?? "gray"}>{STATE_LABELS[state] ?? a.state}</Badge>
                </p>
                <p className="text-body">{dateLine(a)}</p>
                <PeopleRowActions actions={actions} busy={action.busy} onAction={(act) => (CONFIRMS[act] ? setPending({ action: act, target }) : action.run(act, target))} />
              </li>
            );
          })}
        </ul>
      )}
      <ConfirmAction
        pending={pending}
        workspace={workspace}
        busy={action.busy}
        onConfirm={() => pending && action.run(pending.action, pending.target, () => setPending(null))}
        onClose={() => setPending(null)}
      />
    </Card>
  );
}

export function AccessHistoryCard({ person }: { person: Person }) {
  const history = person.history ?? [];
  return (
    <Card title="Access history">
      {history.length === 0 ? (
        <p className="text-sm text-body">No access changes recorded</p>
      ) : (
        <ul className="space-y-1 text-sm text-body">
          {history.map((h, i) => (
            <li key={`${h.at}-${i}`}>{[formatDate(h.at), historyLabel(h.action, h.role), h.by_name].filter(Boolean).join(" - ")}</li>
          ))}
        </ul>
      )}
    </Card>
  );
}
```

**Edit `src/pages/people/PersonPage.tsx`.** Replace the whole card titled `selfManaged ? "Access to your properties" : "Access in this agency"` (the one that lists `p.memberships`) with `<AccessCard person={p} />` followed by `<AccessHistoryCard person={p} />`, and move both to be the first two children of the grid, above "Contact details". Remove the imports that are no longer used (`StatusBadge`, `ROLE_LABELS`, `useSelfManaged` if nothing else uses them). The one card replaces the old one rather than repeating it; spec 9.5 is amended to say so in the self-review commit. In `people.test.tsx` the region is now named "Access": update the assertions that looked for "Access in this agency" or "Access to your properties", and give `personFixture` the default `access: [{ membership_id: "m-amelia", role: "applicant", state: "active", invited_at: null, invite_expires_at: null, since: "2026-11-01T09:00:00Z" }], history: [],`.

**Edit `src/pages/Profile.tsx`.**

1. Imports: add `useState`, `api`, `unwrap`, `Badge`, `Dialog`, `PendingInvites`, and the `Membership` type; take `refresh` from `useAuth()`.
2. Add state and the mutation above the `if (!me) return null;` line:

```tsx
  const [leaving, setLeaving] = useState<Membership | null>(null);
  const leave = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/members/leave")),
    onSuccess: async () => {
      setLeaving(null);
      await refresh();
      navigate("/");
    },
    onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not leave. Please try again.", "error"),
  });
```

3. Delete the `others` constant and the "Switch role" card, and in their place (after `<NotificationSettings />`) render:

```tsx
      <PendingInvites />
      <Card title="Your workspaces">
        <ul className="divide-y divide-surface">
          {me.memberships.map((m) => {
            const current = m.id === me.active_membership_id;
            const team = m.role === "agency_admin" || m.role === "agency_staff";
            const isSuspended = m.agency_status === "suspended";
            return (
              <li key={m.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
                <div className="min-w-0">
                  <p className="truncate font-semibold text-navy">{isOwnWorkspace(m) ? "Your properties" : m.agency_name}</p>
                  <p className="text-sm text-body">{ROLE_LABELS[m.role] ?? m.role}</p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {isSuspended && <Badge tone="red">Suspended</Badge>}
                  {current ? <Badge tone="blue">Current</Badge> : <Button variant="secondary" loading={switchTo.isPending} onClick={() => switchTo.mutate(m.id)}>Switch</Button>}
                  {/* Leaving acts on the workspace you are in, so it is offered on the current row. */}
                  {current && team && !isSuspended && <Button variant="ghost" onClick={() => setLeaving(m)}>Leave</Button>}
                </div>
              </li>
            );
          })}
        </ul>
      </Card>
      <Dialog
        open={leaving !== null}
        title={`Leave ${leaving?.agency_name ?? ""}?`}
        onClose={() => setLeaving(null)}
        actions={
          <>
            <Button variant="secondary" onClick={() => setLeaving(null)}>Stay</Button>
            <Button loading={leave.isPending} onClick={() => leave.mutate()}>Leave</Button>
          </>
        }
      >
        <p className="text-sm text-body">You will lose access at once. An admin can invite you again.</p>
      </Dialog>
```

(`membershipTitle` is no longer used here; keep the `ownWorkspaceMembership` import for the Settings card.) Spec 9.7 is amended in the self-review commit: **Leave** is on the current workspace's row, and is not offered while the workspace is suspended.

**Wording that named the old card.** In `src/pages/Home.tsx` (`NewAccessNotice`) change the link text "Switch role" to "Your workspaces"; in the My applications note change "open Profile and use Switch role." to "open Profile and switch under Your workspaces."; update the two tests that assert them (`src/pages/access.test.tsx`, `src/pages/my-applications.test.tsx`).

- [ ] **Step 4: Run the tests and the gate**

Run: `npx vitest run src/pages`, then the frontend gate.
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add frontend/src
git commit -m "feat(onboarding-ui): access and history on the person page, your workspaces on Profile" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task F-6: Agency settings, the rename confirmation and the notice on the Listings pages

**Files:**

- Create: `src/pages/agency/AgencySettings.tsx`, `src/pages/agency/settings.test.tsx`
- Modify: `src/pages/agency/queries.ts`, `src/routes.tsx`, `src/layout/nav.ts`, `src/pages/Profile.tsx`, `src/pages/listings/ListingsList.tsx`, `src/pages/listings/ListingEditor.tsx`

**Interfaces:**

- Consumes: `GET` and `PATCH /api/v1/workspaces/current` (`WorkspaceUpdate`: the two names for both kinds, the contact and scheme fields for an agency only), `useAskForReview`, `AgencyFields`, `agencyBody`, `validateAgency`, `cleanFieldErrors`, `optionLabel`.
- Produces: `useSaveWorkspace()`; the page at `/settings/agency` (titled **Agency settings** or **Workspace settings**); the menu item and the Profile row; `<AdvertisingNotice />` at the top of the two Listings pages.

- [ ] **Step 1: Write the failing tests**

Create `src/pages/agency/settings.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, workspaceFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function settingsApi(workspace = workspaceFixture(), role: "agency_admin" | "owner_landlord" | "agency_staff" = "agency_admin") {
  const sent: unknown[] = [];
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/workspaces/current", () => HttpResponse.json(workspace)),
    http.patch("*/api/v1/workspaces/current", async ({ request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      sent.push(body);
      return HttpResponse.json({ ...workspace, ...("public_label" in body && body.public_label !== workspace.public_label ? { advertising_status: "waiting" } : {}), name: body.name, public_label: body.public_label });
    }),
  );
  return sent;
}

test("an admin edits the agency's details and reads how they are shown", async () => {
  const sent = settingsApi();
  renderWithProviders(<AppRoutes />, { route: "/settings/agency" });
  expect(await screen.findByRole("heading", { name: "Agency settings", level: 1 })).toBeInTheDocument();
  expect(screen.getByText("These details are shown on your public listings as stated by you. Property Platform does not check them.")).toBeInTheDocument();
  const advertising = screen.getByRole("region", { name: "Advertising" });
  expect(within(advertising).getByText("Can advertise")).toBeInTheDocument();
  expect(screen.queryByRole("checkbox", { name: /terms of use/ })).toBeNull();
  const phone = screen.getByLabelText(/^Contact phone/);
  await userEvent.clear(phone);
  await userEvent.type(phone, "020 7946 0999");
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  expect(await screen.findByText("Saved")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({ name: "Prime Property Management", public_label: "Prime Lettings", contact_phone: "020 7946 0999", cmp_scheme: "propertymark" });
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("changing the name on listings of an agency that can advertise asks first", async () => {
  const sent = settingsApi();
  renderWithProviders(<AppRoutes />, { route: "/settings/agency" });
  const label = await screen.findByLabelText(/^Name shown on listings/);
  await userEvent.clear(label);
  await userEvent.type(label, "Prime Homes");
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  const dialog = await screen.findByRole("dialog", { name: "Change the name on your listings?" });
  expect(within(dialog).getByText("Your listings will come off the public site until we have looked at the new name.")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Keep the current name" }));
  expect(sent).toEqual([]);
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Change name" }));
  expect(await screen.findByText("Saved")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({ public_label: "Prime Homes" });
  expect(await within(screen.getByRole("region", { name: "Advertising" })).findByText("Waiting for review")).toBeInTheDocument();
});

test("a refused agency reads the reason here and can ask for another review", async () => {
  settingsApi(workspaceFixture({ advertising_status: "refused", details: { ...workspaceFixture().details!, advertising_note: "Add your redress scheme" } }));
  server.use(http.post("*/api/v1/workspaces/current/advertising-review", () => HttpResponse.json(workspaceFixture({ advertising_status: "waiting" }))));
  renderWithProviders(<AppRoutes />, { route: "/settings/agency" });
  const advertising = await screen.findByRole("region", { name: "Advertising" });
  expect(within(advertising).getByText("Cannot advertise")).toBeInTheDocument();
  expect(within(advertising).getByText("Reason: Add your redress scheme")).toBeInTheDocument();
  await userEvent.click(within(advertising).getByRole("button", { name: "Ask for another review" }));
  expect(await within(advertising).findByText("Waiting for review")).toBeInTheDocument();
});

test("an owner has the two names only, and staff cannot open the page", async () => {
  const sent = settingsApi(workspaceFixture({ kind: "self_managed", name: "My properties", public_label: "Private landlord" }), "owner_landlord");
  const first = renderWithProviders(<AppRoutes />, { route: "/settings/agency" });
  expect(await screen.findByRole("heading", { name: "Workspace settings", level: 1 })).toBeInTheDocument();
  expect(screen.queryByLabelText(/^Contact email/)).toBeNull();
  const label = screen.getByLabelText(/^Name shown on listings/);
  await userEvent.clear(label);
  await userEvent.type(label, "Carter Lets");
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  const dialog = await screen.findByRole("dialog", { name: "Change the name on your listings?" });
  expect(within(dialog).getByText("Changing it back to Private landlord puts your listings back at once.")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Change name" }));
  await vi.waitFor(() => expect(sent[0]).toEqual({ name: "My properties", public_label: "Carter Lets" }));
  first.unmount();
  settingsApi(workspaceFixture({ details: null }), "agency_staff");
  renderWithProviders(<AppRoutes />, { route: "/settings/agency" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});
```

- [ ] **Step 2: Run them and see them fail**

Run: `npx vitest run src/pages/agency/settings.test.tsx`
Expected: FAIL (no route).

- [ ] **Step 3: Write the code**

**Append to `src/pages/agency/queries.ts`:**

```ts
export function useSaveWorkspace() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: Record<string, unknown>) => unwrap(await api.PATCH("/api/v1/workspaces/current", { body: body as never })),
    onSuccess: async (workspace) => {
      queryClient.setQueryData(WORKSPACE_KEY, workspace);
      // The name and the advertising state are also on the membership in /me, and a step may now be done.
      await Promise.all([queryClient.invalidateQueries({ queryKey: ME_KEY }), queryClient.invalidateQueries({ queryKey: GETTING_STARTED_KEY })]);
    },
  });
}
```

**Create `src/pages/agency/AgencySettings.tsx`:**

```tsx
import { useEffect, useRef, useState, type FormEvent } from "react";
import type { Workspace } from "@/api/client";
import { ApiError, type FieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { Button, Card, Dialog, FormError, LoadError, PageHeader, Spinner, TextField, useFocusFirstError, useToast } from "@/ui";
import { Forbidden } from "../Forbidden";
import { AgencyFields } from "./AgencyFields";
import { agencyBody, cleanFieldErrors, EMPTY_AGENCY, validateAgency, type AgencyValues } from "./agencyForm";
import { useAskForReview, useSaveWorkspace, useWorkspace } from "./queries";

export const ADVERTISING_WORDS: Record<string, string> = { waiting: "Waiting for review", approved: "Can advertise", refused: "Cannot advertise" };
const DEFAULT_LABEL = "Private landlord";

function toValues(w: Workspace): AgencyValues {
  const d = w.details;
  return {
    ...EMPTY_AGENCY,
    name: w.name,
    public_label: w.public_label,
    contact_email: d?.contact_email ?? "",
    contact_phone: d?.contact_phone ?? "",
    office_postcode: d?.office_postcode ?? "",
    office_address: d?.office_address ?? "",
    redress_scheme: d?.redress_scheme ?? "",
    redress_number: d?.redress_number ?? "",
    cmp_state: d?.cmp_state ?? "not_recorded",
    cmp_scheme: d?.cmp_scheme ?? "",
    cmp_number: d?.cmp_number ?? "",
    fees_url: d?.fees_url ?? "",
  };
}

export function AgencySettings() {
  const { can } = useAuth();
  const allowed = can("workspace.manage");
  const workspace = useWorkspace(allowed);
  if (!allowed) return <Forbidden />;
  if (workspace.isPending) return <Spinner />;
  if (workspace.error) return <LoadError error={workspace.error} thing="the settings" onRetry={() => workspace.refetch()} />;
  return <SettingsForm workspace={workspace.data} />;
}

function SettingsForm({ workspace }: { workspace: Workspace }) {
  const agency = workspace.kind === "agency";
  const toast = useToast();
  const save = useSaveWorkspace();
  const ask = useAskForReview();
  const formRef = useRef<HTMLFormElement>(null);
  const [values, setValues] = useState<AgencyValues>(() => toValues(workspace));
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  const [confirming, setConfirming] = useState(false);
  useFocusFirstError(formRef, attempt);
  useEffect(() => {
    if (save.error) setAttempt((a) => a + 1);
  }, [save.error]);

  const set = (key: keyof AgencyValues, v: string) => setValues((prev) => ({ ...prev, [key]: v }));
  const label = values.public_label.trim();
  // A new name on live listings is looked at again; an owner going back to the default name is not.
  const needsConfirm = workspace.advertising_status === "approved" && label !== workspace.public_label && (agency || label !== DEFAULT_LABEL);
  const send = () => {
    setConfirming(false);
    const body = agency ? agencyBody(values) : { name: values.name.trim(), public_label: label };
    save.mutate(body, { onSuccess: () => toast.show("Saved") });
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (save.isPending) return;
    const found = validateAgency(values, { terms: null });
    const relevant = agency ? found : Object.fromEntries(Object.entries(found).filter(([key]) => key === "name" || key === "public_label"));
    setClientErrors(relevant);
    if (Object.keys(relevant).length > 0) return setAttempt((a) => a + 1);
    if (needsConfirm) return setConfirming(true);
    send();
  };
  const server = cleanFieldErrors(save.error);
  const errors: FieldErrors = { ...server, ...clientErrors };
  const state = workspace.advertising_status;

  return (
    <div className="space-y-4">
      <PageHeader title={agency ? "Agency settings" : "Workspace settings"} />
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-4">
        {agency ? (
          <>
            <AgencyFields values={values} errors={errors} onChange={set} />
            <p className="text-sm text-body">These details are shown on your public listings as stated by you. Property Platform does not check them.</p>
          </>
        ) : (
          <Card>
            <div className="space-y-3">
              <TextField label="Workspace name" name="name" value={values.name} onChange={(v) => set("name", v)} error={errors.name} maxLength={120} required />
              <TextField label="Name shown on listings" name="public_label" value={values.public_label} onChange={(v) => set("public_label", v)} error={errors.public_label} maxLength={80} hint="Applicants see this instead of your name." required />
            </div>
          </Card>
        )}
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not save. Please try again." />
        <Button type="submit" loading={save.isPending}>Save changes</Button>
      </form>
      <Card title="Advertising">
        <p className="text-sm font-semibold text-navy">{ADVERTISING_WORDS[state] ?? state}</p>
        {state === "refused" && workspace.details?.advertising_note && <p className="mt-1 text-sm text-body">Reason: {workspace.details.advertising_note}</p>}
        {state === "refused" && (
          <Button
            variant="secondary"
            className="mt-3"
            loading={ask.isPending}
            onClick={() => ask.mutate(undefined, { onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not ask for a review", "error") })}
          >
            Ask for another review
          </Button>
        )}
      </Card>
      <Dialog
        open={confirming}
        title="Change the name on your listings?"
        onClose={() => setConfirming(false)}
        actions={
          <>
            <Button variant="secondary" onClick={() => setConfirming(false)}>Keep the current name</Button>
            <Button loading={save.isPending} onClick={send}>Change name</Button>
          </>
        }
      >
        <p className="text-sm text-body">Your listings will come off the public site until we have looked at the new name.</p>
        {!agency && <p className="mt-2 text-sm text-body">Changing it back to Private landlord puts your listings back at once.</p>}
      </Dialog>
    </div>
  );
}
```

Notes for the builder: the page is given the saved workspace by the query cache (`setQueryData` in `useSaveWorkspace` and `useAskForReview`), which is why the Advertising card changes without a reload; the form keeps what the person typed. The first card of `AgencyFields` is untitled; spec 9.6's card title "Your agency" belongs on it here, so give `AgencyFields` an optional `title` prop (default none) for its first card and pass `title="Your agency"` from this page. B-5 fills `details` for every holder of `workspace.manage`, so an owner reads the refusal reason here too (their contact and scheme fields are simply empty and are not shown).

**Edit `src/routes.tsx`.** Import `AgencySettings`; add `<Route path="/settings/agency" element={<AgencySettings />} />` inside the `AppLayout` group.

**Edit `src/layout/nav.ts`.** Above the `Profile` item add, in `SIDEBAR.agency`, `{ label: "Agency settings", to: "/settings/agency", icon: "building", permission: "workspace.manage" },` and, in `SIDEBAR.owner`, `{ label: "Workspace settings", to: "/settings/agency", icon: "building", permission: "workspace.manage" },`.

**Edit `src/pages/Profile.tsx`.** In the Settings card, after the People row, add `{can("workspace.manage") && <ListRow title={ownWorkspaceMembership(me)?.id === me.active_membership_id ? "Workspace settings" : "Agency settings"} subtitle="Names, contact details and advertising" onClick={() => navigate("/settings/agency")} />}`, and add `can("workspace.manage")` to the card's condition.

**Edit `src/pages/listings/ListingsList.tsx` and `src/pages/listings/ListingEditor.tsx`.** Import `AdvertisingNotice` and render it directly under the page header of each (spec 9.8). The publish button is left as it is: a publish that is refused answers 409 with its own sentence, which the editor already shows.

- [ ] **Step 4: Run the tests and the gate**

Run: `npx vitest run src/pages/agency src/pages/listings src/layout src/pages/profile.test.tsx`, then the frontend gate.
Expected: all pass (menu tests that list the exact sidebar gain the settings item for the admin and the owner).

- [ ] **Step 5: Commit**

```bash
git add frontend/src
git commit -m "feat(onboarding-ui): agency settings, the listing-name confirmation and the notice on Listings" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task F-7: Operator console, part 1 - menu, Overview, Agencies, the workspace page and its dialogs, Create an agency

**Files:**

- Create: `src/pages/operator/labels.ts`, `src/pages/operator/Overview.tsx`, `src/pages/operator/Workspaces.tsx`, `src/pages/operator/WorkspacePage.tsx`, `src/pages/operator/WorkspaceDialogs.tsx`, `src/pages/operator/CreateAgency.tsx`, `src/pages/operator/workspaces.test.tsx`
- Modify: `src/pages/operator/queries.ts`, `src/pages/operator/OperatorLayout.tsx`, `src/layout/nav.ts`, `src/routes.tsx`, `src/pages/Profile.tsx`, `src/pages/operator/operator.test.tsx`, `src/test/fixtures.ts`

**Interfaces:**

- Consumes: `GET /api/v1/operator/overview`, `GET /api/v1/operator/workspaces?q=&kind=&status=&advertising=&created_days=&page=`, `GET /api/v1/operator/workspaces/{workspace_id}`, `POST .../advertising` (`{decision, reason, public_label}`), `POST .../suspend`, `POST .../reinstate`, `POST .../admins` (`{email, full_name, reason}`), `POST /api/v1/operator/workspaces` (`{name, public_label, admin_email, admin_full_name, reason}`); each write answers `OperatorActionOut` (`workspace`, `emails_sent`, `emails_failed`).
- Produces: `useOverview`, `useOperatorWorkspaces(filters)`, `useOperatorWorkspace(id)`, `useWorkspaceAction(id)`, `useCreateAgency()`; `actionResult(r)`; `validateReason(reason)`; the menu of seven items; routes `/operator` (Overview), `/operator/workspaces`, `/operator/workspaces/new`, `/operator/workspaces/:workspaceId`; fixture `operatorWorkspace(overrides)`.

- [ ] **Step 1: Write the failing tests**

Append to `src/test/fixtures.ts`:

```ts
export function operatorWorkspace(overrides: Partial<Schemas["OperatorWorkspaceOut"]> = {}): Schemas["OperatorWorkspaceOut"] {
  return {
    ...workspaceFixture().details!,
    id: "ws-prime",
    name: "Prime Property Management",
    public_label: "Prime Lettings",
    owner_name: null,
    kind: "agency",
    status: "active",
    advertising_status: "waiting",
    created_at: "2026-12-20T09:00:00Z",
    admins: 1,
    staff: 2,
    properties: 14,
    active_tenancies: 9,
    live_listings: 0,
    last_team_sign_in: "2026-12-22T08:00:00Z",
    same_name_workspaces: 0,
    people: [{ user_id: "u1", full_name: "Emma Carter", email: "emma.carter@example.test", role: "agency_admin", state: "active" }],
    listings: [],
    history: [],
    ...overrides,
  };
}
```

Create `src/pages/operator/workspaces.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { operatorMe, operatorWorkspace } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { actionResult, validateReason } from "./labels";

const OVERVIEW = { agencies: { active: 12, suspended: 1 }, landlords: { active: 30, suspended: 0 }, waiting_to_advertise: 3, open_report_listings: 2, new_7_days: 4, new_30_days: 9 };
const REASON = "Details read and the name is theirs";

function consoleApi(workspace = operatorWorkspace(), me = operatorMe()) {
  const seen: Record<string, string>[] = [];
  const sent: { path: string; body: unknown }[] = [];
  let current = workspace;
  const act = (change: Partial<typeof workspace>) =>
    async ({ request }: { request: Request }) => {
      sent.push({ path: new URL(request.url).pathname, body: await request.json() });
      current = { ...current, ...change };
      return HttpResponse.json({ workspace: current, emails_sent: 2, emails_failed: 0 });
    };
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(me)),
    http.get("*/api/v1/operator/overview", () => HttpResponse.json(OVERVIEW)),
    http.get("*/api/v1/operator/workspaces", ({ request }) => {
      seen.push(Object.fromEntries(new URL(request.url).searchParams));
      return HttpResponse.json({ items: [current], page: 1, total: 1, total_pages: 1 });
    }),
    http.get("*/api/v1/operator/workspaces/ws-prime", () => HttpResponse.json(current)),
    http.post("*/api/v1/operator/workspaces/ws-prime/advertising", act({ advertising_status: "approved" })),
    http.post("*/api/v1/operator/workspaces/ws-prime/suspend", act({ status: "suspended" })),
    http.post("*/api/v1/operator/workspaces/ws-prime/admins", act({})),
    http.post("*/api/v1/operator/workspaces", act({})),
  );
  return { seen, sent };
}

test("helpers", () => {
  expect(validateReason("too short")).toBe("Give a reason of at least 10 characters");
  expect(validateReason(REASON)).toBeUndefined();
  expect(validateReason("x".repeat(501))).toBe("Use 500 characters or fewer");
  expect(actionResult({ emails_sent: 2, emails_failed: 0 })).toBe("Done. 2 emails sent.");
  expect(actionResult({ emails_sent: 1, emails_failed: 1 })).toBe("Done. 1 email sent, 1 could not be sent.");
});

test("an operator with no membership lands on Overview and sees the whole menu", async () => {
  consoleApi();
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { name: "Overview", level: 1 })).toBeInTheDocument();
  const menu = screen.getByRole("navigation", { name: "Operator" });
  expect(within(menu).getAllByRole("link").map((a) => a.textContent)).toEqual(["Overview", "Agencies", "Reports", "Listings", "Accounts", "Activity", "Operators"]);
  expect(await screen.findByRole("link", { name: "Agencies - 12 active" })).toHaveAttribute("href", "/operator/workspaces?kind=agency");
  expect(screen.getByRole("link", { name: "Private landlords - 30 active" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Waiting to advertise - 3" })).toHaveAttribute("href", "/operator/workspaces?tab=waiting");
  expect(screen.getByRole("link", { name: "Listings with open reports - 2" })).toHaveAttribute("href", "/operator/reports");
  expect(screen.getByRole("link", { name: "New in the last 7 days - 4" })).toHaveAttribute("href", "/operator/workspaces?created_days=7");
  expect(screen.getByRole("link", { name: "Suspended - 1" })).toHaveAttribute("href", "/operator/workspaces?tab=suspended");
  expect(screen.getByText("Counts only. Nothing here opens a workspace's records.")).toBeInTheDocument();
});

test("the menu shows only what the operator's permissions allow", async () => {
  consoleApi(operatorWorkspace(), operatorMe(false, ["marketplace.reports.view", "marketplace.listings.view"]));
  renderWithProviders(<AppRoutes />, { route: "/operator" });
  const menu = await screen.findByRole("navigation", { name: "Operator" });
  expect(within(menu).getAllByRole("link").map((a) => a.textContent)).toEqual(["Reports", "Listings"]);
  expect(await screen.findByRole("heading", { name: "Reports", level: 1 })).toBeInTheDocument();
});

test("the agencies list filters by tab, kind and search, and shows counts only", async () => {
  const { seen } = consoleApi();
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces?tab=waiting" });
  expect(await screen.findByRole("heading", { name: "Agencies and landlords", level: 1 })).toBeInTheDocument();
  const row = (await screen.findByRole("link", { name: "Prime Property Management" })).closest("li")!;
  expect(within(row).getByText("Agency")).toBeInTheDocument();
  expect(within(row).getByText("Active")).toBeInTheDocument();
  expect(within(row).getByText("Waiting")).toBeInTheDocument();
  expect(within(row).getByText("Created 20 Dec 2026")).toBeInTheDocument();
  expect(within(row).getByText("1 admins - 2 staff - 14 properties - 9 active tenancies - 0 live listings")).toBeInTheDocument();
  expect(within(row).getByText("Last team sign-in 22 Dec 2026")).toBeInTheDocument();
  expect(seen[0]).toEqual({ advertising: "waiting", page: "1" });
  expect(screen.getByRole("link", { name: "Waiting to advertise (3)" })).toHaveAttribute("aria-current", "page");
  await userEvent.selectOptions(screen.getByLabelText("Kind"), "Private landlords");
  await vi.waitFor(() => expect(seen.at(-1)).toEqual({ advertising: "waiting", kind: "self_managed", page: "1" }));
  await userEvent.type(screen.getByRole("searchbox", { name: "Search by name, or an admin's exact email" }), "prime");
  await vi.waitFor(() => expect(seen.at(-1)).toMatchObject({ q: "prime" }));
  expect(screen.getByRole("link", { name: "Create an agency" })).toHaveAttribute("href", "/operator/workspaces/new");
});

test("the workspace page shows what the agent stated and warns about a shared name", async () => {
  consoleApi(operatorWorkspace({ same_name_workspaces: 2, redress_scheme: null, redress_number: "", terms_accepted_at: null, listings: [{ slug: "k3J9xQ2mP0aZ", headline: "Bright flat", town: "Leeds", hidden: false }] }));
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces/ws-prime" });
  expect(await screen.findByRole("heading", { name: "Prime Property Management", level: 1 })).toBeInTheDocument();
  const details = screen.getByRole("region", { name: "Details" });
  expect(within(details).getByText("Terms: Not recorded")).toBeInTheDocument();
  expect(within(details).getByText(/2 other workspaces use this name on listings\./)).toBeInTheDocument();
  const stated = screen.getByRole("region", { name: "As stated by the agent" });
  expect(within(stated).getByText("The platform has not checked these.")).toBeInTheDocument();
  expect(within(stated).getAllByText("Not recorded").length).toBeGreaterThan(0);
  expect(within(stated).getByRole("link", { name: "https://prime.example.test/fees" })).toHaveAttribute("rel", "noopener noreferrer");
  expect(within(screen.getByRole("region", { name: "People who run it" })).getByText("emma.carter@example.test")).toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "Counts" })).getByText("Counts only.")).toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "Public listings" })).getByRole("link", { name: /Bright flat/ })).toHaveAttribute("href", "/operator/listings/k3J9xQ2mP0aZ");
  expect(within(screen.getByRole("region", { name: "History" })).getByText("No operator actions yet")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Approve advertising" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Refuse" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Reinstate" })).toBeNull();
});

test("approving needs a reason and sends the name the operator was shown", async () => {
  const { sent } = consoleApi();
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces/ws-prime" });
  await userEvent.click(await screen.findByRole("button", { name: "Approve advertising" }));
  const dialog = await screen.findByRole("dialog", { name: "Approve advertising for Prime Property Management?" });
  expect(within(dialog).getByText(/Its listings can be public from now\. Its admins are emailed\. Only operators see this reason\./)).toBeInTheDocument();
  expect(within(dialog).getByText("At least 10 characters. Do not include personal details.")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
  expect(await within(dialog).findByText("Give a reason of at least 10 characters")).toBeInTheDocument();
  expect(sent).toEqual([]);
  await userEvent.type(within(dialog).getByLabelText(/^Reason/), REASON);
  await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
  expect(await screen.findByText("Done. 2 emails sent.")).toBeInTheDocument();
  expect(sent[0]).toEqual({ path: "/api/v1/operator/workspaces/ws-prime/advertising", body: { decision: "approve", reason: REASON, public_label: "Prime Lettings" } });
  expect(await screen.findByRole("button", { name: "Withdraw approval" })).toBeInTheDocument();
});

test("suspending warns that the admins read the reason", async () => {
  const { sent } = consoleApi(operatorWorkspace({ advertising_status: "approved" }));
  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces/ws-prime" });
  await userEvent.click(await screen.findByRole("button", { name: "Suspend" }));
  const dialog = await screen.findByRole("dialog", { name: "Suspend Prime Property Management?" });
  expect(within(dialog).getByText("Its admins will read this reason.")).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText(/^Reason/), "Reports about adverts taken down twice");
  await userEvent.click(within(dialog).getByRole("button", { name: "Suspend" }));
  await vi.waitFor(() => expect(sent[0]).toEqual({ path: "/api/v1/operator/workspaces/ws-prime/suspend", body: { reason: "Reports about adverts taken down twice" } }));
  expect(await screen.findByRole("button", { name: "Reinstate" })).toBeInTheDocument();
});

test("inviting an admin and creating an agency send their forms", async () => {
  const { sent } = consoleApi();
  const first = renderWithProviders(<AppRoutes />, { route: "/operator/workspaces/ws-prime" });
  await userEvent.click(await screen.findByRole("button", { name: "Invite an admin" }));
  let form = await screen.findByRole("dialog", { name: "Invite an admin to Prime Property Management" });
  expect(within(form).getByText("Use this when an agency has no admin who can sign in. The agency's admins, if any, are told.")).toBeInTheDocument();
  await userEvent.type(within(form).getByLabelText(/^Full name/), "Nia New");
  await userEvent.type(within(form).getByLabelText(/^Email/), "nia@example.test");
  await userEvent.type(within(form).getByLabelText(/^Reason/), "The only admin has left the firm");
  await userEvent.click(within(form).getByRole("button", { name: "Invite admin" }));
  expect(await screen.findByText("Invite sent")).toBeInTheDocument();
  expect(sent[0].body).toEqual({ full_name: "Nia New", email: "nia@example.test", reason: "The only admin has left the firm" });
  first.unmount();

  renderWithProviders(<AppRoutes />, { route: "/operator/workspaces/new" });
  expect(await screen.findByRole("heading", { name: "Create an agency for someone", level: 1 })).toBeInTheDocument();
  expect(screen.getByText("The agency starts waiting to advertise, like any other. The admin is sent an invite.")).toBeInTheDocument();
  for (const [label, value] of [["Agency name", "Harbour Homes"], ["Name shown on listings", "Harbour Homes"], ["Admin's full name", "Hal Harbour"], ["Admin's email", "hal@example.test"], ["Reason", "Asked for by phone, could not sign up"]]) {
    await userEvent.type(screen.getByLabelText(new RegExp(`^${label}`)), value);
  }
  await userEvent.click(screen.getByRole("button", { name: "Create agency" }));
  await vi.waitFor(() => expect(sent.at(-1)?.path).toBe("/api/v1/operator/workspaces"));
  expect(sent.at(-1)?.body).toEqual({ name: "Harbour Homes", public_label: "Harbour Homes", admin_full_name: "Hal Harbour", admin_email: "hal@example.test", reason: "Asked for by phone, could not sign up" });
  expect(await screen.findByRole("heading", { name: "Prime Property Management", level: 1 })).toBeInTheDocument();
});
```

In `src/pages/operator/operator.test.tsx` replace its local `OPERATOR_PERMISSIONS` and `operatorMe` with the fixtures' `OPERATOR_PERMS` and `operatorMe`, and update the test that expects an operator with no membership to land on Reports: they now land on Overview (heading "Overview").

- [ ] **Step 2: Run them and see them fail**

Run: `npx vitest run src/pages/operator`
Expected: FAIL (no `labels` module).

- [ ] **Step 3: Labels, queries and the menu**

Create `src/pages/operator/labels.ts`:

```ts
import type { BadgeTone } from "@/ui";

export const KIND_LABELS: Record<string, string> = { agency: "Agency", self_managed: "Private landlord" };
export const STATUS_LABELS: Record<string, [string, BadgeTone]> = { active: ["Active", "green"], suspended: ["Suspended", "red"] };
export const ADVERTISING_LABELS: Record<string, [string, BadgeTone]> = {
  waiting: ["Waiting", "amber"],
  approved: ["Can advertise", "green"],
  refused: ["Refused", "red"],
};

/** Operator activity (spec 9.10): the audit action to its words. */
export const ACTION_LABELS: Record<string, string> = {
  "operator.workspace_create": "Agency created",
  "operator.advertising_approve": "Advertising approved",
  "operator.advertising_refuse": "Advertising refused",
  "operator.workspace_suspend": "Workspace suspended",
  "operator.workspace_reinstate": "Workspace reinstated",
  "operator.admin_invite": "Admin invited",
  "marketplace.take_down": "Listing taken down",
  "marketplace.restore": "Listing restored",
  "marketplace.dismiss": "Report dismissed",
  "operator.grant": "Operator added",
  "operator.revoke": "Operator removed",
  "operator.account_lookup": "Account looked up",
  "operator.invite_resend": "Invite resent",
};
/** The workspace page's History rows use the short action names the API stores for a workspace. */
export const HISTORY_ACTION_LABELS: Record<string, string> = {
  "workspace.create": "Agency created",
  "advertising.approve": "Advertising approved",
  "advertising.refuse": "Advertising refused",
  "workspace.suspend": "Workspace suspended",
  "workspace.reinstate": "Workspace reinstated",
  "admin.invite": "Admin invited",
};

export const REASON_HINT = "At least 10 characters. Do not include personal details.";

export function validateReason(reason: string): string | undefined {
  const length = reason.trim().length;
  if (length < 10) return "Give a reason of at least 10 characters";
  if (length > 500) return "Use 500 characters or fewer";
  return undefined;
}

export function actionResult(r: { emails_sent: number; emails_failed: number }): string {
  const sent = `${r.emails_sent} ${r.emails_sent === 1 ? "email" : "emails"} sent`;
  return r.emails_failed > 0 ? `Done. ${sent}, ${r.emails_failed} could not be sent.` : `Done. ${sent}.`;
}

export const countsLine = (w: { admins: number; staff: number; properties: number; active_tenancies: number; live_listings: number }) =>
  `${w.admins} admins - ${w.staff} staff - ${w.properties} properties - ${w.active_tenancies} active tenancies - ${w.live_listings} live listings`;
```

**Confirm** the action values in `OperatorWorkspaceOut.history[].action` against migration 0024's `HISTORY_ACTIONS` (B-1) and make the keys of `HISTORY_ACTION_LABELS` equal to that list; the B-8 test shows `"workspace.suspend"` and `"advertising.approve"`.

**Append to `src/pages/operator/queries.ts`** (add `useMutation`, `useQueryClient` and `keepPreviousData` to the imports):

```ts
export type OperatorWorkspace = components["schemas"]["OperatorWorkspaceOut"];
export type WorkspaceFilters = { q?: string; kind?: string; status?: string; advertising?: string; created_days?: number; page: number };

export function useOverview(enabled = true) {
  return useQuery({
    queryKey: [OPERATOR_KEY, "overview"],
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/operator/overview")),
  });
}

export function useOperatorWorkspaces(filters: WorkspaceFilters) {
  return useQuery({
    queryKey: [OPERATOR_KEY, "workspaces", filters],
    placeholderData: keepPreviousData,
    queryFn: async () => unwrap(await api.GET("/api/v1/operator/workspaces", { params: { query: filters as never } })),
  });
}

export function useOperatorWorkspace(workspace_id: string) {
  return useQuery({
    queryKey: [OPERATOR_KEY, "workspace", workspace_id],
    queryFn: async () => unwrap(await api.GET("/api/v1/operator/workspaces/{workspace_id}", { params: { path: { workspace_id } } })),
  });
}

export type WorkspaceAction =
  | { kind: "advertising"; decision: "approve" | "refuse"; reason: string; public_label?: string }
  | { kind: "suspend" | "reinstate"; reason: string }
  | { kind: "admins"; reason: string; email: string; full_name: string };

/** Every operator write on a workspace. The answer carries the workspace as it now is. */
export function useWorkspaceAction(workspace_id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ kind, ...body }: WorkspaceAction) => {
      const params = { path: { workspace_id } };
      if (kind === "advertising") return unwrap(await api.POST("/api/v1/operator/workspaces/{workspace_id}/advertising", { params, body: body as never }));
      if (kind === "suspend") return unwrap(await api.POST("/api/v1/operator/workspaces/{workspace_id}/suspend", { params, body: body as never }));
      if (kind === "reinstate") return unwrap(await api.POST("/api/v1/operator/workspaces/{workspace_id}/reinstate", { params, body: body as never }));
      return unwrap(await api.POST("/api/v1/operator/workspaces/{workspace_id}/admins", { params, body: body as never }));
    },
    onSuccess: async (result) => {
      queryClient.setQueryData([OPERATOR_KEY, "workspace", workspace_id], result.workspace);
      await Promise.all(
        ["workspaces", "overview", "activity"].map((part) => queryClient.invalidateQueries({ queryKey: [OPERATOR_KEY, part] })),
      );
    },
  });
}

export function useCreateAgency() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: { name: string; public_label: string; admin_email: string; admin_full_name: string; reason: string }) =>
      unwrap(await api.POST("/api/v1/operator/workspaces", { body })),
    onSuccess: async (result) => {
      queryClient.setQueryData([OPERATOR_KEY, "workspace", result.workspace.id], result.workspace);
      await queryClient.invalidateQueries({ queryKey: [OPERATOR_KEY] });
    },
  });
}
```

**Edit `src/layout/nav.ts`.** Add `end?: boolean` to the `NavItem` type and replace `OPERATOR_SIDEBAR` with:

```ts
/** The platform operator's console (spec 12, section 9.10), in this order. */
export const OPERATOR_SIDEBAR: NavItem[] = [
  { label: "Overview", to: "/operator", icon: "home", permission: "platform.workspaces.view", end: true },
  { label: "Agencies", to: "/operator/workspaces", icon: "building", permission: "platform.workspaces.view" },
  { label: "Reports", to: "/operator/reports", icon: "alert", permission: "marketplace.reports.view" },
  { label: "Listings", to: "/operator/listings", icon: "search", permission: "marketplace.listings.view" },
  { label: "Accounts", to: "/operator/accounts", icon: "user", permission: "platform.accounts.lookup" },
  { label: "Activity", to: "/operator/activity", icon: "activity", permission: "platform.activity.view" },
  { label: "Operators", to: "/operator/operators", icon: "shield", permission: "platform.operators.manage" },
];
```

**Edit `src/pages/operator/OperatorLayout.tsx`.** Pass `end={item.end}` to the `NavLink`, and change the comment above the component to `/** The platform operator's console: agencies, reports, listings, accounts and its own record; never a workspace's records (spec 12, D30). */`.

**Edit `src/routes.tsx`.** Replace `operatorRoutes()` with:

```tsx
/** Where an operator starts: Overview when they may see it, else the first page they may. */
function OperatorHome() {
  const { canOperate } = useAuth();
  return canOperate("platform.workspaces.view") ? <Overview /> : <Navigate to="/operator/reports" replace />;
}

/** The platform operator's console; OperatorLayout answers "not found" to everyone else. */
function operatorRoutes() {
  return (
    <Route path="/operator" element={<OperatorLayout />}>
      <Route index element={<OperatorHome />} />
      <Route path="workspaces" element={<Workspaces />} />
      <Route path="workspaces/new" element={<CreateAgency />} />
      <Route path="workspaces/:workspaceId" element={<WorkspacePage />} />
      <Route path="reports" element={<ReportsQueue />} />
      <Route path="listings" element={<ListingLookup />} />
      <Route path="listings/:slug" element={<OperatorListing />} />
    </Route>
  );
}
```

and, in the no-membership branch, change the operator's fallback to `<Navigate to="/operator" replace />`. In `src/pages/Profile.tsx` the Platform card's row becomes `<ListRow title="Operator console" subtitle="Agencies, reports and listings on the platform" onClick={() => navigate("/operator")} />`. Each new page starts with its own guard, as the existing ones rely on the API: `if (!canOperate("<its key>")) return <NotFound />;` with `platform.workspaces.view` for Overview, Agencies and the workspace page and `platform.workspaces.manage` for Create an agency.

- [ ] **Step 4: Overview and the Agencies list**

Create `src/pages/operator/Overview.tsx`:

```tsx
import { Link } from "react-router-dom";
import { LoadError, PageHeader, Spinner } from "@/ui";
import { useOverview } from "./queries";

export function Overview() {
  const overview = useOverview();
  if (overview.isPending) return <Spinner />;
  if (overview.error) return <LoadError error={overview.error} thing="the overview" onRetry={() => overview.refetch()} />;
  const o = overview.data;
  const list = "/operator/workspaces";
  const tiles: [string, string, string][] = [
    ["Agencies", `${o.agencies.active} active`, `${list}?kind=agency`],
    ["Private landlords", `${o.landlords.active} active`, `${list}?kind=self_managed`],
    ["Waiting to advertise", String(o.waiting_to_advertise), `${list}?tab=waiting`],
    ["Listings with open reports", String(o.open_report_listings), "/operator/reports"],
    ["New in the last 7 days", String(o.new_7_days), `${list}?created_days=7`],
    ["New in the last 30 days", String(o.new_30_days), `${list}?created_days=30`],
    ["Suspended", String(o.agencies.suspended + o.landlords.suspended), `${list}?tab=suspended`],
  ];
  return (
    <div className="space-y-4">
      <PageHeader title="Overview" />
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {tiles.map(([label, value, to]) => (
          <li key={label}>
            <Link to={to} aria-label={`${label} - ${value}`} className="block rounded-card border border-line bg-white p-4 hover:border-primary">
              <span className="block text-sm text-body">{label}</span>
              <span className="block text-2xl font-bold text-navy">{value}</span>
            </Link>
          </li>
        ))}
      </ul>
      <p className="text-sm text-body">Counts only. Nothing here opens a workspace's records.</p>
    </div>
  );
}
```

Create `src/pages/operator/Workspaces.tsx`. Contract (layout as `ReportsQueue.tsx`):

- Reads its filters from the address: `tab` (`waiting` sends `advertising=waiting`; `suspended` sends `status=suspended`; none sends neither), `kind`, `created_days` (7 or 30 only; anything else is dropped), `page`; the search box is local state, sent as `q` after a 300 ms pause and only from two characters (the same effect as `PeoplePage`). Only the filters that are set are sent, with `page` always, so the first request for `?tab=waiting` is `{ advertising: "waiting", page: 1 }`.
- `PageHeader title="Agencies and landlords"` with the action `<Link to="/operator/workspaces/new">Create an agency</Link>` styled as a button, shown with `canOperate("platform.workspaces.manage")`.
- Tabs as links in `<nav aria-label="Workspaces">`, with `aria-current="page"` on the chosen one: **All** (`/operator/workspaces`), **Waiting to advertise ({n})** (`?tab=waiting`, `n` from `useOverview()`, shown as "Waiting to advertise" until it loads), **Suspended** (`?tab=suspended`). A tab link keeps `kind`.
- A search input of type `search` labelled **Search by name, or an admin's exact email**, and `SelectField` **Kind** with "All" (`""`), "Agencies" (`agency`), "Private landlords" (`self_managed`).
- When `created_days` is set: the line "Created in the last {n} days." with the link **Show all**.
- Each row is an `<li>`: the name as a link to `/operator/workspaces/{id}` (for a private landlord the link text is `owner_name` when there is one, with "Private landlord" as a line under it, otherwise the workspace name), `<Badge tone="gray">{KIND_LABELS[kind]}</Badge>`, the status and advertising badges from `STATUS_LABELS` and `ADVERTISING_LABELS`, then the lines `Created ${formatDate(created_at)}`, `countsLine(w)` and `last_team_sign_in ? "Last team sign-in " + formatDate(...) : "No team sign-in yet"`.
- Empty: `EmptyState title="No workspaces match"`. Previous, "Page x of y", Next as `ReportsQueue.tsx`.

- [ ] **Step 5: The workspace page, its dialogs and Create an agency**

Create `src/pages/operator/WorkspaceDialogs.tsx`:

```tsx
import { useState, type FormEvent, type ReactNode } from "react";
import { fieldErrors } from "@/api/errors";
import { Button, Dialog, FormError, TextArea, TextField, useToast } from "@/ui";
import { actionResult, REASON_HINT, validateReason } from "./labels";
import { useWorkspaceAction, type OperatorWorkspace, type WorkspaceAction } from "./queries";

export type DialogKind = "approve" | "refuse" | "suspend" | "reinstate" | "admin";

const READS = <strong>Its admins will read this reason</strong>;
/** Spec 9.10, word for word. */
const COPY: Record<DialogKind, { title: (name: string) => string; text: ReactNode; button: string }> = {
  approve: {
    title: (n) => `Approve advertising for ${n}?`,
    text: "Its listings can be public from now. Its admins are emailed. Only operators see this reason.",
    button: "Approve",
  },
  refuse: {
    title: (n) => `Refuse advertising for ${n}?`,
    text: <>Its listings stay off the public site. {READS}, so say what they need to change.</>,
    button: "Refuse",
  },
  suspend: {
    title: (n) => `Suspend ${n}?`,
    text: <>Its listings leave the public site at once. Its people can sign in and read, but cannot change anything. <strong>Its admins will read this reason.</strong></>,
    button: "Suspend",
  },
  reinstate: {
    title: (n) => `Reinstate ${n}?`,
    text: "Its people can work again and its listings return if it can advertise. Only operators see this reason.",
    button: "Reinstate",
  },
  admin: {
    title: (n) => `Invite an admin to ${n}`,
    text: "Use this when an agency has no admin who can sign in. The agency's admins, if any, are told.",
    button: "Invite admin",
  },
};

/** One dialog for every operator action on a workspace: each needs a reason (D32). */
export function WorkspaceDialog({ kind, workspace, onClose }: { kind: DialogKind | null; workspace: OperatorWorkspace; onClose: () => void }) {
  const act = useWorkspaceAction(workspace.id);
  const toast = useToast();
  const [reason, setReason] = useState("");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [tried, setTried] = useState(false);
  if (!kind) return null;
  const copy = COPY[kind];
  const close = () => {
    setReason("");
    setFullName("");
    setEmail("");
    setTried(false);
    act.reset();
    onClose();
  };
  const reasonError = tried ? validateReason(reason) : undefined;
  const nameError = tried && kind === "admin" && !fullName.trim() ? "Enter their full name" : undefined;
  const emailMissing = tried && kind === "admin" && !email.trim() ? "Enter their email" : undefined;
  const server = fieldErrors(act.error);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTried(true);
    if (validateReason(reason) || (kind === "admin" && (!fullName.trim() || !email.trim()))) return;
    const text = reason.trim();
    const action: WorkspaceAction =
      kind === "approve"
        ? { kind: "advertising", decision: "approve", reason: text, public_label: workspace.public_label }
        : kind === "refuse"
          ? { kind: "advertising", decision: "refuse", reason: text }
          : kind === "admin"
            ? { kind: "admins", reason: text, email: email.trim(), full_name: fullName.trim() }
            : { kind, reason: text };
    act.mutate(action, {
      onSuccess: (result) => {
        if (kind === "admin") {
          const person = result.workspace.people.find((p) => p.email.toLowerCase() === email.trim().toLowerCase());
          toast.show(person?.state === "active" ? `${person.full_name} was already on the team and is now an admin` : "Invite sent");
        } else {
          toast.show(actionResult(result));
        }
        close();
      },
    });
  };
  return (
    <Dialog open title={copy.title(workspace.name)} onClose={close}>
      <form onSubmit={submit} noValidate className="space-y-3">
        <p className="text-sm text-body">{copy.text}</p>
        {kind === "admin" && (
          <>
            <TextField label="Full name" name="full_name" value={fullName} onChange={setFullName} error={nameError ?? server.full_name} maxLength={200} required />
            <TextField label="Email" name="email" type="email" value={email} onChange={setEmail} error={emailMissing ?? server.email} required />
          </>
        )}
        <TextArea label="Reason" name="reason" value={reason} onChange={setReason} error={reasonError ?? server.reason} hint={REASON_HINT} maxLength={500} rows={3} required />
        <FormError error={server.reason || server.email || server.full_name ? null : act.error} fallback="Could not do that. Please try again." />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={close}>Cancel</Button>
          <Button type="submit" loading={act.isPending}>{copy.button}</Button>
        </div>
      </form>
    </Dialog>
  );
}
```

(The suspend test finds "Its admins will read this reason." as the text of the `<strong>`. A 409 `out-of-date` on approve, "The name shown on listings changed while you were reading. Reload and look again.", is shown by `FormError`; the page then needs a reload, so on that error also call `queryClient.invalidateQueries({ queryKey: [OPERATOR_KEY, "workspace", workspace.id] })` in the mutation's `onError`.)

Create `src/pages/operator/WorkspacePage.tsx`. Contract:

- `const { workspaceId = "" } = useParams(); const w = useOperatorWorkspace(workspaceId);` with Spinner and LoadError; a 404 reads "Not found" through `LoadError`.
- `PageHeader title={w.name} back="/operator/workspaces"`; under it the kind, status and advertising badges as in the list.
- The buttons, by state, in one row, each opening `WorkspaceDialog` with its kind; all need `canOperate("platform.workspaces.manage")`:

| State | Buttons (kind) |
|---|---|
| advertising `waiting` | **Approve advertising** (`approve`), **Refuse** (`refuse`) |
| advertising `approved` | **Withdraw approval** (`refuse`) |
| advertising `refused` | **Approve advertising** (`approve`) |
| status `active` | **Suspend** (`suspend`) |
| status `suspended` | **Reinstate** (`reinstate`) |
| kind `agency` | **Invite an admin** (`admin`) |

- Cards (each a `Card` with the title given, so each is a named region):
  - **Details**: `KeyValue` rows "Agency name" (or "Workspace name" for a private landlord), "Name shown on listings", "Contact email", "Contact phone", "Office address", "Office postcode" (an empty value shows "Not recorded"); then `terms_accepted_at ? "Terms accepted " + formatDate(...) : "Terms: Not recorded"`; and, when `same_name_workspaces > 0`, a warning paragraph with `role="note"`: `<strong>{n} other {n === 1 ? "workspace uses" : "workspaces use"} this name on listings.</strong> Check before approving.`
  - **As stated by the agent** (agencies only): "Redress scheme" (`optionLabel(REDRESS_OPTIONS, w.redress_scheme)` and, when there is a number, ", membership number {n}"), "Client money protection" (`not_recorded`: "Not recorded"; `no_client_money`: "States that it does not hold client money"; `member`: the scheme's label and number), "Fees" (the address as a link with `target="_blank" rel="noopener noreferrer"`, or "Not recorded"), then the line "The platform has not checked these."
  - **People who run it**: one row per `people` entry: name, email, `ROLE_LABELS[role]`, the state badge from `STATE_LABELS` and `STATE_TONES` (`src/pages/people/labels.ts`).
  - **Counts**: `countsLine(w)`, the last team sign-in line, and the footnote "Counts only."
  - **Public listings**: a `LinkRow` to `/operator/listings/{slug}` with the headline, the town and "Live" or "Taken down"; empty "No public listings".
  - **History**: rows `${formatDate(created_at)} - ${HISTORY_ACTION_LABELS[action] ?? action} - ${operator_name} - ${reason}`; empty "No operator actions yet".

Create `src/pages/operator/CreateAgency.tsx`. Contract: `PageHeader title="Create an agency for someone" back="/operator/workspaces"`; the paragraph "The agency starts waiting to advertise, like any other. The admin is sent an invite."; a form with `TextField`s **Agency name** (`name`, max 120), **Name shown on listings** (`public_label`, max 80), **Admin's full name** (`admin_full_name`, max 200), **Admin's email** (`admin_email`, type email) and `TextArea` **Reason** (hint `REASON_HINT`); client checks: every field filled ("Enter the agency's name", "Enter the name shown on listings", "Enter the admin's full name", "Enter the admin's email") and `validateReason`; server errors per field through `cleanFieldErrors` (`src/pages/agency/agencyForm.ts`); button **Create agency**; on success `toast.show(actionResult(result))` and `navigate("/operator/workspaces/" + result.workspace.id, { replace: true })`. Focus goes to the first field in error (`useFocusFirstError`).

- [ ] **Step 6: Run the tests and the gate**

Run: `npx vitest run src/pages/operator src/pages/profile.test.tsx src/layout`, then the frontend gate.
Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add frontend/src
git commit -m "feat(operator-ui): overview, agencies, the workspace page with its actions, create an agency" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task F-8: Operator console, part 2 - Operators, Activity, Accounts

**Files:**

- Create: `src/pages/operator/Operators.tsx`, `src/pages/operator/Activity.tsx`, `src/pages/operator/Accounts.tsx`, `src/pages/operator/console.test.tsx`
- Modify: `src/pages/operator/queries.ts`, `src/routes.tsx`

**Interfaces:**

- Consumes: `GET /api/v1/operator/operators`, `POST /api/v1/operator/operators` (`{email, reason}`; 201, the new list), `POST /api/v1/operator/operators/{user_id}/remove` (`{reason}`; the new list), `GET /api/v1/operator/activity?action=&operator=&page=`, `POST /api/v1/operator/accounts/lookup` (`{email}`), `POST /api/v1/operator/memberships/{membership_id}/resend-invite` (204).
- Produces: `useOperators`, `useAddOperator`, `useRemoveOperator`, `useActivity(filters)`, `useAccountLookup`, `useOperatorResend`; routes `/operator/operators`, `/operator/activity`, `/operator/accounts`.

- [ ] **Step 1: Write the failing tests**

Create `src/pages/operator/console.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { operatorMe } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const YOU = { user_id: "u1", full_name: "Emma Carter", email: "emma.carter@example.test", granted_at: "2026-12-01T09:00:00Z", granted_by: "Command line", is_you: true };
const OLIVE = { user_id: "u-olive", full_name: "Olive Operator", email: "olive@example.test", granted_at: "2026-12-10T09:00:00Z", granted_by: "Emma Carter", is_you: false };
const REASON = "Joined the support rota this week";

beforeEach(() => server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(operatorMe()))));

test("operators are listed with who granted them, and can be added and removed with a reason", async () => {
  const sent: { path: string; body: unknown }[] = [];
  const record = (answer: unknown[], status = 200) =>
    async ({ request }: { request: Request }) => {
      sent.push({ path: new URL(request.url).pathname, body: await request.json() });
      return HttpResponse.json(answer, { status });
    };
  server.use(
    http.get("*/api/v1/operator/operators", () => HttpResponse.json([YOU, OLIVE])),
    http.post("*/api/v1/operator/operators", record([YOU, OLIVE], 201)),
    http.post("*/api/v1/operator/operators/u-olive/remove", record([YOU])),
  );
  renderWithProviders(<AppRoutes />, { route: "/operator/operators" });
  expect(await screen.findByRole("heading", { name: "Operators", level: 1 })).toBeInTheDocument();
  expect(screen.getByText("People who can use this console")).toBeInTheDocument();
  const you = (await screen.findByText("emma.carter@example.test")).closest("li")!;
  expect(within(you).getByText("You")).toBeInTheDocument();
  expect(within(you).getByText("Granted 01 Dec 2026 by command line")).toBeInTheDocument();
  expect(within(you).queryByRole("button", { name: "Remove" })).toBeNull();
  const olive = screen.getByText("olive@example.test").closest("li")!;
  expect(within(olive).getByText("Granted 10 Dec 2026 by Emma Carter")).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "Add an operator" }));
  let dialog = await screen.findByRole("dialog", { name: "Add an operator" });
  expect(within(dialog).getByText("The exact email of someone who has signed in before.")).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText(/^Email/), "olive@example.test");
  await userEvent.type(within(dialog).getByLabelText(/^Reason/), REASON);
  await userEvent.click(within(dialog).getByRole("button", { name: "Add operator" }));
  await vi.waitFor(() => expect(sent[0]).toEqual({ path: "/api/v1/operator/operators", body: { email: "olive@example.test", reason: REASON } }));

  await userEvent.click(within(olive).getByRole("button", { name: "Remove" }));
  dialog = await screen.findByRole("dialog", { name: "Remove Olive Operator as an operator?" });
  expect(within(dialog).getByText("They lose access to this console at once and are emailed.")).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText(/^Reason/), "Left the support rota");
  await userEvent.click(within(dialog).getByRole("button", { name: "Remove operator" }));
  await vi.waitFor(() => expect(sent[1]).toEqual({ path: "/api/v1/operator/operators/u-olive/remove", body: { reason: "Left the support rota" } }));
  await vi.waitFor(() => expect(screen.queryByText("olive@example.test")).toBeNull());
});

test("activity lists what operators did and filters by action and operator", async () => {
  const seen: Record<string, string>[] = [];
  server.use(
    http.get("*/api/v1/operator/operators", () => HttpResponse.json([YOU, OLIVE])),
    http.get("*/api/v1/operator/activity", ({ request }) => {
      seen.push(Object.fromEntries(new URL(request.url).searchParams));
      return HttpResponse.json({
        items: [
          { id: 2, at: "2026-12-22T10:30:00Z", action: "operator.workspace_suspend", operator_name: "Olive Operator", target_type: "workspace", target_id: "ws-prime", target_label: "Prime Property Management", reason: "Reports about adverts" },
          { id: 1, at: "2026-12-01T09:00:00Z", action: "operator.grant", operator_name: null, target_type: "user", target_id: "u1", target_label: "Emma Carter", reason: null },
        ],
        page: 1,
        total: 2,
        total_pages: 1,
      });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/operator/activity" });
  expect(await screen.findByRole("heading", { name: "Operator activity", level: 1 })).toBeInTheDocument();
  expect(screen.getByText("What operators did, newest first")).toBeInTheDocument();
  // A row is one line of text; its target is a link inside the line.
  const rows = () => within(screen.getByRole("main")).getAllByRole("listitem").map((li) => li.textContent);
  await vi.waitFor(() =>
    expect(rows()).toContain("22 Dec 2026, 10:30 - Olive Operator - Workspace suspended - Prime Property Management - Reports about adverts"),
  );
  expect(rows()).toContain("01 Dec 2026, 09:00 - Command line - Operator added - Emma Carter");
  expect(screen.getByRole("link", { name: "Prime Property Management" })).toHaveAttribute("href", "/operator/workspaces/ws-prime");
  await userEvent.selectOptions(screen.getByLabelText("Action"), "Workspace suspended");
  await vi.waitFor(() => expect(seen.at(-1)).toEqual({ action: "operator.workspace_suspend", page: "1" }));
  await userEvent.selectOptions(screen.getByLabelText("Operator"), "Olive Operator");
  await vi.waitFor(() => expect(seen.at(-1)).toEqual({ action: "operator.workspace_suspend", operator: "u-olive", page: "1" }));
});

test("account lookup sends the email in the body and shows only access facts", async () => {
  let body: unknown = null;
  let resent = "";
  server.use(
    http.post("*/api/v1/operator/accounts/lookup", async ({ request }) => {
      body = await request.json();
      expect(new URL(request.url).search).toBe("");
      return HttpResponse.json({
        found: true,
        user_id: "u-lara",
        full_name: "Lara Landlord",
        last_sign_in_at: null,
        erased: false,
        memberships: [
          { membership_id: "m-lara", workspace_id: "ws-prime", workspace_name: "Prime Property Management", workspace_kind: "agency", workspace_status: "suspended", role: "landlord", state: "invite_expired", invited_at: "2026-12-01T09:00:00Z", invite_expires_at: "2026-12-08T09:00:00Z", since: "2026-12-01T09:00:00Z", can_resend: true },
        ],
      });
    }),
    http.post("*/api/v1/operator/memberships/:id/resend-invite", ({ params }) => {
      resent = String(params.id);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/operator/accounts" });
  expect(await screen.findByRole("heading", { name: "Account lookup", level: 1 })).toBeInTheDocument();
  expect(screen.getByText("Type the exact email of the person. Every lookup is recorded.")).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText(/^Email/), "lara@example.test");
  await userEvent.click(screen.getByRole("button", { name: "Look up" }));
  const result = await screen.findByRole("region", { name: "Account found" });
  expect(body).toEqual({ email: "lara@example.test" });
  expect(within(result).getByText("Name: Lara Landlord")).toBeInTheDocument();
  expect(within(result).getByText("Has never signed in")).toBeInTheDocument();
  const row = within(result).getByText("Prime Property Management").closest("li")!;
  expect(within(row).getByText("Landlord")).toBeInTheDocument();
  expect(within(row).getByText("Invite expired")).toBeInTheDocument();
  expect(within(row).getByText("Invite expired 08 Dec 2026")).toBeInTheDocument();
  expect(within(row).getByText("Workspace suspended")).toBeInTheDocument();
  await userEvent.click(within(row).getByRole("button", { name: "Resend invite" }));
  expect(await screen.findByText("Invite sent")).toBeInTheDocument();
  expect(resent).toBe("m-lara");
});

test("an unknown email says so in plain words", async () => {
  server.use(http.post("*/api/v1/operator/accounts/lookup", () => HttpResponse.json({ found: false, memberships: [] })));
  renderWithProviders(<AppRoutes />, { route: "/operator/accounts" });
  await userEvent.type(await screen.findByLabelText(/^Email/), "nobody@example.test");
  await userEvent.click(screen.getByRole("button", { name: "Look up" }));
  const result = await screen.findByRole("region", { name: "No account uses this email." });
  expect(within(result).getByText("The person has never signed in and has not been invited.")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run them and see them fail**

Run: `npx vitest run src/pages/operator/console.test.tsx`
Expected: FAIL (no routes).

- [ ] **Step 3: Write the code**

**Append to `src/pages/operator/queries.ts`:**

```ts
export type Operator = components["schemas"]["OperatorOut"];
export type Account = components["schemas"]["AccountOut"];
const OPERATORS_KEY = [OPERATOR_KEY, "operators"] as const;

export function useOperators(enabled = true) {
  return useQuery({ queryKey: OPERATORS_KEY, enabled, queryFn: async () => unwrap(await api.GET("/api/v1/operator/operators")) });
}

/** Both writes answer the new list, which replaces the cached one. */
export function useAddOperator() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: { email: string; reason: string }) => unwrap(await api.POST("/api/v1/operator/operators", { body })),
    onSuccess: (list) => queryClient.setQueryData(OPERATORS_KEY, list),
  });
}

export function useRemoveOperator() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ user_id, reason }: { user_id: string; reason: string }) =>
      unwrap(await api.POST("/api/v1/operator/operators/{user_id}/remove", { params: { path: { user_id } }, body: { reason } })),
    onSuccess: (list) => queryClient.setQueryData(OPERATORS_KEY, list),
  });
}

export function useActivity(filters: { action?: string; operator?: string; page: number }) {
  return useQuery({
    queryKey: [OPERATOR_KEY, "activity", filters],
    placeholderData: keepPreviousData,
    queryFn: async () => unwrap(await api.GET("/api/v1/operator/activity", { params: { query: filters } })),
  });
}

/** A lookup is a recorded action, so it is a mutation: it runs only when the operator asks. */
export function useAccountLookup() {
  return useMutation({
    mutationFn: async (email: string) => unwrap(await api.POST("/api/v1/operator/accounts/lookup", { body: { email } })),
  });
}

export function useOperatorResend() {
  return useMutation({
    mutationFn: async (membership_id: string) =>
      unwrap(await api.POST("/api/v1/operator/memberships/{membership_id}/resend-invite", { params: { path: { membership_id } } })),
  });
}
```

**Create `src/pages/operator/Operators.tsx`.** Contract:

- Guard `canOperate("platform.operators.manage")`, else `<NotFound />`. `PageHeader title="Operators" subtitle="People who can use this console"` with the action button **Add an operator**.
- One `<li>` per operator: the name, the email, `Granted ${formatDate(granted_at)} by ${granted_by === "Command line" ? "command line" : granted_by}`, `<Badge tone="blue">You</Badge>` on your own row, and the button **Remove** on every other row.
- **Add an operator** dialog (title "Add an operator"): `TextField` **Email** (hint "The exact email of someone who has signed in before."), `TextArea` **Reason** (hint `REASON_HINT`), button **Add operator**; checks: "Enter their email" and `validateReason`; on success close and `toast.show("Operator added")`; a refusal (409 "No account uses this email. The person must sign in once first." or "This person is already an operator.") is shown by `FormError` inside the dialog.
- **Remove** dialog: title `Remove ${full_name} as an operator?`, text "They lose access to this console at once and are emailed.", `TextArea` **Reason**, buttons **Remove operator** and **Cancel**; on success close and `toast.show("Operator removed")`; refusals ("You cannot remove yourself.", "The last operator cannot be removed.") shown by `FormError`.

**Create `src/pages/operator/Activity.tsx`.** Contract:

- Guard `canOperate("platform.activity.view")`. `PageHeader title="Operator activity" subtitle="What operators did, newest first"`.
- Filters kept in the address (`action`, `operator`, `page`): `SelectField` **Action** with "All actions" (`""`) and one option per entry of `ACTION_LABELS` in the order of spec 9.10; `SelectField` **Operator** with "All operators" (`""`) and one option per operator from `useOperators(canOperate("platform.operators.manage"))` (the filter is left out when the operator may not list operators). Only the filters that are set are sent, with `page` always. Changing a filter goes back to page 1.
- Each row is one `<li>` that reads as one line, its parts joined with " - ": `formatDateTime(at)`, `operator_name ?? "Command line"`, `ACTION_LABELS[action] ?? action`, the target and the reason, leaving out a part that is empty. The target is `target_label`, and it is itself a link inside the line when it can be opened: to `/operator/workspaces/{target_id}` when `target_type` is `workspace`, to `/operator/listings/{target_id}` when it is `listing`; otherwise plain text. Build the row as an array of nodes with the " - " separators between them, so the `<li>`'s text content is exactly the line the test expects.
- Empty: `EmptyState title="No actions match"`. Previous, "Page x of y", Next.

**Create `src/pages/operator/Accounts.tsx`.** Contract:

- Guard `canOperate("platform.accounts.lookup")`. `PageHeader title="Account lookup"`; the paragraph "Type the exact email of the person. Every lookup is recorded."; a form with `TextField` **Email** (type email, `autoComplete="off"`) and the button **Look up**; an empty field reads "Enter an email"; a 429 or 422 is shown by `FormError`. The email is never put in the address (no search parameter, no navigation).
- The result is a `<section aria-labelledby>` under the form, replaced on each lookup, with `aria-live="polite"` on its wrapper:
  - Not found: heading **No account uses this email.** and the text "The person has never signed in and has not been invited."
  - Found: heading **Account found**; "Name: {full_name}" (or "Name: Not recorded" when empty); `last_sign_in_at ? "Last signed in: " + formatDate(...) : "Has never signed in"`; "This person's data has been erased." when `erased`; then the heading **Workspaces** and one `<li>` per membership: the workspace name (a link to `/operator/workspaces/{workspace_id}` with `canOperate("platform.workspaces.view")`), `KIND_LABELS[workspace_kind]`, `ROLE_LABELS[role]`, the state badge, `dateLine(m)` from the People labels, "Workspace suspended" when `workspace_status === "suspended"`, and the button **Resend invite** when `can_resend`; with no memberships, "This account does not belong to any workspace."
  - **Resend invite**: `useOperatorResend`, toast "Invite sent" or the API's sentence (for example the 10-minute refusal) as an error toast.

**Edit `src/routes.tsx`.** Import the three pages and add inside the `/operator` route: `<Route path="operators" element={<Operators />} />`, `<Route path="activity" element={<Activity />} />`, `<Route path="accounts" element={<Accounts />} />`.

- [ ] **Step 4: Run the tests and the gate**

Run: `npx vitest run src/pages/operator`, then the frontend gate.
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add frontend/src
git commit -m "feat(operator-ui): operators, operator activity and account lookup" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task F-9: The frontend wording test and the final frontend gate

**Files:**

- Create: `src/pages/agency/onboarding-wording.test.ts`

**Interfaces:**

- Consumes: every file added in F-1 to F-8.
- Produces: a test that fails when a banned word or a dash used as punctuation appears in the new screens.

- [ ] **Step 1: Write the test**

Create `src/pages/agency/onboarding-wording.test.ts`:

```ts
import { readdirSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";

const PAGES = resolve(__dirname, "..");
// What an agency, a landlord or a tenant reads. "approved" is banned here: the app says
// "Can advertise", never that the platform approved anyone.
const AGENCY_FILES = [
  ...["agency", "people"].flatMap((dir) => readdirSync(join(PAGES, dir)).map((f) => join(PAGES, dir, f))),
  resolve(PAGES, "../layout/WorkspaceBanner.tsx"),
].filter((f) => /\.tsx?$/.test(f) && !/\.test\.tsx?$/.test(f));
// What an operator reads. They decide, so "Approve" is their word; the judging words are still out.
const OPERATOR_FILES = readdirSync(join(PAGES, "operator"))
  .filter((f) => /\.tsx?$/.test(f) && !/\.test\.tsx?$/.test(f))
  .map((f) => join(PAGES, "operator", f));

const JUDGING = /\b(verified|verification|compliant|compliance|accredited|regulated|vetted|certified|trusted|guaranteed?)\b/i;
const APPROVED = /\bapproved?\b/i;
const DASH = /[\u2013\u2014]/;

/** The text a person can read: string literals and the text between tags. Code is left out. */
function wording(source: string): string[] {
  const strings = [...source.matchAll(/"([^"\n]*)"|`([^`]*)`/g)].map((m) => m[1] ?? m[2] ?? "");
  const text = [...source.matchAll(/>([^<>{}]+)</g)].map((m) => m[1]);
  return [...strings, ...text].map((s) => s.trim()).filter((s) => /[a-z]/i.test(s) && s.includes(" "));
}

test("the new screens are found", () => {
  expect(AGENCY_FILES.length).toBeGreaterThanOrEqual(15);
  expect(OPERATOR_FILES.length).toBeGreaterThanOrEqual(12);
});

test("no screen judges an agency or uses a dash as punctuation", () => {
  for (const file of [...AGENCY_FILES, ...OPERATOR_FILES]) {
    for (const phrase of wording(readFileSync(file, "utf8"))) {
      expect(JUDGING.test(phrase), `${file}: ${phrase}`).toBe(false);
      expect(DASH.test(phrase), `${file}: ${phrase}`).toBe(false);
    }
  }
});

test("nothing an agency reads says the platform approved it", () => {
  for (const file of AGENCY_FILES) {
    for (const phrase of wording(readFileSync(file, "utf8"))) {
      expect(APPROVED.test(phrase), `${file}: ${phrase}`).toBe(false);
    }
  }
});

test("the check catches what it is for", () => {
  expect(wording('const a = "A verified agent";')).toEqual(["A verified agent"]);
  expect(wording("<p>Your agency is approved to advertise</p>")).toEqual(["Your agency is approved to advertise"]);
  expect(JUDGING.test("A verified agent")).toBe(true);
  expect(APPROVED.test("Your agency is approved to advertise")).toBe(true);
  expect(JUDGING.test("These details are shown on your public listings as stated by you. Property Platform does not check them.")).toBe(false);
  // A state value in code is one word, so it is not wording.
  expect(wording('if (state === "approved") return;')).toEqual([]);
});
```

- [ ] **Step 2: Run it**

Run: `npx vitest run src/pages/agency/onboarding-wording.test.ts`
Expected: PASS. If a phrase fails, change the screen's words to the spec's; do not add an exception. (Two places name the state `approved` only as a single-word value, which `wording()` leaves out by design. The folder `src/pages/people/` also holds the older `EraseDialog.tsx` and `PersonPage.tsx`; if one of their existing sentences trips the test, that sentence is not this sub-project's: list the file in a `NOT_OURS` set with a comment rather than rewording it.)

- [ ] **Step 3: The whole frontend gate, and a look at the screens**

Run: `npm run lint && npm run typecheck && npm test`
Expected: all pass, with no test skipped.

Then, with the local stack of part 03's runbook section running, open each new screen once at a phone width (375 px) and at a desktop width and check: every form can be completed with the keyboard alone; focus moves into each dialog and back to the button that opened it; the first field in error takes focus on a failed submit; each status reads as a word; the People row actions sit under **Actions** on the phone width; the suspended banner is the first thing read on a page. Fix what fails in the task's own file.

- [ ] **Step 4: Commit**

```bash
git add frontend/src
git commit -m "test(onboarding-ui): wording check over the new screens" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```
