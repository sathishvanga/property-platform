# Self-Managing Landlords Plan 2 - Frontend, Docs and E2E Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The React screens for sub-project 3: a signed-in user starts their own workspace and lands in an owner layout (or the MFA setup screen), owners work without any agency wording or agency-only controls, landlords under an agency see who can access each property, and the runbooks and an operator-run e2e cover the self-managed journey.

**Architecture:** Pages talk to the backend only through the typed `openapi-fetch` client (`api`) and `unwrap`, with TanStack Query for server state, as in sub-project 2. The backend tasks are built in parallel, so S-F1 to S-F3 type the new endpoints and fields with a small temporary file, `src/api/pending.ts`, which `src/api/client.ts` merges into the generated `paths` and re-exports as `Me`, `Membership`, `WorkspaceCreated` and `PropertyAccess`. S-F4 regenerates `schema.d.ts` from the merged backend, points those aliases back at the generated components and deletes `pending.ts`. Whether the active workspace is self-managed comes from `agency_kind` on the active membership (`isSelfManaged`), and owner navigation keys off the role `owner_landlord` (role group `owner`). Tests render `AppRoutes` with MSW handlers that match the overview contract exactly.

**Tech Stack:** As sub-project 2: Node 20, React 18.3, TypeScript 5.6, Vite 5.4, Tailwind CSS 3.4, React Router 7, TanStack Query 5, openapi-fetch 0.13 / openapi-typescript 7.4, Vitest 2, Testing Library, MSW 2; Playwright 1.66 for the operator-run e2e. No new npm dependencies.

**Spec:** `docs/superpowers/specs/2026-12-13-self-managing-landlords-design.md` (sections 4 and 6), overview with the binding cross-task contract `docs/superpowers/plans/2026-12-13-self-managing-00-overview.md`. Backend tasks S-B1 to S-B6 are in `2026-12-13-self-managing-01-backend.md`.

## Global Constraints

Everything in the overview's "Global Constraints" and "Spec clarifications adopted by the plan", and through it the Foundation and sub-project 2 constraints, applies. Frontend-specific, carried over from `2026-12-12-properties-02-frontend.md` "Global Constraints":

- Every form uses `noValidate`, validates on submit with the API's limits, shows errors under the field (`aria-describedby`, `aria-invalid="true"`) and moves focus to the first invalid field; 422 field errors land on the matching field, other problems show as a `role="alert"` message (`FormError`).
- Touch targets at least 44 px (`h-11`); single column at 390 px, `md:` layouts at 1280 px; confirmations use `ui/Dialog`.
- Dates display as `14 Mar 2026` (`formatDate`), money as `£1,450` (`formatRent`).
- Copy for owners says "your properties" or the workspace name, never "agency". Defaults are exactly `My properties` (workspace name) and `Private landlord` (name shown on listings).
- Plain British English, no company names, no em dashes in any file. Personal data is never logged to the console.
- Agents never call AWS, never deploy and never run the e2e (S-D1 only type-checks it).

## Conventions for every task

- Run commands from `frontend/` unless stated. Node 20 must be on `PATH` (for example `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"`).
- Tests live next to code, render `<AppRoutes />` through `renderWithProviders` and mock the API with MSW per test. `onUnhandledRequest: "error"` logs and rejects unexpected requests; tests that must prove a request is never made count it in a handler instead (see `owner.test.tsx`).
- Typed fixtures live in `src/test/fixtures.ts`; each task appends its own block.
- Gate for every task: `npx vitest run && npm run lint && npm run typecheck && npm run build`, all pass. S-F4 adds `npm audit --omit=dev`.
- Commits: `git add` explicit paths, Conventional Commits, message ends with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Contract additions

Names this plan adds beyond the overview's frontend contract:

- `src/api/pending.ts` (S-F1, extended in S-F3, deleted in S-F4): `AgencyKind`, `MembershipOut`, `NewMembershipOut`, `MeOut`, `WorkspaceIn`, `WorkspaceOut`, `WorkspaceCreatedOut`, `PropertyAccessMemberOut`, `PropertyAccessOut`, `PendingPaths` (openapi-typescript shaped entries for `POST /api/v1/workspaces` and `GET /api/v1/properties/{property_id}/access`).
- `src/api/client.ts`: `export type WorkspaceCreated` (S-F1) and `export type PropertyAccess` (S-F3), alongside the existing `Me` and `Membership`. App and test code import these four from `@/api/client` only, so S-F4 changes one file.
- `src/auth/workspace.ts` (S-F1): `isSelfManaged(me: Me): boolean` (overview contract), `useSelfManaged(): boolean`, `ownWorkspaceMembership(me: Me | null): Membership | null`, `membershipTitle(m: Membership): string`; S-F2 adds `type WorkspaceWords = { withUs: string; here: string }` and `useWorkspaceWords(): WorkspaceWords`.
- `src/pages/workspaces/StartWorkspace.tsx` (S-F1): `StartWorkspace`, `validateWorkspace(v: { name: string; public_label: string }): FieldErrors`, `DEFAULT_WORKSPACE_NAME = "My properties"`, `DEFAULT_PUBLIC_LABEL = "Private landlord"`. Route `/start-workspace`, reachable with and without an active membership.
- `src/layout/nav.ts`: `ROLE_LABELS.owner_landlord = "Owner"` (S-F1); `RoleGroup` gains `"owner"`, `roleGroup("owner_landlord") === "owner"`, `SIDEBAR.owner`, `MOBILE_TABS.owner`, `COMING_SOON_ROUTES` gains `/people` (S-F2).
- `src/pages/listings/ListingsList.tsx` (route `/listings`, needs `listings.manage`) and `src/pages/tenancies/TenanciesList.tsx` (route `/tenancies`, needs `tenancies.manage`) (S-F2).
- `src/pages/properties/LandlordPicker.tsx` (S-F2): `EMPTY_INVITE`, `useAgencyMembers(enabled = true)`, prop `inviteOnly?: boolean`. `src/pages/tenancies/queries.ts`: `useMembers(enabled = true)`. `src/pages/tenancies/TenantsEditor.tsx`: `newTenantRow(isLead = false, mode = "existing")`, `useCanPickExisting(): boolean`.
- `src/pages/properties/PropertyAccessCard.tsx` (S-F3): `PropertyAccessCard({ propertyId })`, `usePropertyAccess(propertyId)` (query key `["property", propertyId, "access"]`).
- `src/test/fixtures.ts`: `Role` gains `"owner_landlord"`; `meFixture("owner_landlord")` returns a `self_managed` membership named `My properties`; `OWNER_MEMBERSHIP`, `workspaceCreatedFixture()` (S-F1); `propertyAccessFixture()` (S-F3). Default MSW handler `GET */api/v1/properties/:propertyId/access` answers 404 (S-F3).
- `e2e/support/cognito.ts` (S-D1): `freshTotp` is exported.

## Decisions made while planning

1. **Temporary types instead of waiting for the backend.** `pending.ts` intersects `MembershipOut` and `NewMembershipOut` with a required `agency_kind`, and `client.ts` builds `api` as `createClient<paths & PendingPaths>`. `fetchMe` casts its result to `Me` until S-F4. Every test fixture that builds a membership by hand gains `agency_kind` in S-F1, so the regenerated (required) field typechecks in S-F4 without further edits.
2. **Creating a workspace, then the session.** `POST /api/v1/workspaces` (201 `WorkspaceCreatedOut`), then `switchMembership(membership_id)` (which drops cached queries and refetches `/me`), then navigate to `/home`. When the refetched `/me` has `mfa_setup_required: true`, `MainRoutes` already renders `MfaSetup` for every path, so no extra code is needed.
3. **409 `workspace-exists`.** The page refetches `/me`, finds the user's `self_managed` `owner_landlord` membership and switches to it. A 409 of any other type (for example the generic `conflict` retry) is shown as an error. A user who already has their own workspace and opens `/start-workspace` sees "You already manage your own properties" with an "Open your properties" button.
4. **Where "Manage my own properties" appears.** On the no-membership access screen (spec 4.1) and as a Profile settings row when the user has no workspace of their own yet.
5. **Switcher.** The user's own workspace shows as "Your properties" with the workspace name underneath; agency memberships keep "Role · Agency name". The switch toast for it reads "Now viewing your properties".
6. **Owner navigation.** Sidebar: Dashboard, Properties, Listings, Applications, Tenancies, People, Profile. Tabs: Home, Properties, Applications, Tenancies, Profile. There was no listings or tenancies index page, so S-F2 adds two small list pages over the existing `GET /listings` and `GET /tenancies`. There is no people list endpoint in the contract, so `/people` is a "Coming soon" page (like other unbuilt sections). Team stays out of the nav and `/team` shows the existing Forbidden page (owners lack `staff.view`), with owner wording.
7. **Owners cannot list members** (`GET /members` needs `staff.view`). The property form hides the landlord step; the Landlords card's add dialog becomes "Invite a co-owner" with name and email only (clarification 1); the tenancy tenant picker offers "A new person" only, except for rows that already name a person (draft tenancies created by approving an application).
8. **Property creation body in a self-managed workspace** is `{ ...address fields, approval_authority: "landlord", landlord: null }`. `null` is Pydantic's "missing" for an optional field and `"landlord"` is the only authority allowed there, so the body is valid whichever way S-B4 marks the fields (openapi-typescript 7 makes defaulted fields required keys).
9. **Property access card** shows only for role group `landlord` in an `agency` workspace (co-owners in a self-managed workspace are also `landlord`, so the kind check matters). A 404 hides the card and is not retried; other errors are retried once, then shown in the card.

---

### Task S-F1: Start-workspace flow, `isSelfManaged`, switcher label

**Depends on:** overview contract only (S-B1 and S-B2 run in parallel; this task builds against MSW).

**Files:**
- Create: `frontend/src/api/pending.ts`, `frontend/src/auth/workspace.ts`, `frontend/src/pages/workspaces/StartWorkspace.tsx`, `frontend/src/pages/workspaces/start-workspace.test.tsx`
- Modify: `frontend/src/api/client.ts`, `frontend/src/auth/AuthProvider.tsx`, `frontend/src/routes.tsx`, `frontend/src/pages/AccessChanged.tsx`, `frontend/src/pages/Profile.tsx`, `frontend/src/layout/nav.ts`, `frontend/src/test/fixtures.ts`, `frontend/src/pages/access.test.tsx`, `frontend/src/pages/profile.test.tsx`, `frontend/src/pages/apply/apply.test.tsx`, `frontend/src/pages/my-applications.test.tsx`

**Interfaces:**
- Consumes (contract): `POST /api/v1/workspaces` body `WorkspaceIn { name, public_label }` -> 201 `WorkspaceCreatedOut { workspace: WorkspaceOut, membership_id }`; 409 problem `type: "workspace-exists"`; 422 validation. Existing `POST /api/v1/auth/switch-membership` (204) and `GET /api/v1/auth/me` with `memberships[].agency_kind`.
- Produces: everything listed for S-F1 under "Contract additions". Accessible names: button `Manage my own properties`, heading level 1 `Start managing your properties`, fields `Workspace name` and `Name shown on listings`, button `Create workspace`.

- [ ] **Step 1: Add the temporary API types**

Create `frontend/src/api/pending.ts`:
```ts
// Temporary types for the sub-project 3 API (overview "Cross-task contract"). The backend adds these
// in S-B1 to S-B3; S-F4 regenerates schema.d.ts and deletes this file. Do not import it outside src/api.
import type { components } from "./schema";

type S = components["schemas"];
type Json<T> = { "application/json": T };
type NoParams = { query?: never; header?: never; path?: never; cookie?: never };
type Headers = { [name: string]: unknown };
type ValidationError = { headers: Headers; content: Json<S["HTTPValidationError"]> };

export type AgencyKind = "agency" | "self_managed";
export type MembershipOut = S["MembershipOut"] & { agency_kind: AgencyKind };
export type NewMembershipOut = S["NewMembershipOut"] & { agency_kind: AgencyKind };
export type MeOut = Omit<S["MeOut"], "memberships" | "new_memberships"> & {
  memberships: MembershipOut[];
  new_memberships: NewMembershipOut[];
};
export type WorkspaceIn = { name: string; public_label: string };
export type WorkspaceOut = { id: string; name: string; kind: AgencyKind; public_label: string };
export type WorkspaceCreatedOut = { workspace: WorkspaceOut; membership_id: string };

export interface PendingPaths {
  "/api/v1/workspaces": {
    parameters: NoParams;
    get?: never;
    put?: never;
    post: {
      parameters: NoParams;
      requestBody: { content: Json<WorkspaceIn> };
      responses: { 201: { headers: Headers; content: Json<WorkspaceCreatedOut> }; 422: ValidationError };
    };
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
}
```

In `frontend/src/api/client.ts` replace:
```ts
import type { components, paths } from "./schema";

export type Me = components["schemas"]["MeOut"];
export type Membership = components["schemas"]["MembershipOut"];
```
with:
```ts
import type { MeOut, MembershipOut, PendingPaths, WorkspaceCreatedOut } from "./pending";
import type { components, paths } from "./schema";

export type Me = MeOut;
export type Membership = MembershipOut;
export type WorkspaceCreated = WorkspaceCreatedOut;
```
and replace `export const api = createClient<paths>({` with `export const api = createClient<paths & PendingPaths>({`.

In `frontend/src/auth/AuthProvider.tsx`, inside `fetchMe`, replace `  return unwrap(result);` with:
```ts
  // Cast until S-F4 regenerates the schema with agency_kind on memberships.
  return unwrap(result) as Me;
```

- [ ] **Step 2: Fixtures: the owner role, `agency_kind` everywhere**

In `frontend/src/test/fixtures.ts`:

Replace `import type { Me } from "@/api/client";` with `import type { Me, Membership, WorkspaceCreated } from "@/api/client";`.

Replace the `Role` line with:
```ts
export type Role = "agency_admin" | "agency_staff" | "landlord" | "tenant" | "applicant" | "owner_landlord";
```

Replace:
```ts
const PERMS: Record<Role, string[]> = {
  agency_admin: [...AGENCY_PERMS, "audit.view", "personal_data.erase", "staff.invite", "staff.remove"].sort(),
```
with:
```ts
const ADMIN_PERMS = [...AGENCY_PERMS, "audit.view", "personal_data.erase", "staff.invite", "staff.remove"].sort();
const OWNER_EXCLUDED = new Set(["staff.view", "staff.invite", "staff.remove", "properties.set_approval"]);

const PERMS: Record<Role, string[]> = {
  agency_admin: ADMIN_PERMS,
  // Overview contract (S-B1): agency_admin's grants minus the staff and approval keys, plus workspace.manage.
  owner_landlord: [...ADMIN_PERMS.filter((p) => !OWNER_EXCLUDED.has(p)), "workspace.manage"].sort(),
```

In `meFixture`, replace:
```ts
  const membership = {
    id: "00000000-0000-0000-0000-0000000000a1",
    agency_id: "00000000-0000-0000-0000-00000000aa01",
    agency_name: "Prime Property Management",
    role,
  };
```
with:
```ts
  const owner = role === "owner_landlord";
  const membership: Membership = {
    id: "00000000-0000-0000-0000-0000000000a1",
    agency_id: "00000000-0000-0000-0000-00000000aa01",
    agency_name: owner ? "My properties" : "Prime Property Management",
    agency_kind: owner ? "self_managed" : "agency",
    role,
  };
```

Append:
```ts
// ---- Workspaces (S-F1) ----
export const OWNER_MEMBERSHIP: Membership = {
  id: "00000000-0000-0000-0000-0000000000b1",
  agency_id: "00000000-0000-0000-0000-00000000bb01",
  agency_name: "My properties",
  agency_kind: "self_managed",
  role: "owner_landlord",
};

export function workspaceCreatedFixture(overrides: Partial<WorkspaceCreated["workspace"]> = {}): WorkspaceCreated {
  return {
    workspace: { id: OWNER_MEMBERSHIP.agency_id, name: "My properties", kind: "self_managed", public_label: "Private landlord", ...overrides },
    membership_id: OWNER_MEMBERSHIP.id,
  };
}
```

Add `agency_kind` to the hand-built memberships in existing tests (top-level `const` objects need `as const` so the literal type survives):

- `frontend/src/pages/access.test.tsx`: the two `MEMBERSHIPS` entries become
  ```ts
  { id: "m-landlord", agency_id: "a1", agency_name: "Prime Property Management", agency_kind: "agency" as const, role: "landlord" },
  { id: "m-tenant", agency_id: "a2", agency_name: "Riverside Lettings", agency_kind: "agency" as const, role: "tenant" },
  ```
  and the `new_memberships` entry becomes `[{ id: "m-tenant", agency_name: "Riverside Lettings", agency_kind: "agency", role: "tenant" }]`.
- `frontend/src/pages/profile.test.tsx`: the two entries in `TWO` gain `agency_kind: "agency",` after `agency_name`.
- `frontend/src/pages/apply/apply.test.tsx`: `APPLICANT_MEMBERSHIP` gains `agency_kind: "agency" as const,` after `agency_name`.
- `frontend/src/pages/my-applications.test.tsx`: the inline membership gains `agency_kind: "agency",` after `agency_name`.

Run: `npm run typecheck`
Expected: exit 0, no output.

- [ ] **Step 3: Write the failing tests**

Create `frontend/src/pages/workspaces/start-workspace.test.tsx`:
```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { Me } from "@/api/client";
import { isSelfManaged, membershipTitle } from "@/auth/workspace";
import { AppRoutes } from "@/routes";
import { OWNER_MEMBERSHIP, meFixture, workspaceCreatedFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { validateWorkspace } from "./StartWorkspace";

const NO_ACCESS = meFixture("tenant", { memberships: [], active_membership_id: null, permissions: [] });
const OWNER_ACTIVE = meFixture("owner_landlord", { memberships: [OWNER_MEMBERSHIP], active_membership_id: OWNER_MEMBERSHIP.id });

/** /me answers `before` until the switch, then `after`. Records the create and switch bodies. */
function workspaceApi({ before, after, create }: { before: Me; after: Me; create?: () => Response }) {
  const calls = { created: null as unknown, switched: null as unknown, csrf: "" };
  let switched = false;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(switched ? after : before)),
    http.post("*/api/v1/workspaces", async ({ request }) => {
      calls.created = await request.json();
      calls.csrf = request.headers.get("X-CSRF-Token") ?? "";
      return create ? create() : HttpResponse.json(workspaceCreatedFixture(), { status: 201 });
    }),
    http.post("*/api/v1/auth/switch-membership", async ({ request }) => {
      calls.switched = await request.json();
      switched = true;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return calls;
}

test("validateWorkspace mirrors the API limits", () => {
  expect(validateWorkspace({ name: "My properties", public_label: "Private landlord" })).toEqual({});
  expect(validateWorkspace({ name: " ", public_label: "" })).toEqual({
    name: "Enter a workspace name",
    public_label: "Enter the name shown on listings",
  });
  expect(validateWorkspace({ name: "x".repeat(121), public_label: "y".repeat(81) })).toEqual({
    name: "Use 120 characters or fewer",
    public_label: "Use 80 characters or fewer",
  });
});

test("helpers read the active membership's kind", () => {
  expect(isSelfManaged(OWNER_ACTIVE)).toBe(true);
  expect(isSelfManaged(meFixture("agency_admin"))).toBe(false);
  expect(isSelfManaged(NO_ACCESS)).toBe(false);
  expect(membershipTitle(OWNER_MEMBERSHIP)).toBe("Your properties");
  expect(membershipTitle(meFixture("landlord").memberships[0])).toBe("Landlord · Prime Property Management");
});

test("a user with no access starts a workspace from the access screen and lands on the dashboard", async () => {
  const calls = workspaceApi({ before: NO_ACCESS, after: OWNER_ACTIVE });
  renderWithProviders(<AppRoutes />, { route: "/home" });
  await userEvent.click(await screen.findByRole("button", { name: "Manage my own properties" }));
  const heading = await screen.findByRole("heading", { level: 1, name: "Start managing your properties" });
  expect(heading).toHaveFocus();
  expect(screen.getByLabelText("Workspace name")).toHaveValue("My properties");
  expect(screen.getByLabelText("Name shown on listings")).toHaveValue("Private landlord");
  await userEvent.clear(screen.getByLabelText("Workspace name"));
  await userEvent.type(screen.getByLabelText("Workspace name"), "  Carter lettings  ");
  await userEvent.click(screen.getByRole("button", { name: "Create workspace" }));
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  expect(calls.created).toEqual({ name: "Carter lettings", public_label: "Private landlord" });
  expect(calls.csrf).toBe("csrf-test");
  expect(calls.switched).toEqual({ membership_id: OWNER_MEMBERSHIP.id });
  expect(screen.getAllByText("My properties").length).toBeGreaterThan(0);
});

test("when two-factor sign-in is not set up, the setup screen takes over after creating", async () => {
  workspaceApi({ before: NO_ACCESS, after: { ...OWNER_ACTIVE, mfa_setup_required: true, permissions: [] } });
  server.use(http.post("*/api/v1/auth/mfa/setup", () => HttpResponse.json({ secret: "S", otpauth_uri: "otpauth://totp/x?secret=S" })));
  renderWithProviders(<AppRoutes />, { route: "/start-workspace" });
  await userEvent.click(await screen.findByRole("button", { name: "Create workspace" }));
  expect(await screen.findByRole("heading", { name: "Set up two-factor sign-in" })).toBeInTheDocument();
  expect(screen.queryByRole("navigation", { name: "Main" })).toBeNull();
});

test("empty fields are refused before calling the API", async () => {
  const calls = workspaceApi({ before: NO_ACCESS, after: OWNER_ACTIVE });
  renderWithProviders(<AppRoutes />, { route: "/start-workspace" });
  await userEvent.clear(await screen.findByLabelText("Workspace name"));
  await userEvent.clear(screen.getByLabelText("Name shown on listings"));
  await userEvent.click(screen.getByRole("button", { name: "Create workspace" }));
  expect(screen.getByLabelText("Workspace name")).toHaveFocus();
  expect(screen.getByLabelText("Workspace name")).toHaveAccessibleDescription(/Enter a workspace name/);
  expect(screen.getByLabelText("Name shown on listings")).toHaveAttribute("aria-invalid", "true");
  expect(calls.created).toBeNull();
});

test("server validation errors land on the matching field", async () => {
  workspaceApi({
    before: NO_ACCESS,
    after: OWNER_ACTIVE,
    create: () =>
      HttpResponse.json(
        { type: "validation-error", title: "Invalid request", status: 422, errors: [{ loc: ["body", "public_label"], msg: "Use plain text" }] },
        { status: 422 },
      ),
  });
  renderWithProviders(<AppRoutes />, { route: "/start-workspace" });
  await userEvent.click(await screen.findByRole("button", { name: "Create workspace" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Check the highlighted fields and try again.");
  expect(screen.getByLabelText("Name shown on listings")).toHaveAccessibleDescription(/Use plain text/);
});

test("a workspace that already exists is opened instead of failing", async () => {
  let refetched = false;
  const calls = { switched: null as unknown };
  let switched = false;
  server.use(
    http.get("*/api/v1/auth/me", () => {
      if (switched) return HttpResponse.json(OWNER_ACTIVE);
      // The first /me predates the workspace; the refetch after the 409 includes it.
      const me = refetched ? { ...NO_ACCESS, memberships: [OWNER_MEMBERSHIP] } : NO_ACCESS;
      return HttpResponse.json(me);
    }),
    http.post("*/api/v1/workspaces", () => {
      refetched = true;
      return HttpResponse.json(
        { type: "workspace-exists", title: "Conflict", status: 409, detail: "You already have a workspace for your properties" },
        { status: 409 },
      );
    }),
    http.post("*/api/v1/auth/switch-membership", async ({ request }) => {
      calls.switched = await request.json();
      switched = true;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/start-workspace" });
  await userEvent.click(await screen.findByRole("button", { name: "Create workspace" }));
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  expect(calls.switched).toEqual({ membership_id: OWNER_MEMBERSHIP.id });
});

test("other conflicts are shown, not treated as an existing workspace", async () => {
  workspaceApi({
    before: NO_ACCESS,
    after: OWNER_ACTIVE,
    create: () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "Someone else changed this at the same time. Please try again." }, { status: 409 }),
  });
  renderWithProviders(<AppRoutes />, { route: "/start-workspace" });
  await userEvent.click(await screen.findByRole("button", { name: "Create workspace" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Someone else changed this at the same time.");
});

test("a user who already owns a workspace is offered to open it", async () => {
  const calls = workspaceApi({ before: { ...NO_ACCESS, memberships: [OWNER_MEMBERSHIP] }, after: OWNER_ACTIVE });
  renderWithProviders(<AppRoutes />, { route: "/start-workspace" });
  expect(await screen.findByText("You already manage your own properties")).toBeInTheDocument();
  expect(screen.queryByLabelText("Workspace name")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Open your properties" }));
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  expect(calls.switched).toEqual({ membership_id: OWNER_MEMBERSHIP.id });
});

test("the profile links to starting a workspace and the switcher names it", async () => {
  const agencyLandlord = meFixture("landlord");
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(agencyLandlord)));
  const first = renderWithProviders(<AppRoutes />, { route: "/profile" });
  const settings = await screen.findByRole("region", { name: "Settings" });
  expect(within(settings).getByRole("button", { name: /Manage my own properties/ })).toBeInTheDocument();
  first.unmount();

  const both = meFixture("landlord", { memberships: [agencyLandlord.memberships[0], OWNER_MEMBERSHIP] });
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(both)),
    http.post("*/api/v1/auth/switch-membership", () => new HttpResponse(null, { status: 204 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const switcher = await screen.findByRole("region", { name: "Switch role" });
  expect(screen.queryByRole("button", { name: /Manage my own properties/ })).toBeNull();
  await userEvent.click(within(switcher).getByRole("button", { name: /Your properties/ }));
  expect(await screen.findByRole("status")).toHaveTextContent("Now viewing your properties");
});
```

- [ ] **Step 4: Run the tests to verify they fail**

Run: `npx vitest run src/pages/workspaces`
Expected: FAIL, `Failed to resolve import "@/auth/workspace"` (and `./StartWorkspace`).

- [ ] **Step 5: Add the workspace helpers and the role label**

Create `frontend/src/auth/workspace.ts`:
```ts
import type { Me, Membership } from "@/api/client";
import { ROLE_LABELS } from "@/layout/nav";
import { useAuth } from "./AuthProvider";

/** True when the active membership is in a workspace the landlord runs themselves. */
export function isSelfManaged(me: Me): boolean {
  return me.memberships.find((m) => m.id === me.active_membership_id)?.agency_kind === "self_managed";
}

/** isSelfManaged for components: false while signed out. */
export function useSelfManaged(): boolean {
  const { me } = useAuth();
  return me ? isSelfManaged(me) : false;
}

/** The user's own workspace membership, if they have started one. */
export function ownWorkspaceMembership(me: Me | null): Membership | null {
  return me?.memberships.find((m) => m.agency_kind === "self_managed" && m.role === "owner_landlord") ?? null;
}

/** Switcher row text: "Your properties" for the user's own workspace, otherwise role and agency. */
export function membershipTitle(m: Membership): string {
  return m.agency_kind === "self_managed" ? "Your properties" : `${ROLE_LABELS[m.role] ?? m.role} · ${m.agency_name}`;
}
```

In `frontend/src/layout/nav.ts`, in `ROLE_LABELS`, replace `  applicant: "Applicant",` with:
```ts
  applicant: "Applicant",
  owner_landlord: "Owner",
```

- [ ] **Step 6: Build the start-workspace page**

Create `frontend/src/pages/workspaces/StartWorkspace.tsx`:
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api, type Me } from "@/api/client";
import { ApiError, fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { ME_KEY, useAuth } from "@/auth/AuthProvider";
import { ownWorkspaceMembership } from "@/auth/workspace";
import { Button, Card, EmptyState, FormError, TextField, useFocusFirstError } from "@/ui";

export const DEFAULT_WORKSPACE_NAME = "My properties";
export const DEFAULT_PUBLIC_LABEL = "Private landlord";

type Values = { name: string; public_label: string };

export function validateWorkspace(v: Values): FieldErrors {
  const errors: FieldErrors = {};
  if (!v.name.trim()) errors.name = "Enter a workspace name";
  else if (v.name.trim().length > 120) errors.name = "Use 120 characters or fewer";
  if (!v.public_label.trim()) errors.public_label = "Enter the name shown on listings";
  else if (v.public_label.trim().length > 80) errors.public_label = "Use 80 characters or fewer";
  return errors;
}

function isWorkspaceExists(error: unknown): boolean {
  return error instanceof ApiError && error.problem.status === 409 && error.problem.type === "workspace-exists";
}

export function StartWorkspace() {
  const { me, switchMembership } = useAuth();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const formRef = useRef<HTMLFormElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [values, setValues] = useState<Values>({ name: DEFAULT_WORKSPACE_NAME, public_label: DEFAULT_PUBLIC_LABEL });
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);
  useEffect(() => heading.current?.focus(), []);

  const open = useMutation({
    mutationFn: switchMembership,
    onSuccess: () => navigate("/home", { replace: true }),
  });

  const create = useMutation({
    mutationFn: async () => {
      let membershipId: string;
      try {
        const body = { name: values.name.trim(), public_label: values.public_label.trim() };
        membershipId = unwrap(await api.POST("/api/v1/workspaces", { body })).membership_id;
      } catch (error) {
        if (!isWorkspaceExists(error)) throw error;
        // Created earlier (another tab, or a retry after a lost response): open that one instead.
        await queryClient.invalidateQueries({ queryKey: ME_KEY });
        const existing = ownWorkspaceMembership(queryClient.getQueryData<Me | null>(ME_KEY) ?? null);
        if (!existing) throw error;
        membershipId = existing.id;
      }
      // Switching yields the MFA setup session when TOTP is not set up yet; routes then show MfaSetup.
      await switchMembership(membershipId);
    },
    onSuccess: () => navigate("/home", { replace: true }),
  });

  useEffect(() => {
    if (create.error) setAttempt((a) => a + 1);
  }, [create.error]);

  const existing = ownWorkspaceMembership(me);
  const errors: FieldErrors = { ...fieldErrors(create.error), ...clientErrors };
  const set = (key: keyof Values) => (v: string) => setValues((prev) => ({ ...prev, [key]: v }));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateWorkspace(values);
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    create.mutate();
  };

  return (
    <div className="mx-auto max-w-md space-y-4 p-6">
      <h1 ref={heading} tabIndex={-1} className="text-2xl font-bold text-navy outline-none">Start managing your properties</h1>
      {existing && !create.isPending ? (
        <EmptyState
          title="You already manage your own properties"
          text="Open your properties to carry on where you left off."
          action={
            <Button loading={open.isPending} onClick={() => open.mutate(existing.id)}>
              Open your properties
            </Button>
          }
        />
      ) : (
        <form ref={formRef} noValidate onSubmit={submit} className="space-y-4">
          <p className="text-sm text-body">
            Add your properties, publish listings and choose your tenants yourself. You can still use any other access you have.
          </p>
          <Card>
            <div className="space-y-3">
              <TextField
                label="Workspace name"
                name="name"
                value={values.name}
                onChange={set("name")}
                error={errors.name}
                maxLength={120}
                hint="Only you and people you add see this."
                required
              />
              <TextField
                label="Name shown on listings"
                name="public_label"
                value={values.public_label}
                onChange={set("public_label")}
                error={errors.public_label}
                maxLength={80}
                hint="Applicants see this instead of your name."
                required
              />
            </div>
          </Card>
          <p className="text-sm text-body">You will set up two-factor sign-in next if it is not on yet, because you will handle tenants' personal data.</p>
          <FormError error={create.error} fallback="Could not create your workspace. Please try again." />
          <Button type="submit" className="w-full" loading={create.isPending}>
            Create workspace
          </Button>
        </form>
      )}
    </div>
  );
}
```

- [ ] **Step 7: Route it, and link it from the access screen and Profile**

In `frontend/src/routes.tsx`:

Add after the `Welcome` import:
```ts
import { StartWorkspace } from "@/pages/workspaces/StartWorkspace";
```
Replace `  if (!me.active_membership_id) return <AccessChanged />;` with:
```tsx
  if (!me.active_membership_id) {
    return (
      <Routes>
        <Route path="/start-workspace" element={<StartWorkspace />} />
        <Route path="*" element={<AccessChanged />} />
      </Routes>
    );
  }
```
Replace `        <Route path="/mfa-setup" element={<MfaSetup />} />` with:
```tsx
        <Route path="/mfa-setup" element={<MfaSetup />} />
        <Route path="/start-workspace" element={<StartWorkspace />} />
```

In `frontend/src/pages/AccessChanged.tsx`:

Replace `import { ROLE_LABELS } from "@/layout/nav";` with `import { membershipTitle } from "@/auth/workspace";`.
Replace ``                title={`${ROLE_LABELS[m.role] ?? m.role} · ${m.agency_name}`}`` with `                title={membershipTitle(m)}`.
Replace:
```tsx
          text="You don't have access to any agency yet. If an agency sent you a link to apply for a property, open that link again to continue. If you think this is a mistake, contact your agency."
          action={logoutButton}
        />
```
with:
```tsx
          text="You don't have access to any agency yet. If an agency sent you a link to apply for a property, open that link again to continue. If you are a landlord, you can manage your own properties here."
          action={
            <div className="flex w-full flex-col gap-2">
              <Button className="w-full" onClick={() => navigate("/start-workspace")}>
                Manage my own properties
              </Button>
              {logoutButton}
            </div>
          }
        />
```

In `frontend/src/pages/Profile.tsx`:

Add after the `externalRedirect` import:
```ts
import { membershipTitle, ownWorkspaceMembership } from "@/auth/workspace";
```
Replace:
```ts
      const role = me?.memberships.find((m) => m.id === membershipId)?.role ?? "";
      toast.show(`Now viewing as ${ROLE_LABELS[role] ?? role}`);
```
with:
```ts
      const target = me?.memberships.find((m) => m.id === membershipId);
      const role = target?.role ?? "";
      toast.show(target?.agency_kind === "self_managed" ? "Now viewing your properties" : `Now viewing as ${ROLE_LABELS[role] ?? role}`);
```
Replace:
```tsx
              title={`${ROLE_LABELS[m.role] ?? m.role} · ${m.agency_name}`}
              onClick={() => switchTo.mutate(m.id)}
```
with:
```tsx
              title={membershipTitle(m)}
              subtitle={m.agency_kind === "self_managed" ? m.agency_name : undefined}
              onClick={() => switchTo.mutate(m.id)}
```
Replace `        <ListRow title="Two-factor sign-in"` with:
```tsx
        {!ownWorkspaceMembership(me) && (
          <ListRow title="Manage my own properties" subtitle="Let and manage your properties without an agency" onClick={() => navigate("/start-workspace")} />
        )}
        <ListRow title="Two-factor sign-in"
```

- [ ] **Step 8: Run the tests to verify they pass**

Run: `npx vitest run src/pages/workspaces`
Expected: PASS, `Tests  10 passed (10)`.

- [ ] **Step 9: Run the gate**

Run: `npx vitest run && npm run lint && npm run typecheck && npm run build`
Expected: all test files pass (30 files at the time of writing), eslint and `tsc -b` print nothing, `vite build` ends with `built in`.

- [ ] **Step 10: Commit**

```bash
git add frontend/src/api/pending.ts frontend/src/api/client.ts frontend/src/auth/AuthProvider.tsx frontend/src/auth/workspace.ts \
  frontend/src/pages/workspaces/StartWorkspace.tsx frontend/src/pages/workspaces/start-workspace.test.tsx frontend/src/routes.tsx \
  frontend/src/pages/AccessChanged.tsx frontend/src/pages/Profile.tsx frontend/src/layout/nav.ts frontend/src/test/fixtures.ts \
  frontend/src/pages/access.test.tsx frontend/src/pages/profile.test.tsx frontend/src/pages/apply/apply.test.tsx frontend/src/pages/my-applications.test.tsx
git commit -m "feat(frontend): start a self-managed workspace from the access screen or profile

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task S-F2: Owner navigation, owner wording, hidden agency-only controls

**Depends on:** S-F1.

**Files:**
- Create: `frontend/src/pages/listings/ListingsList.tsx`, `frontend/src/pages/tenancies/TenanciesList.tsx`, `frontend/src/pages/owner.test.tsx`
- Modify: `frontend/src/layout/nav.ts`, `frontend/src/auth/workspace.ts`, `frontend/src/routes.tsx`, `frontend/src/pages/Forbidden.tsx`, `frontend/src/pages/Home.tsx`, `frontend/src/pages/applications/ApplicationsList.tsx`, `frontend/src/pages/applications/DecisionPanel.tsx`, `frontend/src/pages/people/PersonPage.tsx`, `frontend/src/pages/people/EraseDialog.tsx`, `frontend/src/pages/tenancies/ActiveManagement.tsx`, `frontend/src/pages/tenancies/queries.ts`, `frontend/src/pages/tenancies/TenantsEditor.tsx`, `frontend/src/pages/tenancies/TenancyNew.tsx`, `frontend/src/pages/properties/PropertyForm.tsx`, `frontend/src/pages/properties/LandlordPicker.tsx`, `frontend/src/pages/properties/AddLandlordDialog.tsx`, `frontend/src/pages/properties/LandlordsCard.tsx`

**Interfaces:**
- Consumes: `useSelfManaged`, `ROLE_LABELS.owner_landlord` (S-F1); `meFixture("owner_landlord")`; existing `GET /listings` (`Page[ListingOut]`), `GET /tenancies` (`Page[TenancyListItem]`), `POST /properties` (clarification 4: in a self-managed workspace a missing or null `landlord` means the owner as primary landlord; `approval_authority` is `landlord`), `POST /properties/{property_id}/landlords` (`LandlordAddIn`, invites by email).
- Produces: everything listed for S-F2 under "Contract additions". Owners never call `GET /members`.

- [ ] **Step 1: Write the failing tests**

Create `frontend/src/pages/owner.test.tsx`:
```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { homePath, roleGroup } from "@/layout/nav";
import { AppRoutes } from "@/routes";
import {
  LANDLORD_JAMES, PROPERTY_LIST, TENANCY_LIST, listingFixture, meFixture, personFixture, propertyFixture, tenancyFixture,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

// Owners lack staff.view, so GET /members would answer 403: no owner screen may call it.
let membersCalls = 0;
afterEach(() => expect(membersCalls).toBe(0));

function signInAsOwner() {
  membersCalls = 0;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("owner_landlord"))),
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/members", () => {
      membersCalls += 1;
      return HttpResponse.json({ type: "forbidden", title: "You don't have permission", status: 403 }, { status: 403 });
    }),
  );
}

test("owners get their own navigation, without Team", async () => {
  signInAsOwner();
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
  const main = screen.getByRole("navigation", { name: "Main" });
  expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual([
    "Dashboard", "Properties", "Listings", "Applications", "Tenancies", "People", "Profile",
  ]);
  const tabs = screen.getByRole("navigation", { name: "Tabs" });
  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Home", "Properties", "Applications", "Tenancies", "Profile"]);
  expect(screen.getByText("Owner")).toBeInTheDocument();
  expect(roleGroup("owner_landlord")).toBe("owner");
  expect(homePath("owner")).toBe("/home");
});

test.each(["/home", "/profile", "/team", "/listings", "/tenancies", "/applications"])("owner copy on %s never says agency", async (route) => {
  signInAsOwner();
  renderWithProviders(<AppRoutes />, { route });
  await screen.findByRole("navigation", { name: "Main" });
  await screen.findByRole("heading", { level: 1 });
  expect(document.body.textContent).not.toMatch(/agency/i);
});

test("owners cannot open the Team page and the profile has no Team link", async () => {
  signInAsOwner();
  const first = renderWithProviders(<AppRoutes />, { route: "/team" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
  expect(screen.getByText("This page is not part of managing your own properties.")).toBeInTheDocument();
  first.unmount();
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const settings = await screen.findByRole("region", { name: "Settings" });
  expect(within(settings).queryByRole("button", { name: /Team/ })).toBeNull();
});

test("the listings page lists every listing and opens its editor", async () => {
  signInAsOwner();
  server.use(
    http.get("*/api/v1/listings", () =>
      HttpResponse.json({ items: [listingFixture({ status: "published", published_at: "2026-12-01T09:00:00Z" })], next_cursor: null }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/listings" });
  const row = await screen.findByRole("link", { name: /Bright two-bed flat near the river/ });
  expect(row).toHaveAttribute("href", "/properties/p-alder/listing");
  expect(within(row).getByText("15 Alder Court, London E14 9XY")).toBeInTheDocument();
  expect(within(row).getByText("£1,450 / month")).toBeInTheDocument();
});

test("the listings page explains how to start when there are none", async () => {
  signInAsOwner();
  renderWithProviders(<AppRoutes />, { route: "/listings" });
  expect(await screen.findByText("No listings yet")).toBeInTheDocument();
});

test("the tenancies page lists tenancies and links to each", async () => {
  signInAsOwner();
  server.use(http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })));
  renderWithProviders(<AppRoutes />, { route: "/tenancies" });
  const row = await screen.findByRole("link", { name: /24 Riverside Apartments/ });
  expect(row).toHaveAttribute("href", "/tenancies/t-riverside");
  expect(within(row).getByText("Sarah Williams")).toBeInTheDocument();
  expect(within(row).getByText("01 Dec 2026 to 30 Nov 2027")).toBeInTheDocument();
});

test("people is not built yet and says so", async () => {
  signInAsOwner();
  renderWithProviders(<AppRoutes />, { route: "/people" });
  expect(await screen.findByRole("heading", { level: 1, name: "People" })).toBeInTheDocument();
  expect(screen.getByText("Coming soon")).toBeInTheDocument();
});

test("landlords and tenants cannot open the lists", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("landlord"))));
  const first = renderWithProviders(<AppRoutes />, { route: "/listings" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
  first.unmount();
  renderWithProviders(<AppRoutes />, { route: "/tenancies" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});

test("the property form has no landlord or approval step; the owner is the landlord and decides", async () => {
  signInAsOwner();
  let body: Record<string, unknown> = {};
  server.use(
    http.post("*/api/v1/properties", async ({ request }) => {
      body = (await request.json()) as Record<string, unknown>;
      return HttpResponse.json(propertyFixture({ id: "p-new", address_line1: "15 Alder Court" }), { status: 201 });
    }),
    http.get("*/api/v1/properties/p-new", () => HttpResponse.json(propertyFixture({ id: "p-new", address_line1: "15 Alder Court" }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/new" });
  await screen.findByRole("heading", { level: 1, name: "Add property" });
  expect(screen.queryByLabelText("Who decides applications")).toBeNull();
  expect(screen.queryByLabelText("How to add the landlord")).toBeNull();
  expect(screen.queryByRole("region", { name: "Landlord and applications" })).toBeNull();
  expect(screen.getByLabelText("Your reference (optional)")).toHaveAccessibleDescription("Your own reference for this property.");
  await userEvent.type(screen.getByLabelText("Address line 1"), "15 Alder Court");
  await userEvent.type(screen.getByLabelText("Town or city"), "London");
  await userEvent.type(screen.getByLabelText("Postcode"), "e14 9xy");
  await userEvent.click(screen.getByRole("button", { name: "Add property" }));
  expect(await screen.findByRole("heading", { level: 1, name: "15 Alder Court" })).toBeInTheDocument();
  expect(body).toMatchObject({ address_line1: "15 Alder Court", town: "London", postcode: "E14 9XY", landlord: null, approval_authority: "landlord" });
});

test("owners invite a co-owner from the Landlords card by name and email", async () => {
  signInAsOwner();
  let body: unknown = null;
  server.use(
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture({ landlords: [{ ...LANDLORD_JAMES, full_name: "Emma Carter" }] }))),
    http.post("*/api/v1/properties/p-riverside/landlords", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(propertyFixture(), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  await userEvent.click(await screen.findByRole("button", { name: "Invite co-owner" }));
  const dialog = screen.getByRole("dialog", { name: "Invite a co-owner" });
  expect(within(dialog).queryByLabelText("How to add the landlord")).toBeNull();
  await userEvent.click(within(dialog).getByRole("button", { name: "Send invitation" }));
  expect(within(dialog).getByLabelText("Landlord's full name")).toHaveFocus();
  await userEvent.type(within(dialog).getByLabelText("Landlord's full name"), "Noah Bennett");
  await userEvent.type(within(dialog).getByLabelText("Landlord's email"), "noah@example.test");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send invitation" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Co-owner invited");
  expect(body).toEqual({ user_id: null, invite: { full_name: "Noah Bennett", email: "noah@example.test" } });
});

test("a new tenancy invites tenants by email because owners cannot list members", async () => {
  signInAsOwner();
  server.use(
    http.get("*/api/v1/properties/p-alder", () =>
      HttpResponse.json(propertyFixture({ id: "p-alder", address_line1: "15 Alder Court", postcode: "E14 9XY", occupancy: "vacant", current_tenancy: null })),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/new?property=p-alder" });
  expect(await screen.findByRole("heading", { level: 1, name: "New tenancy" })).toBeInTheDocument();
  const who = screen.getByLabelText("Who");
  expect(within(who).getAllByRole("option").map((o) => o.textContent)).toEqual(["A new person (invited when the tenancy starts)"]);
  expect(screen.getByLabelText("Full name")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Add tenant" }));
  expect(screen.getAllByLabelText("Email")).toHaveLength(2);
});

test("person records and erasure use owner wording", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("owner_landlord"))),
    http.get("*/api/v1/people/u-amelia", () => HttpResponse.json(personFixture({ can_erase: false, erase_blockers: ["active_tenancy", "other_agency"] }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  expect(await screen.findByRole("region", { name: "Access to your properties" })).toBeInTheDocument();
  const section = screen.getByRole("region", { name: "Personal data" });
  expect(within(section).getByText("They have an active tenancy at your properties.")).toBeInTheDocument();
  expect(within(section).getByText("They also have access to properties managed by someone else.")).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/agency/i);
});

test("the erase dialog names the owner's properties", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("owner_landlord"))),
    http.get("*/api/v1/people/u-amelia", () => HttpResponse.json(personFixture())),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  await userEvent.click(await screen.findByRole("button", { name: "Erase personal data" }));
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByText("Their access to your properties ends and their sign-in account is disabled.")).toBeInTheDocument();
});

test("the applications page tells owners they decide", async () => {
  signInAsOwner();
  renderWithProviders(<AppRoutes />, { route: "/applications" });
  expect(await screen.findByText("You decide every application for your properties.")).toBeInTheDocument();
});

test("a draft tenancy from an approved application names its existing tenant without agency wording", async () => {
  signInAsOwner();
  server.use(http.get("*/api/v1/tenancies/t-draft", () => HttpResponse.json(tenancyFixture({ id: "t-draft", status: "draft" }))));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-draft" });
  const who = await screen.findByLabelText("Who");
  expect(within(who).getAllByRole("option").map((o) => o.textContent)).toEqual([
    "Someone already on the platform",
    "A new person (invited when the tenancy starts)",
  ]);
  expect(document.body.textContent).not.toMatch(/agency/i);
});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `npx vitest run src/pages/owner.test.tsx`
Expected: FAIL. Among others: the nav test gets the agency sidebar (`"Agreements"`, `"Finance"`...), the copy tests find "agency", `/listings` and `/tenancies` show "Page not found", the property form still shows "Who decides applications", and `membersCalls` is above 0.

- [ ] **Step 3: Owner navigation and the two list pages**

In `frontend/src/layout/nav.ts`:

Replace the `RoleGroup` line with:
```ts
export type RoleGroup = "agency" | "owner" | "landlord" | "tenant" | "applicant";
```
In `roleGroup`, replace:
```ts
  if (role === "applicant") return "applicant";
  return "agency";
```
with:
```ts
  if (role === "applicant") return "applicant";
  if (role === "owner_landlord") return "owner";
  return "agency";
```
In `MOBILE_TABS`, insert before `  landlord: [`:
```ts
  owner: [
    { label: "Home", to: "/home", icon: "home" },
    { label: "Properties", to: "/properties", icon: "building" },
    { label: "Applications", to: "/applications", icon: "users" },
    { label: "Tenancies", to: "/tenancies", icon: "file" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
```
In `SIDEBAR`, insert before `  landlord: [`:
```ts
  // Self-managing landlords: no Team (co-owners are added from a property's Landlords card).
  owner: [
    { label: "Dashboard", to: "/home", icon: "home" },
    { label: "Properties", to: "/properties", icon: "building" },
    { label: "Listings", to: "/listings", icon: "photo" },
    { label: "Applications", to: "/applications", icon: "users" },
    { label: "Tenancies", to: "/tenancies", icon: "file" },
    { label: "People", to: "/people", icon: "team" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
```
In `COMING_SOON_ROUTES`, replace `  { path: "/support", title: "Support" },` with:
```ts
  { path: "/support", title: "Support" },
  { path: "/people", title: "People" },
```

Create `frontend/src/pages/listings/ListingsList.tsx`:
```tsx
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatRent } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, EmptyState, LinkRow, PageHeader, Spinner, StatusBadge } from "@/ui";
import { Forbidden } from "../Forbidden";

type ListingOut = components["schemas"]["ListingOut"];

export function ListingsList() {
  const { can } = useAuth();
  if (!can("listings.manage")) return <Forbidden />;
  return <ListingsListBody />;
}

function ListingsListBody() {
  const list = useCursorList<ListingOut>(["listings", "all"], async (cursor) =>
    unwrap(await api.GET("/api/v1/listings", { params: { query: { cursor: cursor ?? undefined, limit: 25 } } })),
  );
  return (
    <div className="space-y-4">
      <PageHeader title="Listings" subtitle="Create a listing from a vacant property's page." />
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <EmptyState title="Couldn't load listings" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState title="No listings yet" text="Open a vacant property and choose Create listing to advertise it." />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((l) => (
              <li key={l.id}>
                <LinkRow
                  to={`/properties/${l.property_id}/listing`}
                  icon="photo"
                  title={l.headline}
                  lines={[l.property_address, formatRent(l.rent_pence, l.rent_frequency)]}
                  badge={<StatusBadge status={l.status} />}
                />
              </li>
            ))}
          </ul>
          {list.error != null && (
            <p role="alert" className="mt-3 text-sm font-semibold text-red-700">
              Couldn't load more listings. {errorText(list.error, "Please try again.")}
            </p>
          )}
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

Create `frontend/src/pages/tenancies/TenanciesList.tsx`:
```tsx
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatRent } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, EmptyState, LinkRow, PageHeader, Spinner, StatusBadge } from "@/ui";
import { Forbidden } from "../Forbidden";
import { termText } from "./queries";

type TenancyListItem = components["schemas"]["TenancyListItem"];

export function TenanciesList() {
  const { can } = useAuth();
  if (!can("tenancies.manage")) return <Forbidden />;
  return <TenanciesListBody />;
}

function TenanciesListBody() {
  const list = useCursorList<TenancyListItem>(["tenancies", "all"], async (cursor) =>
    unwrap(await api.GET("/api/v1/tenancies", { params: { query: { cursor: cursor ?? undefined, limit: 25 } } })),
  );
  return (
    <div className="space-y-4">
      <PageHeader title="Tenancies" />
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <EmptyState title="Couldn't load tenancies" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState title="No tenancies yet" text="Approving an application creates a draft tenancy. You can also create one from a property's page." />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((t) => (
              <li key={t.id}>
                <LinkRow
                  to={`/tenancies/${t.id}`}
                  icon="file"
                  title={t.property_address}
                  lines={[t.lead_tenant_name ?? "No lead tenant yet", termText(t, formatDate), formatRent(t.rent_pence, t.rent_frequency)]}
                  badge={<StatusBadge status={t.status} />}
                />
              </li>
            ))}
          </ul>
          {list.error != null && (
            <p role="alert" className="mt-3 text-sm font-semibold text-red-700">
              Couldn't load more tenancies. {errorText(list.error, "Please try again.")}
            </p>
          )}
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

In `frontend/src/routes.tsx`, add after the `ListingEditor` import `import { ListingsList } from "@/pages/listings/ListingsList";`, after the `MyTenancy` import `import { TenanciesList } from "@/pages/tenancies/TenanciesList";`, and replace `        <Route path="/tenancies/new" element={<TenancyNew />} />` with:
```tsx
        <Route path="/listings" element={<ListingsList />} />
        <Route path="/tenancies" element={<TenanciesList />} />
        <Route path="/tenancies/new" element={<TenancyNew />} />
```

- [ ] **Step 4: Owner wording**

In `frontend/src/auth/workspace.ts`, insert before `/** The user's own workspace membership`:
```ts
export type WorkspaceWords = { withUs: string; here: string };

/** Wording that names the organisation: owners never see "agency" (overview global constraints). */
export function useWorkspaceWords(): WorkspaceWords {
  return useSelfManaged()
    ? { withUs: "at your properties", here: "your properties" }
    : { withUs: "with your agency", here: "this agency" };
}

```

Replace the whole of `frontend/src/pages/Forbidden.tsx` with:
```tsx
import { Link } from "react-router-dom";
import { useSelfManaged } from "@/auth/workspace";

export function Forbidden() {
  const selfManaged = useSelfManaged();
  return (
    <div className="space-y-3 py-10 text-center">
      <h1 className="text-2xl font-bold text-navy">You don't have access to this page</h1>
      <p className="text-sm text-body">
        {selfManaged ? "This page is not part of managing your own properties." : "If you think you should, ask your agency admin."}
      </p>
      <Link className="text-sm font-semibold text-primary" to="/home">Go to home</Link>
    </div>
  );
}
```

`frontend/src/pages/Home.tsx`: add `import { useSelfManaged } from "@/auth/workspace";` after the `useAuth` import; in `Home`, add `  const selfManaged = useSelfManaged();` after the `useAuth()` line; replace the "What you can do now" paragraph with:
```tsx
        <p className="text-sm text-body">
          {selfManaged
            ? "Add your properties, publish listings, choose tenants and run tenancies from the menu."
            : "Manage your profile and sign-in security. Agency admins can invite their team, landlords and tenants."}
        </p>
```

`frontend/src/pages/applications/ApplicationsList.tsx`: replace `  return <ApplicationsListBody landlordView={group === "landlord"} />;` with `  return <ApplicationsListBody landlordView={group === "landlord"} ownerView={group === "owner"} />;`; replace `function ApplicationsListBody({ landlordView }: { landlordView: boolean }) {` with `function ApplicationsListBody({ landlordView, ownerView }: { landlordView: boolean; ownerView: boolean }) {`; replace the approval authority text:
```tsx
            {landlordView
              ? "You decide applications for your properties unless you have let the agency decide."
              : "Agency approval applies only where the landlord has delegated it."}
```
with:
```tsx
            {ownerView
              ? "You decide every application for your properties."
              : landlordView
                ? "You decide applications for your properties unless you have let the agency decide."
                : "Agency approval applies only where the landlord has delegated it."}
```

`frontend/src/pages/applications/DecisionPanel.tsx`: add `import { useSelfManaged } from "@/auth/workspace";` after the `useAuth` import; add `  const selfManaged = useSelfManaged();` after `  const { can } = useAuth();`; replace `      setReasonError("Enter the reason for rejecting. Only your agency and the landlord see it.");` with:
```tsx
      setReasonError(
        selfManaged
          ? "Enter the reason for rejecting. Only you and the property's landlords see it."
          : "Enter the reason for rejecting. Only your agency and the landlord see it.",
      );
```

`frontend/src/pages/people/PersonPage.tsx`: add `import { useSelfManaged } from "@/auth/workspace";` after the `useAuth` import; after the `BLOCKERS` object add:
```ts

// Owners never see "agency" (overview global constraints); staff_member cannot occur in their workspace.
const OWNER_BLOCKERS: Record<string, string> = {
  ...BLOCKERS,
  active_tenancy: "They have an active tenancy at your properties.",
  other_agency: "They also have access to properties managed by someone else.",
};
```
In `PersonalDataCard`, after `  const [open, setOpen] = useState(false);` add `  const blockers = useSelfManaged() ? OWNER_BLOCKERS : BLOCKERS;` and replace `{BLOCKERS[b] ?? b}` with `{blockers[b] ?? b}`. In `PersonBody`, add `  const selfManaged = useSelfManaged();` as its first line, and replace `        <Card title="Access in this agency">` with `        <Card title={selfManaged ? "Access to your properties" : "Access in this agency"}>`.

`frontend/src/pages/people/EraseDialog.tsx`: add `import { useWorkspaceWords } from "@/auth/workspace";` after the `unwrap` import; add `  const words = useWorkspaceWords();` as the first line of `EraseDialog`; replace `            <li>Their access to this agency ends and their sign-in account is disabled.</li>` with `            <li>Their access to {words.here} ends and their sign-in account is disabled.</li>`.

`frontend/src/pages/tenancies/ActiveManagement.tsx`: add `import { useWorkspaceWords } from "@/auth/workspace";` after the `@/api/errors` import; add `  const words = useWorkspaceWords();` as the first line of `EndCard`; replace both occurrences of ` with your agency` in `EndCard` so the two sentences read:
```tsx
      <p className="text-sm text-body">Tenants lose access when they have no other active tenancy {words.withUs}.</p>
```
```tsx
            This can't be undone. Tenants who have no other active tenancy {words.withUs} lose access straight away.
```

- [ ] **Step 5: The property form in a self-managed workspace (clarification 4)**

In `frontend/src/pages/properties/PropertyForm.tsx`:

Add `import { useSelfManaged } from "@/auth/workspace";` after the `useAuth` import. After `type PropertyUpdate = components["schemas"]["PropertyUpdate"];` add:
```ts
// Until S-F4 regenerates the schema, PropertyIn.landlord cannot be null (S-B4 makes it optional).
type PropertyCreateIn = Omit<PropertyIn, "landlord"> & { landlord: PropertyIn["landlord"] | null };
```
In `PropertyForm`, after `  const toast = useToast();` add:
```ts
  // Clarification 4: in the owner's own workspace the owner is the landlord and always decides.
  const selfManaged = useSelfManaged();
```
Replace:
```ts
        const body: PropertyIn = {
          ...baseBody(values),
          approval_authority: values.approval_authority as PropertyIn["approval_authority"],
          landlord: landlordBody(landlord),
        };
        return unwrap(await api.POST("/api/v1/properties", { body }));
```
with:
```ts
        // Self-managed (clarification 4): no landlord means "the owner as primary landlord", and the
        // owner always decides. Explicit values keep the body valid whichever way the regenerated type
        // marks these fields.
        const body: PropertyCreateIn = selfManaged
          ? { ...baseBody(values), approval_authority: "landlord", landlord: null }
          : {
              ...baseBody(values),
              approval_authority: values.approval_authority as PropertyIn["approval_authority"],
              landlord: landlordBody(landlord),
            };
        return unwrap(await api.POST("/api/v1/properties", { body: body as PropertyIn }));
```
Replace `...(mode === "create" ? validateLandlord(landlord, "landlord") : {})` with `...(mode === "create" && !selfManaged ? validateLandlord(landlord, "landlord") : {})`.
Replace `hint="Your agency's own reference for this property." />` with `hint={selfManaged ? "Your own reference for this property." : "Your agency's own reference for this property."} />`.
Replace `      {mode === "create" && (` (the line before `<Card title="Landlord and applications">`) with `      {mode === "create" && !selfManaged && (`.

- [ ] **Step 6: Pickers that do not need the members list**

In `frontend/src/pages/properties/LandlordPicker.tsx`:

After `export const EMPTY_LANDLORD: LandlordChoice = { mode: "existing", userId: "" };` add:
```ts
type InviteChoice = Extract<LandlordChoice, { mode: "invite" }>;
export const EMPTY_INVITE: InviteChoice = { mode: "invite", fullName: "", email: "" };
```
Replace:
```ts
export function useAgencyMembers() {
  return useQuery({
    queryKey: ["members", "all"],
```
with:
```ts
/** Reads GET /members, which needs staff.view: owners do not hold it, so they pass enabled=false. */
export function useAgencyMembers(enabled = true) {
  return useQuery({
    queryKey: ["members", "all"],
    enabled,
```
Replace everything from `export function LandlordPicker({` to the end of the file with:
```tsx
export function LandlordPicker({
  value, onChange, errors, prefix, excludeUserIds = [], inviteOnly = false,
}: {
  value: LandlordChoice;
  onChange: (c: LandlordChoice) => void;
  errors: FieldErrors;
  prefix: string;
  excludeUserIds?: string[];
  /** Owners cannot list members (no staff.view): they can only invite, by name and email. */
  inviteOnly?: boolean;
}) {
  const members = useAgencyMembers(!inviteOnly);
  const p = prefix ? `${prefix}.` : "";
  const landlords = (members.data ?? []).filter(
    (m) => m.role === "landlord" && m.status !== "removed" && !excludeUserIds.includes(m.user_id),
  );
  const placeholder = members.isPending ? "Loading landlords" : members.isError ? "Landlords unavailable" : landlords.length > 0 ? "Choose a landlord" : "No landlords yet - invite one instead";
  if (inviteOnly) {
    return (
      <fieldset className="space-y-3">
        <legend className="text-sm font-semibold text-navy">Landlord</legend>
        <InviteFields value={value.mode === "invite" ? value : EMPTY_INVITE} onChange={onChange} errors={errors} p={p} />
      </fieldset>
    );
  }
  return (
    <fieldset className="space-y-3">
      <legend className="text-sm font-semibold text-navy">Landlord</legend>
      <SelectField
        label="How to add the landlord"
        name={`${p}mode`}
        value={value.mode}
        onChange={(mode) => onChange(mode === "invite" ? EMPTY_INVITE : EMPTY_LANDLORD)}
        options={[
          { value: "existing", label: "Choose an existing landlord" },
          { value: "invite", label: "Invite a new landlord" },
        ]}
      />
      {members.isError && value.mode === "existing" && (
        <p role="alert" className="text-sm font-medium text-red-700">
          Could not load your landlords. Try again later, or invite a new landlord instead.
        </p>
      )}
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
        <InviteFields value={value} onChange={onChange} errors={errors} p={p} />
      )}
    </fieldset>
  );
}

function InviteFields({ value, onChange, errors, p }: { value: InviteChoice; onChange: (c: LandlordChoice) => void; errors: FieldErrors; p: string }) {
  return (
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
  );
}
```

In `frontend/src/pages/properties/AddLandlordDialog.tsx`:

Add `import { useSelfManaged } from "@/auth/workspace";` after the `@/api/errors` import; change the `./LandlordPicker` import to start `import { EMPTY_INVITE, EMPTY_LANDLORD, LandlordPicker,`. Replace `  const [choice, setChoice] = useState<LandlordChoice>(EMPTY_LANDLORD);` with:
```ts
  // Clarification 1: in the owner's own workspace a co-owner is invited by email as a landlord of this property.
  const selfManaged = useSelfManaged();
  const empty = selfManaged ? EMPTY_INVITE : EMPTY_LANDLORD;
  const [choice, setChoice] = useState<LandlordChoice>(empty);
```
Replace `      toast.show("Landlord added");` with `      toast.show(selfManaged ? "Co-owner invited" : "Landlord added");`; in `close()` replace `    setChoice(EMPTY_LANDLORD);` with `    setChoice(empty);`; replace `    <Dialog open={open} title="Add a landlord" onClose={close}>` with `    <Dialog open={open} title={selfManaged ? "Invite a co-owner" : "Add a landlord"} onClose={close}>`; after `          excludeUserIds={property.landlords.map((l) => l.user_id)}` add `          inviteOnly={selfManaged}`; replace `          <Button type="submit" loading={add.isPending}>Add landlord</Button>` with `          <Button type="submit" loading={add.isPending}>{selfManaged ? "Send invitation" : "Add landlord"}</Button>`.

In `frontend/src/pages/properties/LandlordsCard.tsx`: add `import { useSelfManaged } from "@/auth/workspace";` after the `useAuth` import; add `  const selfManaged = useSelfManaged();` after `  const { can } = useAuth();`; replace `<Button variant="secondary" className="mt-3 w-full md:w-auto" onClick={() => setAdding(true)}>Add landlord</Button>` with:
```tsx
<Button variant="secondary" className="mt-3 w-full md:w-auto" onClick={() => setAdding(true)}>
            {selfManaged ? "Invite co-owner" : "Add landlord"}
          </Button>
```

In `frontend/src/pages/tenancies/queries.ts` replace:
```ts
export function useMembers() {
  return useQuery({
    queryKey: ["members", "first100"],
```
with:
```ts
/** GET /members needs staff.view; owners do not hold it and pass enabled=false. */
export function useMembers(enabled = true) {
  return useQuery({
    queryKey: ["members", "first100"],
    enabled,
```

In `frontend/src/pages/tenancies/TenantsEditor.tsx`:

Add after the `@/api/errors` type import:
```ts
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
```
Replace `newTenantRow` with:
```ts
export function newTenantRow(isLead = false, mode: TenantRow["mode"] = "existing"): TenantRow {
  rowCounter += 1;
  return { key: `row-${rowCounter}`, mode, userId: "", fullName: "", email: "", isLead };
}

/** Choosing an existing person reads GET /members (staff.view). Without it, new rows start as "a new person". */
export function useCanPickExisting(): boolean {
  return useAuth().can("staff.view");
}
```
In `TenantsEditor`, replace `  const members = useMembers();` with:
```ts
  const canPick = useCanPickExisting();
  const existingLabel = useSelfManaged() ? "Someone already on the platform" : "Someone already in the agency";
  const members = useMembers(canPick);
```
Replace `label: members.isPending ? "Loading people" : "Choose a person"` with `label: canPick && members.isPending ? "Loading people" : "Choose a person"`.
Replace `                { value: "existing", label: "Someone already in the agency" },` with:
```tsx
                ...(canPick || r.mode === "existing" ? [{ value: "existing", label: existingLabel }] : []),
```
Replace `onClick={() => onChange([...rows, newTenantRow(rows.length === 0)])}` with `onClick={() => onChange([...rows, newTenantRow(rows.length === 0, canPick ? "existing" : "new")])}`.

In `frontend/src/pages/tenancies/TenancyNew.tsx`: change the `./TenantsEditor` import to `import { TenantsEditor, newTenantRow, useCanPickExisting, toTenantIn, validateTenants, type TenantRow } from "./TenantsEditor";` and replace `  const [rows, setRows] = useState<TenantRow[]>(() => [newTenantRow(true)]);` with:
```ts
  const canPick = useCanPickExisting();
  const [rows, setRows] = useState<TenantRow[]>(() => [newTenantRow(true, canPick ? "existing" : "new")]);
```

- [ ] **Step 7: Run the tests to verify they pass**

Run: `npx vitest run src/pages/owner.test.tsx`
Expected: PASS, `Tests  20 passed (20)`.

- [ ] **Step 8: Run the gate**

Run: `npx vitest run && npm run lint && npm run typecheck && npm run build`
Expected: every test passes (existing agency, landlord, tenant and applicant tests are unchanged), lint and typecheck print nothing, build succeeds.

- [ ] **Step 9: Commit**

```bash
git add frontend/src/layout/nav.ts frontend/src/auth/workspace.ts frontend/src/routes.tsx frontend/src/pages/owner.test.tsx \
  frontend/src/pages/listings/ListingsList.tsx frontend/src/pages/tenancies/TenanciesList.tsx frontend/src/pages/Forbidden.tsx \
  frontend/src/pages/Home.tsx frontend/src/pages/applications/ApplicationsList.tsx frontend/src/pages/applications/DecisionPanel.tsx \
  frontend/src/pages/people/PersonPage.tsx frontend/src/pages/people/EraseDialog.tsx frontend/src/pages/tenancies/ActiveManagement.tsx \
  frontend/src/pages/tenancies/queries.ts frontend/src/pages/tenancies/TenantsEditor.tsx frontend/src/pages/tenancies/TenancyNew.tsx \
  frontend/src/pages/properties/PropertyForm.tsx frontend/src/pages/properties/LandlordPicker.tsx \
  frontend/src/pages/properties/AddLandlordDialog.tsx frontend/src/pages/properties/LandlordsCard.tsx
git commit -m "feat(frontend): owner navigation and wording, no agency-only controls in self-managed workspaces

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task S-F3: Property access card for landlords under an agency

**Depends on:** S-F1 (`pending.ts`, `useSelfManaged`); overview contract for S-B3 (built against MSW). Can run in parallel with S-F2; if both touch `PropertyDetail.tsx` imports, keep both sets.

**Files:**
- Create: `frontend/src/pages/properties/PropertyAccessCard.tsx`, `frontend/src/pages/properties/property-access.test.tsx`
- Modify: `frontend/src/api/pending.ts`, `frontend/src/api/client.ts`, `frontend/src/pages/properties/PropertyDetail.tsx`, `frontend/src/test/fixtures.ts`, `frontend/src/test/handlers.ts`

**Interfaces:**
- Consumes (contract): `GET /api/v1/properties/{property_id}/access` -> 200 `PropertyAccessOut { agency_name, managed_since (date), members: PropertyAccessMemberOut[] { full_name, role: "agency_admin" | "agency_staff" } }`, or 404 for everyone else (staff, self-managed workspaces, non-landlords).
- Produces: `PropertyAccessCard`, `usePropertyAccess`, `PropertyAccess` type alias, `propertyAccessFixture`, default 404 handler. Accessible name: region `Who can access this property`.

- [ ] **Step 1: Types, fixture and default handler**

In `frontend/src/api/pending.ts`, after the `WorkspaceCreatedOut` line add:
```ts
export type PropertyAccessMemberOut = { full_name: string; role: "agency_admin" | "agency_staff" };
export type PropertyAccessOut = { agency_name: string; managed_since: string; members: PropertyAccessMemberOut[] };
```
and inside `PendingPaths`, after the `"/api/v1/workspaces"` entry, add:
```ts
  "/api/v1/properties/{property_id}/access": {
    parameters: NoParams;
    get: {
      parameters: { query?: never; header?: never; path: { property_id: string }; cookie?: never };
      requestBody?: never;
      responses: { 200: { headers: Headers; content: Json<PropertyAccessOut> }; 422: ValidationError };
    };
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
```

In `frontend/src/api/client.ts`, change the `./pending` import to `import type { MeOut, MembershipOut, PendingPaths, PropertyAccessOut, WorkspaceCreatedOut } from "./pending";` and add after the `WorkspaceCreated` alias:
```ts
export type PropertyAccess = PropertyAccessOut;
```

In `frontend/src/test/fixtures.ts`, change the client import to `import type { Me, Membership, PropertyAccess, WorkspaceCreated } from "@/api/client";` and append:
```ts
// ---- Property access (S-F3) ----
export function propertyAccessFixture(overrides: Partial<PropertyAccess> = {}): PropertyAccess {
  return {
    agency_name: "Prime Property Management",
    managed_since: "2026-03-14",
    members: [
      { full_name: "Emma Carter", role: "agency_admin" },
      { full_name: "Liam Patel", role: "agency_staff" },
    ],
    ...overrides,
  };
}
```

In `frontend/src/test/handlers.ts`, replace the last handler line and the closing bracket:
```ts
  http.get("*/api/v1/applications", () => HttpResponse.json({ items: [], next_cursor: null })),
];
```
with:
```ts
  http.get("*/api/v1/applications", () => HttpResponse.json({ items: [], next_cursor: null })),
  // S-F3: landlords' property pages ask who can access the property; 404 means the card stays hidden.
  http.get("*/api/v1/properties/:propertyId/access", () =>
    HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }),
  ),
];
```

Run: `npm run typecheck`
Expected: exit 0.

- [ ] **Step 2: Write the failing tests**

Create `frontend/src/pages/properties/property-access.test.tsx`:
```tsx
import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, propertyAccessFixture, propertyFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const REGION = "Who can access this property";

function setup(role: Role, access?: () => Response) {
  const calls = { access: 0 };
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture({ can_manage: false }))),
    http.get("*/api/v1/properties/p-riverside/access", () => {
      calls.access += 1;
      return access ? access() : HttpResponse.json(propertyAccessFixture());
    }),
  );
  return calls;
}

test("a landlord under an agency sees the agency, since when, and who can open the property", async () => {
  setup("landlord");
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const card = await screen.findByRole("region", { name: REGION });
  expect(await within(card).findByText("Prime Property Management")).toBeInTheDocument();
  expect(within(card).getByText("14 Mar 2026")).toBeInTheDocument();
  const rows = within(card).getAllByRole("listitem").map((li) => li.textContent);
  expect(rows).toEqual(["Emma CarterAgency admin", "Liam PatelAgency staff"]);
  expect(card.textContent).not.toMatch(/@/);
});

test("the card shows a loading line first", async () => {
  setup("landlord");
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const card = await screen.findByRole("region", { name: REGION });
  expect(within(card).getByText("Loading who can access this property")).toBeInTheDocument();
  await within(card).findByText("Prime Property Management");
});

test("an agency with no active members says so", async () => {
  setup("landlord", () => HttpResponse.json(propertyAccessFixture({ members: [] })));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const card = await screen.findByRole("region", { name: REGION });
  expect(await within(card).findByText("No one at the agency can open it at the moment.")).toBeInTheDocument();
});

test("a 404 hides the card without retrying", async () => {
  const calls = setup("landlord", () => HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByRole("region", { name: "Landlords" })).toBeInTheDocument();
  await vi.waitFor(() => expect(calls.access).toBe(1));
  await vi.waitFor(() => expect(screen.queryByRole("region", { name: REGION })).toBeNull());
});

test("other errors are retried once, then shown in the card", async () => {
  const calls = setup("landlord", () => new HttpResponse(null, { status: 500 }));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const card = await screen.findByRole("region", { name: REGION });
  // The card's own retry rule (one retry, TanStack's default 1 s delay) applies even in tests.
  expect(await within(card).findByRole("alert", {}, { timeout: 3000 })).toHaveTextContent("Couldn't load who can access this property.");
  expect(calls.access).toBe(2);
});

test.each<Role>(["agency_admin", "agency_staff", "owner_landlord"])("%s does not see the card or call the endpoint", async (role) => {
  const calls = setup(role);
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByRole("region", { name: "Landlords" })).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: REGION })).toBeNull();
  expect(calls.access).toBe(0);
});

test("a co-owner (landlord) in a self-managed workspace does not see the card", async () => {
  const coOwner = meFixture("landlord");
  coOwner.memberships = [{ ...coOwner.memberships[0], agency_kind: "self_managed", agency_name: "My properties" }];
  const calls = setup("landlord");
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(coOwner)));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  expect(await screen.findByRole("region", { name: "Landlords" })).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: REGION })).toBeNull();
  expect(calls.access).toBe(0);
});
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `npx vitest run src/pages/properties/property-access.test.tsx`
Expected: FAIL in the first five tests with `Unable to find role="region" and name "Who can access this property"`; the last four already pass (nothing renders the card yet).

- [ ] **Step 4: Build the card and place it**

Create `frontend/src/pages/properties/PropertyAccessCard.tsx`:
```tsx
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { isNotFound, unwrap } from "@/api/errors";
import { ROLE_LABELS } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { Card, KeyValue } from "@/ui";

const TITLE = "Who can access this property";

export function usePropertyAccess(propertyId: string) {
  return useQuery({
    queryKey: ["property", propertyId, "access"],
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/properties/{property_id}/access", { params: { path: { property_id: propertyId } } })),
    // A 404 means "not shown to you" (overview contract), so do not retry it.
    retry: (count, error) => !isNotFound(error) && count < 1,
  });
}

/** For a landlord in an agency workspace: the managing agency and the people there who can open this property. */
export function PropertyAccessCard({ propertyId }: { propertyId: string }) {
  const access = usePropertyAccess(propertyId);
  if (access.isError && isNotFound(access.error)) return null;
  return (
    <Card title={TITLE}>
      {access.isPending ? (
        <p className="text-sm text-body">Loading who can access this property</p>
      ) : access.isError ? (
        <p role="alert" className="text-sm font-semibold text-red-700">Couldn't load who can access this property. Please try again later.</p>
      ) : (
        <>
          <KeyValue
            rows={[
              { label: "Managed by", value: access.data.agency_name },
              { label: "Managed since", value: formatDate(access.data.managed_since) },
            ]}
          />
          <h3 className="mt-3 text-sm font-semibold text-navy">People at the agency who can open it</h3>
          {access.data.members.length === 0 ? (
            <p className="mt-1 text-sm text-body">No one at the agency can open it at the moment.</p>
          ) : (
            <ul className="mt-1 divide-y divide-surface">
              {access.data.members.map((m, i) => (
                <li key={`${m.full_name}-${m.role}-${i}`} className="flex items-center justify-between gap-3 py-2 text-sm">
                  <span className="min-w-0 truncate font-semibold text-navy">{m.full_name}</span>
                  <span className="shrink-0 text-body">{ROLE_LABELS[m.role] ?? m.role}</span>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </Card>
  );
}
```

In `frontend/src/pages/properties/PropertyDetail.tsx`:

Add after the `useAuth` import:
```ts
import { useSelfManaged } from "@/auth/workspace";
import { roleGroup } from "@/layout/nav";
```
Add after the `LandlordsCard` import `import { PropertyAccessCard } from "./PropertyAccessCard";`.
In `PropertyDetailBody`, replace `  const { can } = useAuth();` with:
```ts
  const { can, role } = useAuth();
  // Spec 4.3: only landlords under an agency see who at the agency can open the property.
  const selfManaged = useSelfManaged();
  const showAccess = roleGroup(role) === "landlord" && !selfManaged;
```
Replace `        {can("applications.view") && <ApplicationsCard propertyId={p.id} />}` with:
```tsx
        {can("applications.view") && <ApplicationsCard propertyId={p.id} />}
        {showAccess && <PropertyAccessCard propertyId={p.id} />}
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `npx vitest run src/pages/properties`
Expected: PASS, including the existing `properties`, `landlords` and `property-form` tests (landlord tests now hit the default 404 handler).

- [ ] **Step 6: Run the gate**

Run: `npx vitest run && npm run lint && npm run typecheck && npm run build`
Expected: all pass; no `[MSW] Error: intercepted a request without a matching request handler` line for `/access` in the output.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/api/pending.ts frontend/src/api/client.ts frontend/src/pages/properties/PropertyAccessCard.tsx \
  frontend/src/pages/properties/property-access.test.tsx frontend/src/pages/properties/PropertyDetail.tsx \
  frontend/src/test/fixtures.ts frontend/src/test/handlers.ts
git commit -m "feat(frontend): show landlords under an agency who can access each property

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task S-F4: Erase blocker copy, regenerated types, frontend gate

**Depends on:** S-B6 merged (the full backend with the OpenAPI export), S-F1, S-F2, S-F3.

**Files:**
- Delete: `frontend/src/api/pending.ts`
- Modify: `frontend/openapi.json` and `frontend/src/api/schema.d.ts` (regenerated), `frontend/src/api/client.ts`, `frontend/src/auth/AuthProvider.tsx`, `frontend/src/pages/properties/PropertyForm.tsx`, `frontend/src/pages/people/PersonPage.tsx`, `frontend/src/pages/people/people.test.tsx`

**Interfaces:**
- Consumes: the generated components `MembershipOut.agency_kind`, `NewMembershipOut.agency_kind`, `WorkspaceIn`, `WorkspaceOut`, `WorkspaceCreatedOut`, `PropertyAccessOut`, `PropertyAccessMemberOut`, `PropertyIn` (optional `landlord`), `PersonOut.erase_blockers` including `owns_workspace_properties`; paths `/api/v1/workspaces`, `/api/v1/workspaces/current`, `/api/v1/properties/{property_id}/access`.
- Produces: `Me`, `Membership`, `WorkspaceCreated`, `PropertyAccess` in `src/api/client.ts` alias generated components; no temporary types remain.

- [ ] **Step 1: Regenerate the API types**

Run (from the repository root):
```bash
cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json && cd ../frontend && npm run gen:api
grep -c "agency_kind\|WorkspaceCreatedOut\|PropertyAccessOut\|owns_workspace_properties\|\"/api/v1/workspaces\"" src/api/schema.d.ts
```
Expected: `gen:api` prints `✨ openapi-typescript` and a count of at least 6. If a name, enum value or path parameter differs from the overview contract, **the generated file wins**: rename in `pending.ts` users (the page, test and fixture) to match before the next step, and record it in the commit message.

- [ ] **Step 2: Write the failing test for the new erase blocker**

In `frontend/src/pages/people/people.test.tsx`, insert before `test("unknown people show not found", async () => {`:
```tsx
test.each<Role>(["agency_admin", "owner_landlord"])("%s sees why a workspace owner cannot be erased yet", async (role) => {
  setup(role, personFixture({ can_erase: false, erase_blockers: ["owns_workspace_properties"] }));
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  const section = await screen.findByRole("region", { name: "Personal data" });
  expect(within(section).getByText("They manage their own properties. Archive or hand over the properties first.")).toBeInTheDocument();
  expect(within(section).queryByText("owns_workspace_properties")).toBeNull();
  expect(within(section).queryByRole("button")).toBeNull();
});
```

- [ ] **Step 3: Run it to verify it fails**

Run: `npx vitest run src/pages/people/people.test.tsx`
Expected: FAIL, `Unable to find an element with the text: They manage their own properties. Archive or hand over the properties first.` (the raw key `owns_workspace_properties` is shown instead).

- [ ] **Step 4: Add the copy**

In `frontend/src/pages/people/PersonPage.tsx`, in `BLOCKERS`, replace `  already_erased: "Their personal data has already been erased.",` with:
```ts
  already_erased: "Their personal data has already been erased.",
  owns_workspace_properties: "They manage their own properties. Archive or hand over the properties first.",
```
(`OWNER_BLOCKERS` spreads `BLOCKERS`, so owners get the same line.)

Run: `npx vitest run src/pages/people/people.test.tsx`
Expected: PASS.

- [ ] **Step 5: Remove the temporary types**

In `frontend/src/api/client.ts` replace:
```ts
import type { MeOut, MembershipOut, PendingPaths, PropertyAccessOut, WorkspaceCreatedOut } from "./pending";
import type { components, paths } from "./schema";

export type Me = MeOut;
export type Membership = MembershipOut;
export type WorkspaceCreated = WorkspaceCreatedOut;
export type PropertyAccess = PropertyAccessOut;
```
with:
```ts
import type { components, paths } from "./schema";

export type Me = components["schemas"]["MeOut"];
export type Membership = components["schemas"]["MembershipOut"];
export type WorkspaceCreated = components["schemas"]["WorkspaceCreatedOut"];
export type PropertyAccess = components["schemas"]["PropertyAccessOut"];
```
and replace `export const api = createClient<paths & PendingPaths>({` with `export const api = createClient<paths>({`.

In `frontend/src/auth/AuthProvider.tsx` replace:
```ts
  // Cast until S-F4 regenerates the schema with agency_kind on memberships.
  return unwrap(result) as Me;
```
with `  return unwrap(result);`.

In `frontend/src/pages/properties/PropertyForm.tsx` delete the two lines:
```ts
// Until S-F4 regenerates the schema, PropertyIn.landlord cannot be null (S-B4 makes it optional).
type PropertyCreateIn = Omit<PropertyIn, "landlord"> & { landlord: PropertyIn["landlord"] | null };
```
replace `        const body: PropertyCreateIn = selfManaged` with `        const body: PropertyIn = selfManaged`, and replace `        return unwrap(await api.POST("/api/v1/properties", { body: body as PropertyIn }));` with `        return unwrap(await api.POST("/api/v1/properties", { body }));`.

Delete the file:
```bash
git rm frontend/src/api/pending.ts
```

Run (from `frontend/`): `grep -rn "pending\"\|S-F4\|PendingPaths" src || echo "none left"`
Expected: `none left`.

Run: `npm run typecheck`
Expected: exit 0. If `PropertyIn` rejects `landlord: null` (the backend kept `landlord` required) or `approval_authority: "landlord"`, the backend broke clarification 4: stop and report it rather than casting.

- [ ] **Step 6: Run the full frontend gate**

Run: `npx vitest run && npm run lint && npm run typecheck && npm run build && npm audit --omit=dev`
Expected: all test files pass (32 files at the time of writing), lint and typecheck print nothing, the build ends with `built in`, and `npm audit --omit=dev` prints `found 0 vulnerabilities`.

- [ ] **Step 7: Commit**

```bash
git add frontend/openapi.json frontend/src/api/schema.d.ts frontend/src/api/client.ts frontend/src/auth/AuthProvider.tsx \
  frontend/src/pages/properties/PropertyForm.tsx frontend/src/pages/people/PersonPage.tsx frontend/src/pages/people/people.test.tsx
git commit -m "feat(frontend): regenerate API types for self-managed workspaces, erase blocker copy

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```
(`git rm` in step 5 already staged the deletion of `pending.ts`.)

---

### Task S-D1: Runbooks and the operator-run self-managed e2e

**Depends on:** S-F4.

**Files:**
- Create: `e2e/tests/self-managed.spec.ts`
- Modify: `e2e/support/cognito.ts`, `docs/runbooks/dev-setup.md`, `docs/runbooks/local-dev.md`

**Interfaces:**
- Consumes: accessible names from S-F1 and S-F2 (overview "Accessible names the e2e relies on"), sub-project 2 names (property form, listing editor, archive), `e2e/support` helpers `logIn`, `signUpOnHostedUi`, `signInOnHostedUi`, `confirmSelfSignUp`, `deleteCognitoUser`, `TEST_PASSWORD`, `testEmail`, `tinyPng`.
- Produces: exported `freshTotp(secret: string): Promise<string>` in `e2e/support/cognito.ts`; suite `tests/self-managed.spec.ts`; runbook sections. **Never run the suite**: it creates real Cognito users and sends email. Only type-check it.

- [ ] **Step 1: Export the TOTP helper**

In `e2e/support/cognito.ts` replace `async function freshTotp(secret: string): Promise<string> {` with `export async function freshTotp(secret: string): Promise<string> {`.

- [ ] **Step 2: Write the suite**

Create `e2e/tests/self-managed.spec.ts`:
```ts
import { expect, test, type Page } from "@playwright/test";
import {
  confirmSelfSignUp,
  deleteCognitoUser,
  freshTotp,
  logIn,
  signInOnHostedUi,
  signUpOnHostedUi,
  TEST_PASSWORD,
} from "../support/cognito";
import { env, testEmail } from "../support/env";
import { tinyPng } from "../support/image";

/**
 * Self-managing landlord journey (sub-project 3 spec sections 4.1 and 4.2). Operator-run against dev only;
 * see docs/runbooks/dev-setup.md section 8. Accessible names come from the frontend plan (S-F1, S-F2) and
 * the properties frontend plan (F3, F4); they are collected in UI so a wording change is a one-line fix.
 */
const UI = {
  // S-F1 access screen and start workspace
  manageOwn: "Manage my own properties",
  startHeading: "Start managing your properties",
  workspaceName: "Workspace name",
  publicLabel: "Name shown on listings",
  createWorkspace: "Create workspace",
  // Foundation MFA setup
  mfaHeading: "Set up two-factor sign-in",
  mfaCode: "6-digit code",
  turnOn: "Turn on",
  logInAgain: "Log in again",
  // F3 property form (S-F2 hides the landlord and approval controls)
  addPropertyHeading: "Add property",
  addressLine1: "Address line 1",
  town: "Town or city",
  postcode: "Postcode",
  bedrooms: "Bedrooms",
  furnishing: "Furnishing",
  landlordMode: "How to add the landlord",
  approvalAuthority: "Who decides applications",
  addPropertyButton: "Add property",
  propertyAddedToast: "Property added",
  // F4 listing editor
  headline: "Headline",
  description: "Description",
  area: "Area shown to applicants",
  rent: "Rent (£)",
  rentFrequency: "Rent is paid",
  availableFrom: "Available from",
  accepting: "Accepting applications",
  createListing: "Create draft listing",
  draftCreatedToast: "Draft listing created",
  addPhotos: "Add photos",
  photoAlt: "Photo 1",
  statusRegion: "Status",
  publish: "Publish listing",
  published: "Published",
  applyLink: "Apply link",
  closeListing: "Close listing",
  listingClosedToast: "Listing closed",
  // F3 archive
  archive: "Archive",
  archiveConfirm: "Archive property",
  archivedToast: "Property archived",
} as const;

test.describe.configure({ mode: "serial" });

const run = Date.now().toString(36);
const street = `${run} E2E Owner Street`;
const headline = `E2E owner flat ${run}`;
const owner = testEmail("owner");

let page: Page;
let totpSecret = "";
let propertyPath = "";

function isoInDays(days: number): string {
  return new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10);
}

/** The toast is role=status; the loading spinner is too, so always match by text. */
function toast(p: Page, text: string) {
  return p.getByRole("status").filter({ hasText: text });
}

test.beforeAll(async ({ browser }) => {
  page = await (await browser.newContext()).newPage();
});

test.afterAll(async () => {
  const result = await deleteCognitoUser(owner).then(() => null, (e: unknown) => e);
  await page.context().close();
  if (result) {
    console.error(`E2E cleanup failed, delete this Cognito user manually: ${owner}`);
    throw new Error(`Could not delete Cognito user: ${owner}`);
  }
});

test("a new user signs up, starts a workspace and sets up two-factor sign-in", async () => {
  await page.goto("/");
  await page.getByRole("button", { name: "Log in", exact: true }).click();
  await signUpOnHostedUi(page, owner, TEST_PASSWORD);
  // Stand-in for typing the emailed code; also sets email_verified, which the backend requires.
  await confirmSelfSignUp(owner);
  await page.goto("/");
  await page.getByRole("button", { name: "Log in", exact: true }).click();
  await signInOnHostedUi(page, owner, TEST_PASSWORD);

  // No membership yet: the access screen offers the self-managed route (spec 4.1 step 1).
  await page.getByRole("button", { name: UI.manageOwn }).click();
  await expect(page.getByRole("heading", { level: 1, name: UI.startHeading })).toBeVisible();
  await expect(page.getByLabel(UI.workspaceName)).toHaveValue("My properties");
  await expect(page.getByLabel(UI.publicLabel)).toHaveValue("Private landlord");
  const created = page.waitForResponse((r) => r.url().endsWith("/api/v1/workspaces") && r.request().method() === "POST");
  await page.getByRole("button", { name: UI.createWorkspace }).click();
  expect((await created).status()).toBe(201);

  // owner_landlord needs TOTP: the switch yields the MFA setup session (clarification 3).
  await expect(page.getByRole("heading", { name: UI.mfaHeading })).toBeVisible();
  const secret = page.locator("code").first();
  await expect(secret).toHaveText(/^[A-Z2-7]{16,}$/);
  totpSecret = (await secret.textContent())!.trim();
  await page.getByLabel(UI.mfaCode).fill(await freshTotp(totpSecret));
  await page.getByRole("button", { name: UI.turnOn }).click();
  await expect(page.getByRole("button", { name: UI.logInAgain })).toBeVisible();

  // Drop the hosted UI's own session cookie so Cognito shows the form and asks for the new TOTP code.
  await page.context().clearCookies();
  await logIn(page, owner, TEST_PASSWORD, totpSecret);
  const nav = page.getByRole("navigation", { name: "Main" });
  for (const label of ["Dashboard", "Properties", "Listings", "Applications", "Tenancies", "People", "Profile"]) {
    await expect(nav.getByRole("link", { name: label, exact: true })).toBeVisible();
  }
  await expect(nav.getByRole("link", { name: "Team" })).toHaveCount(0);
  await expect(page.getByText(/agency/i)).toHaveCount(0);
});

test("the owner adds a property with no landlord or approval step", async () => {
  await page.goto("/properties/new");
  await expect(page.getByRole("heading", { level: 1, name: UI.addPropertyHeading })).toBeVisible();
  await expect(page.getByLabel(UI.landlordMode)).toHaveCount(0);
  await expect(page.getByLabel(UI.approvalAuthority)).toHaveCount(0);
  await page.getByLabel(UI.addressLine1).fill(street);
  await page.getByLabel(UI.town).fill("London");
  await page.getByLabel(UI.postcode).fill("e14 5ab");
  await page.getByLabel(UI.bedrooms).fill("2");
  await page.getByLabel(UI.furnishing).selectOption("furnished");
  await page.getByRole("button", { name: UI.addPropertyButton }).click();

  await expect(page.getByRole("heading", { level: 1, name: street })).toBeVisible();
  await expect(toast(page, UI.propertyAddedToast)).toBeVisible();
  // The owner is the primary landlord (clarification 4).
  await expect(page.getByRole("region", { name: "Landlords" }).getByText("Primary")).toBeVisible();
  propertyPath = new URL(page.url()).pathname;
  expect(propertyPath).toMatch(/^\/properties\/[0-9a-f-]{36}$/);
});

test("the owner publishes a listing that shows the public label, not their name", async ({ request }) => {
  await page.goto(`${propertyPath}/listing`);
  await page.getByLabel(UI.headline).fill(headline);
  await page.getByLabel(UI.description).fill("A bright flat used by the end-to-end test. Synthetic data.");
  await page.getByLabel(UI.area).fill("Canary Wharf");
  await page.getByLabel(UI.rent).fill("1450");
  await page.getByLabel(UI.rentFrequency).selectOption("monthly");
  await page.getByLabel(UI.availableFrom).fill(isoInDays(14));
  await page.getByLabel(UI.accepting).check();
  await page.getByRole("button", { name: UI.createListing }).click();
  await expect(toast(page, UI.draftCreatedToast)).toBeVisible();

  await page.getByLabel(UI.addPhotos).setInputFiles({ name: "e2e-owner-flat.png", mimeType: "image/png", buffer: tinyPng(800, 600) });
  const preview = page.locator(`img[alt="${UI.photoAlt}"]`);
  await expect(preview).toBeVisible({ timeout: 60_000 });

  const status = page.getByRole("region", { name: UI.statusRegion });
  await status.getByRole("button", { name: UI.publish }).click();
  await expect(status.getByText(UI.published, { exact: true })).toBeVisible();
  const applyLink = await status.getByLabel(UI.applyLink).inputValue();
  const slug = new URL(applyLink).pathname.split("/").pop()!;

  // Clarification 2: the public agency name is the workspace's public label.
  const listing = await request.get(`${env.baseUrl}/api/v1/public/listings/${slug}`);
  expect(listing.status()).toBe(200);
  const body = (await listing.json()) as { headline: string; agency: { name: string } };
  expect(body.headline).toBe(headline);
  expect(body.agency.name).toBe("Private landlord");
  expect(JSON.stringify(body)).not.toContain(owner);
});

test("the owner closes the listing and archives the property", async () => {
  await page.goto(`${propertyPath}/listing`);
  const status = page.getByRole("region", { name: UI.statusRegion });
  await status.getByRole("button", { name: UI.closeListing }).click();
  await page.getByRole("dialog").getByRole("button", { name: UI.closeListing }).click();
  await expect(toast(page, UI.listingClosedToast)).toBeVisible();

  await page.goto(propertyPath);
  await page.getByRole("button", { name: UI.archive, exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: UI.archiveConfirm }).click();
  await expect(toast(page, UI.archivedToast)).toBeVisible();
});
```

- [ ] **Step 3: Type-check the e2e project (do not run it)**

Run (from `e2e/`; `npm ci` first if `node_modules` is missing): `npx tsc -p tsconfig.json && echo E2E-TSC-OK`
Expected: `E2E-TSC-OK`.

- [ ] **Step 4: Update the dev runbook, section 8 (end-to-end tests)**

In `docs/runbooks/dev-setup.md`:

Replace `The Playwright project lives in \`e2e/\` in this repository. It is not part of CI. It has two suites, run in file order:` with `The Playwright project lives in \`e2e/\` in this repository. It is not part of CI. It has three suites, run in file order:`.

After the `tests/lettings.spec.ts` bullet (ending `It then ends the tenancy and archives the property.`) add:
```markdown
- `tests/self-managed.spec.ts`: a self-managing landlord. A new user signs up through the Cognito page, chooses
  **Manage my own properties**, keeps the defaults (`My properties`, `Private landlord`), creates the workspace and is sent
  to two-factor setup; the suite reads the secret from the page, turns TOTP on and logs in again with a code. The owner then
  adds a property (no landlord or approval step), publishes a listing with a generated photo, checks the public listing shows
  `Private landlord` and not the owner, closes the listing and archives the property.
```

Replace ``(labels `landlord`, `tenant`, `lettings-landlord`, `applicant`).`` with ``(labels `landlord`, `tenant`, `lettings-landlord`, `applicant`, `owner`).``

Replace:
```markdown
Both suites sign the admin in with a TOTP code, and Cognito refuses a code that was already used. If the second suite's
admin sign-in fails at the code step, wait 30 seconds and run that suite on its own.
```
with:
```markdown
The first two suites sign the admin in with a TOTP code, and Cognito refuses a code that was already used. If the second
suite's admin sign-in fails at the code step, wait 30 seconds and run that suite on its own. The self-managed suite does not
sign the admin in; it enrols a new TOTP secret for its own user, so it needs no extra variables.
```

At the end of the "Cleanup:" paragraph (after ``(`e2e/test-results`, `e2e/playwright-report`) can contain emails and screenshots, so do not share them.``) add a new paragraph:
```markdown
The self-managed suite deletes its Cognito user in `afterAll` and archives its property. Its workspace (`My properties`,
owned by the deleted user), the `owner_landlord` membership, the user row, and the archived property and closed listing
(address `<run id> E2E Owner Street`) stay in the dev database: closing a workspace is not built yet. They are invisible to
every other workspace. If a run is aborted before the last test, sign in is no longer possible (the Cognito user is gone),
so the listing may stay published until someone with database access closes it; delete the Cognito user as above.
```

In section 6, replace `2. Run the end-to-end suites (section 8), including \`tests/lettings.spec.ts\` once the properties release is deployed.` with:
```markdown
2. Run the end-to-end suites (section 8), including `tests/lettings.spec.ts` once the properties release is deployed and
   `tests/self-managed.spec.ts` once the self-managing landlords release is deployed.
```

- [ ] **Step 5: Add the self-managed workspaces section to the dev runbook**

In `docs/runbooks/dev-setup.md`, insert before `## Cost control (dev)`:
```markdown
## 11. Self-managed workspaces

The self-managing landlords release lets a landlord manage their own properties without an agency. It changes no AWS
resources: it arrives through `Deploy dev` with migration `0011` (run by the normal migration step), and Cognito self
sign-up (10.5) is already on.

### 11.1 What a workspace is

- A signed-in user with no workspace of their own can choose **Manage my own properties** (on the "No access to any agency"
  screen, or in **Profile**, **Settings**). They confirm a workspace name (default `My properties`) and the name shown on
  listings (default `Private landlord`). Each person can own one workspace; a second attempt opens the existing one.
- The owner's role is **Owner** (`owner_landlord`). It must use two-factor sign-in, like agency admins and staff, because
  owners record Right to Rent results and incomes and can erase personal data. Straight after creating the workspace the
  owner sets up an authenticator app and logs in again.
- Owners see Dashboard, Properties, Listings, Applications, Tenancies, People (coming soon) and Profile. There is no Team
  page: a co-owner is invited from a property's **Landlords** card (**Invite co-owner**, by name and email) and gets the
  landlord role for that property. Invitations use Cognito's email quota (10.5).
- Every property the owner adds has the owner as primary landlord, and the owner always decides applications.
- Public listings show the workspace's "name shown on listings", never the owner's name or email.
- Workspaces are isolated exactly like agencies: agency staff never see a self-managed workspace's records, and the owner
  never sees an agency's.

### 11.2 Landlords under an agency

A landlord in an agency workspace sees a **Who can access this property** card on each property: the agency name, when they
became a landlord of the property, and the names and roles of the agency's active admins and staff (no emails). Opening it
is audited as `property.access_view`.

### 11.3 Support notes

- **Audit actions:** `workspace.create`, `workspace.update` and `property.access_view` (ids only in metadata).
- **Lost authenticator (owner):** the same as for agency admins. Operator only: switch off the user's TOTP preference so the
  next sign-in starts setup again:
  `aws cognito-idp admin-set-user-mfa-preference --user-pool-id <id> --username <email> --software-token-mfa-settings Enabled=false,PreferredMfa=false`.
  Confirm the person's identity through a channel you already trust before doing this.
- **Erasing an owner** is refused while their workspace has any property, archived or not. The person page says "They
  manage their own properties. Archive or hand over the properties first." Closing or deleting a workspace, and moving a
  property to an agency, are not built yet (sub-project 10); leave such workspaces in place.
- **Renaming:** only the owner can change the workspace name or the name shown on listings (`PATCH
  /api/v1/workspaces/current`); agencies cannot rename themselves in this release.
```

- [ ] **Step 6: Update the local runbook**

In `docs/runbooks/local-dev.md`, insert before `Running the retention purge by hand:`:
```markdown
## Trying the self-managed flow locally

1. Open http://localhost:5173 in a private window, choose **Log in**, then **Sign up** on the Cognito page with a real
   inbox (Cognito emails the verification code). After signing in you see "No access to any agency".
2. Choose **Manage my own properties**, keep or change the two names, and choose **Create workspace**.
3. Scan the QR code with an authenticator app, enter the 6-digit code, then log in again with the next code.
4. As the owner, add a property: there is no landlord or "who decides" step. Create and publish a listing as in the apply
   flow above; the apply page shows `Private landlord` (or the name you chose) instead of an agency.
5. A user can own one workspace. To try again from scratch, delete the Cognito user in the local-dev pool and reset the
   database (`docker compose down -v`, then `docker compose up --build`), which also removes every other local record.

```

- [ ] **Step 7: Check the docs for banned characters**

Run (from the repository root): `grep -n "$(printf '\342\200\224')" docs/runbooks/dev-setup.md docs/runbooks/local-dev.md e2e/tests/self-managed.spec.ts || echo "no em dashes"` (the printf produces the em dash character, U+2014)
Expected: `no em dashes`.

- [ ] **Step 8: Commit**

```bash
git add e2e/support/cognito.ts e2e/tests/self-managed.spec.ts docs/runbooks/dev-setup.md docs/runbooks/local-dev.md
git commit -m "docs: runbooks and operator-run e2e for self-managed workspaces

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

## Self-review against the spec

- Section 6 "Access screen": S-F1 (button on the no-membership screen, plus Profile).
- Section 6 "Start workspace": S-F1 (form, defaults, create, switch, MFA takeover, 409 handling).
- Section 6 "Navigation for owner_landlord": S-F2. "Co-owners" in the spec's list is replaced by clarification 1 (Landlords card), so the nav has no Co-owners item; "People" is a Coming soon page because the contract has no people list endpoint (Decision 6).
- Section 6 "Property form": S-F2 (no approval control and no initial-landlord step, clarification 4).
- Section 6 "Property detail (landlord in an agency)": S-F3.
- Section 6 "Membership switcher": S-F1 ("Your properties").
- Section 4.5 erasure: S-F4 copy; section 7 frontend testing: S-F1 to S-F4 tests; e2e and runbooks: S-D1.

## Could not resolve while planning

- **People page for owners.** The spec lists "People" in owner navigation but the API has no people list (only `GET /people/{user_id}`, and `GET /members` needs `staff.view`, which owners lack). S-F2 ships it as "Coming soon"; a people list endpoint belongs in a later sub-project.
- **Existing tenants in the tenancy form for owners.** Owners cannot list members, so a manual tenancy invites every tenant by email; tenancies created by approving an application already name the applicant. A members list for owners (or a landlord-scoped people picker) is a backend change for a later sub-project.
- **E2E selectors** for the Cognito hosted UI can only be confirmed on the first real run, as in sub-project 2.
