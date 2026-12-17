# Issues and Complaints (Sub-project 8a) Part 03: Frontend

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-17-issues-complaints-00-overview.md` first: its Global Constraints, owner decisions, plan-writer notes and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-17-issues-complaints-design.md` (binding).

### Task F-1: Issues list and the report or record form with photo upload

`/issues` replaces the coming-soon page: open issues by default, filters for status, priority and property (not for tenants), category, "Open only" and "Assigned to me" (managing side), and "Report an issue" or "Record an issue". `/issues/new` serves both: tenants report on their active tenancy (a choice only with several) with the boundary note; the managing side searches for a property and may pick one of its active tenancies. "Photos or files" uploads up to five photos or PDFs straight to storage with progress per file (phone camera friendly) and confirms each before submit. Tenants see the confirmation "Issue {reference} received"; the managing side lands on the new issue. The shared case labels and the uploader live in `src/pages/cases/`. The role fixtures gain the case permissions and the issue fixtures are added.

**Files:**

- Modify: `frontend/src/layout/nav.ts`
- Create: `frontend/src/pages/cases/EvidenceUploader.tsx`
- Create: `frontend/src/pages/cases/labels.ts`
- Create: `frontend/src/pages/issues/IssueNew.tsx`
- Create: `frontend/src/pages/issues/IssuesList.tsx`
- Create: `frontend/src/pages/issues/issues.test.tsx`
- Create: `frontend/src/pages/issues/queries.ts`
- Modify: `frontend/src/routes.tsx`
- Modify: `frontend/src/test/fixtures.ts`

**Interfaces:**

- `src/pages/cases/labels.ts`: `MAX_TITLE`, `MAX_TEXT`, `MAX_FILES`, `ACCEPT`, `ISSUE_STATUSES`, `PRIORITIES`, `ISSUE_CATEGORIES`, `COMPLAINT_STATUSES`, `OUTCOMES`, `complaintCategories(selfManaged)`, `options`, `issueStatusLabel`, `complaintStatusLabel`, `fileProblem`, `textProblem`.
- `src/pages/cases/EvidenceUploader.tsx`: `EvidenceUploader({ label, hint, uploads, onChange, presign, disabled })`, `Upload`, `readyIds(uploads)`, `blocking(uploads)`.
- `src/pages/issues/queries.ts`: `ISSUES_KEY`, `issueKey(id)`, `useRefreshIssues()`; `IssuesList.tsx`: `IssuesList`, `IssueRow`, `IssueStatusBadge`, `issueLines`; `IssueNew.tsx`: `IssueNew` (routes `/issues`, `/issues/new`).
- `src/test/fixtures.ts`: `evidenceFixture`, `issueItemFixture`, `issueFixture`, `issueUpdateFixture`.

- [ ] **Step 1: Write the tests**

New file `frontend/src/pages/issues/issues.test.tsx`:

````tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { s3Upload } from "@/pages/listings/upload";
import { AppRoutes } from "@/routes";
import { PROPERTY_LIST, TENANCY_LIST, evidenceFixture, issueFixture, issueItemFixture, meFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

afterEach(() => vi.restoreAllMocks());

test("the list shows open issues and filters them", async () => {
  signIn("agency_staff");
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/issues", ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json({ items: [issueItemFixture({ priority: "urgent", status: "in_progress" })], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues" });
  const row = await screen.findByRole("link", { name: /ISS-00001 · Leak under the kitchen sink/ });
  expect(within(row).getByText("In progress")).toBeInTheDocument();
  expect(within(row).getByText("Plumbing and water · Urgent priority · Updated 14 Jan 2027")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Record an issue" })).toHaveAttribute("href", "/issues/new");
  expect(asked[0].get("open")).toBe("true");
  await userEvent.click(screen.getByLabelText("Assigned to me"));
  await vi.waitFor(() => expect(asked.at(-1)?.get("handler")).toBe("me"));
  await userEvent.click(screen.getByLabelText("Open only"));
  await vi.waitFor(() => expect(asked.at(-1)?.get("open")).toBe("false"));
  await userEvent.selectOptions(screen.getByLabelText("Priority"), "urgent");
  await vi.waitFor(() => expect(asked.at(-1)?.get("priority")).toBe("urgent"));
});

test("tenants see no priority or property filter and an empty state", async () => {
  signIn("tenant");
  server.use(http.get("*/api/v1/issues", () => HttpResponse.json({ items: [], next_cursor: null })));
  renderWithProviders(<AppRoutes />, { route: "/issues" });
  expect(await screen.findByText("No issues reported")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Report an issue" })).toBeInTheDocument();
  expect(screen.queryByLabelText("Priority")).toBeNull();
  expect(screen.queryByLabelText("Property")).toBeNull();
  expect(screen.queryByLabelText("Assigned to me")).toBeNull();
});

test("people without issues.view are refused", async () => {
  signIn("applicant");
  renderWithProviders(<AppRoutes />, { route: "/issues" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});

test("a tenant reports an issue with a photo and sees the confirmation", async () => {
  signIn("tenant");
  vi.spyOn(s3Upload, "post").mockImplementation(async (_upload, _file, onProgress) => {
    onProgress(100);
  });
  let presigned: unknown = null;
  let sent: unknown = null;
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST.slice(0, 1), next_cursor: null })),
    http.post("*/api/v1/issues/files/presign", async ({ request }) => {
      presigned = await request.json();
      return HttpResponse.json({ file_id: "f-leak", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 });
    }),
    http.post("*/api/v1/evidence/:id/confirm", () => HttpResponse.json(evidenceFixture({ scan_status: "pending" }))),
    http.post("*/api/v1/issues", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(issueFixture(), { status: 201 });
    }),
  );
  const user = userEvent.setup({ applyAccept: false });
  renderWithProviders(<AppRoutes />, { route: "/issues/new" });
  expect(await screen.findByRole("heading", { name: "Report an issue" })).toBeInTheDocument();
  expect(screen.getByRole("note")).toHaveTextContent("Your agent arranges any repair. This app records your report and their updates.");
  expect(screen.queryByLabelText("Tenancy")).toBeNull();
  const picker = screen.getByLabelText("Add photos or files");
  expect(picker).toHaveAttribute("accept", "image/jpeg,image/png,image/webp,application/pdf");
  await user.upload(picker, [new File(["jpg"], "leak.jpg", { type: "image/jpeg" }), new File(["x"], "notes.docx", { type: "application/msword" })]);
  expect(screen.getByRole("alert")).toHaveTextContent("notes.docx: Attach a photo (JPEG, PNG or WebP) or a PDF");
  const attached = await screen.findByRole("list", { name: "Attached files" });
  expect(await within(attached).findByText("Checking file")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Submit issue" }));
  expect(await screen.findByText("Choose a category")).toBeInTheDocument();
  expect(screen.getByText("Enter a short summary of up to 120 characters")).toBeInTheDocument();
  await user.selectOptions(screen.getByLabelText(/Category/), "plumbing");
  await user.type(screen.getByLabelText(/Short summary/), "Leak under the kitchen sink");
  await user.type(screen.getByLabelText(/What is the problem/), "Water drips from the trap.");
  await user.click(screen.getByRole("button", { name: "Submit issue" }));
  expect(await screen.findByRole("heading", { name: "Issue ISS-00001 received" })).toBeInTheDocument();
  expect(screen.getByText(/We have let your agent know. You can follow its progress here./)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "View issue" })).toHaveAttribute("href", "/issues/i-leak");
  expect(presigned).toEqual({ tenancy_id: TENANCY_LIST[0].id, filename: "leak.jpg", size_bytes: 3 });
  expect(sent).toEqual({
    tenancy_id: TENANCY_LIST[0].id,
    category: "plumbing",
    title: "Leak under the kitchen sink",
    description: "Water drips from the trap.",
    file_ids: ["f-leak"],
  });
});

test("the managing side records an issue against a property and opens it", async () => {
  signIn("agency_admin");
  let sent: unknown = null;
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.post("*/api/v1/issues", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(issueFixture({ id: "i-new" }), { status: 201 });
    }),
    http.get("*/api/v1/issues/:id", () => HttpResponse.json(issueFixture({ id: "i-new" }))),
    http.get("*/api/v1/issues/:id/updates", () => HttpResponse.json({ items: [], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/new" });
  await userEvent.click(await screen.findByRole("button", { name: "Submit issue" }));
  expect(await screen.findByText("Choose a property")).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText(/^Property/), PROPERTY_LIST[0].id);
  await userEvent.selectOptions(screen.getByLabelText(/Category/), "heating");
  await userEvent.type(screen.getByLabelText(/Short summary/), "No hot water");
  await userEvent.type(screen.getByLabelText(/What is the problem/), "Boiler shows an error.");
  await userEvent.click(screen.getByRole("button", { name: "Submit issue" }));
  await vi.waitFor(() =>
    expect(sent).toEqual({ property_id: PROPERTY_LIST[0].id, category: "heating", title: "No hot water", description: "Boiler shows an error.", file_ids: [] }),
  );
});

test("server field errors show on the form", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST.slice(0, 1), next_cursor: null })),
    http.post("*/api/v1/issues", () =>
      HttpResponse.json(
        { type: "validation-error", title: "Check the form", status: 422, errors: [{ loc: ["body", "tenancy_id"], msg: "This tenancy is not active, so you cannot add to it" }] },
        { status: 422 },
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/new" });
  await userEvent.selectOptions(await screen.findByLabelText(/Category/), "gas");
  await userEvent.type(screen.getByLabelText(/Short summary/), "Gas smell");
  await userEvent.type(screen.getByLabelText(/What is the problem/), "In the hall.");
  await userEvent.click(screen.getByRole("button", { name: "Submit issue" }));
  expect(await screen.findByText("This tenancy is not active, so you cannot add to it")).toBeInTheDocument();
});
````

Diff for `frontend/src/test/fixtures.ts`:

````diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index 66559b9..0862618 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -9,6 +9,7 @@ const AGENCY_PERMS = [
   "applications.decide", "applications.review", "applications.view", "listings.manage", "people.view",
   "profile.view", "properties.manage", "properties.view", "staff.view", "tenancies.manage", "tenancies.view",
   "viewings.manage", "viewings.view", "messages.manage", "messages.use",
+  "issues.view", "issues.update", "issues.manage", "complaints.view", "complaints.manage",
 ];
 
 const ADMIN_PERMS = [...AGENCY_PERMS, "audit.view", "personal_data.erase", "staff.invite", "staff.remove"].sort();
@@ -24,8 +25,12 @@ const PERMS: Record<Role, string[]> = {
     "agreements.approve", "agreements.sign", "agreements.view",
     "applications.decide", "applications.view", "listings.manage_own", "profile.view", "properties.manage_own",
     "properties.set_approval", "properties.view", "tenancies.view", "viewings.view", "messages.use",
+    "issues.view", "issues.update", "complaints.view",
+  ],
+  tenant: [
+    "agreements.sign", "agreements.view", "profile.view", "tenancies.view", "messages.use",
+    "issues.view", "issues.report", "complaints.view", "complaints.raise",
   ],
-  tenant: ["agreements.sign", "agreements.view", "profile.view", "tenancies.view", "messages.use"],
   applicant: ["agreements.sign", "agreements.view", "applications.apply", "applications.view", "profile.view", "viewings.request", "viewings.view", "messages.use"],
 };
 
@@ -650,3 +655,71 @@ export function messageFixture(overrides: Partial<Schemas["MessageOut"]> = {}):
     ...overrides,
   };
 }
+
+// ---- Issues and complaints (8a) ----
+export function evidenceFixture(overrides: Partial<Schemas["FileOut"]> = {}): Schemas["FileOut"] {
+  return {
+    id: "f-leak",
+    display_filename: "leak.jpg",
+    content_type: "image/jpeg",
+    size_bytes: 240_000,
+    width: 1600,
+    height: 1200,
+    scan_status: "clean",
+    has_thumbnail: true,
+    ...overrides,
+  };
+}
+
+export function issueItemFixture(overrides: Partial<Schemas["IssueListItem"]> = {}): Schemas["IssueListItem"] {
+  return {
+    id: "i-leak",
+    reference: "ISS-00001",
+    title: "Leak under the kitchen sink",
+    category: "plumbing",
+    status: "submitted",
+    priority: "normal",
+    property_id: "p-riverside",
+    address: "24 Riverside Apartments, London E14 2AB",
+    tenancy_id: "t-riverside",
+    reported_at: "2027-01-14T10:30:00Z",
+    last_activity_at: "2027-01-14T10:30:00Z",
+    handler_name: null,
+    file_count: 0,
+    ...overrides,
+  };
+}
+
+export function issueFixture(overrides: Partial<Schemas["IssueOut"]> = {}): Schemas["IssueOut"] {
+  return {
+    ...issueItemFixture(),
+    description: "Water drips from the trap when the tap runs.",
+    reported_by: { name: "Sarah Williams", role_label: "Tenant", is_me: false },
+    resolved_at: null,
+    files: [],
+    handler_user_id: null,
+    tenancy_status: "active",
+    can_update: true,
+    can_comment: true,
+    can_reopen: false,
+    allowed_statuses: ["under_review", "action_being_arranged", "in_progress", "awaiting_completion", "resolved"],
+    ...overrides,
+  };
+}
+
+export function issueUpdateFixture(overrides: Partial<Schemas["IssueUpdateOut"]> = {}): Schemas["IssueUpdateOut"] {
+  return {
+    id: "u-1",
+    kind: "comment",
+    author: { name: "Sarah Williams", role_label: "Tenant", is_me: false },
+    from_status: null,
+    to_status: null,
+    priority: null,
+    handler_name: null,
+    body: "It is getting worse.",
+    blanked: false,
+    files: [],
+    created_at: "2027-01-14T11:00:00Z",
+    ...overrides,
+  };
+}
````

- [ ] **Step 2: Run them and see them fail**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npx vitest run src/pages/issues
```

Expected: all six tests fail: `/issues` still renders the coming-soon page and `/issues/new` is not found.

- [ ] **Step 3: Implement**

Diff for `frontend/src/layout/nav.ts`:

````diff
diff --git a/frontend/src/layout/nav.ts b/frontend/src/layout/nav.ts
index 341f47f..e10e2f7 100644
--- a/frontend/src/layout/nav.ts
+++ b/frontend/src/layout/nav.ts
@@ -137,7 +137,6 @@ export const OPERATOR_SIDEBAR: NavItem[] = [
 export const COMING_SOON_ROUTES = [
   { path: "/finance", title: "Finance" },
   { path: "/inspections", title: "Inspections" },
-  { path: "/issues", title: "Issues and complaints" },
   { path: "/documents", title: "Documents" },
   { path: "/activity", title: "Activity" },
   { path: "/payments", title: "Payments" },
````

New file `frontend/src/pages/cases/EvidenceUploader.tsx`:

````tsx
import { useRef, useState } from "react";
import { api } from "@/api/client";
import { errorText, fieldErrors, unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { s3Upload } from "@/pages/listings/upload";
import { sizeText } from "@/pages/messages/labels";
import { ACCEPT, MAX_FILES, fileProblem } from "./labels";

type FileOut = components["schemas"]["FileOut"];
type Presigned = components["schemas"]["EvidencePresignOut"];
export type Upload = { key: string; name: string; size: number; progress: number; file?: FileOut; error?: string };

const NOT_ACCEPTED = "This file could not be accepted";

function statusText(u: Upload, detail: boolean): string {
  if (u.error) return u.error;
  if (!u.file) return detail ? `Uploading ${u.progress}%` : "Uploading";
  if (u.file.scan_status === "pending") return "Checking file";
  if (u.file.scan_status === "clean") return detail ? `Ready · ${sizeText(u.file.size_bytes)}` : "Ready";
  return NOT_ACCEPTED;
}

/** Ids of the files that can go with the report or update: confirmed and not refused. */
export function readyIds(uploads: Upload[]): string[] {
  return uploads.flatMap((u) => (u.file && (u.file.scan_status === "clean" || u.file.scan_status === "pending") ? [u.file.id] : []));
}

/** True while a file is still uploading or one was refused: the form waits or asks to remove it. */
export function blocking(uploads: Upload[]): boolean {
  return uploads.some((u) => (!u.file && !u.error) || (u.file !== undefined && u.file.scan_status !== "clean" && u.file.scan_status !== "pending"));
}

/** "Photos or files" (spec 8a, section 11): up to 5 photos or PDFs, each uploaded straight to storage
 * with progress, then confirmed (cleaned and checked) before the form is sent. Works from a phone camera. */
export function EvidenceUploader({
  label,
  hint,
  uploads,
  onChange,
  presign,
  disabled = false,
}: {
  label: string;
  hint?: string;
  uploads: Upload[];
  onChange: (change: (current: Upload[]) => Upload[]) => void;
  presign: (file: File) => Promise<Presigned>;
  disabled?: boolean;
}) {
  const [problems, setProblems] = useState<string[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const update = (key: string, change: Partial<Upload>) => onChange((current) => current.map((u) => (u.key === key ? { ...u, ...change } : u)));

  const upload = async (file: File, key: string) => {
    try {
      const presigned = await presign(file);
      await s3Upload.post(presigned.upload, file, (progress) => update(key, { progress }));
      const out = unwrap(await api.POST("/api/v1/evidence/{file_id}/confirm", { params: { path: { file_id: presigned.file_id } } }));
      update(key, { file: out, progress: 100 });
    } catch (e) {
      const issues = Object.values(fieldErrors(e));
      update(key, { error: issues[0] ?? errorText(e, "The file could not be uploaded") });
    }
  };

  const choose = (list: FileList | null) => {
    const chosen = Array.from(list ?? []);
    const found: string[] = [];
    const room = MAX_FILES - uploads.length;
    if (chosen.length > room) found.push("You can attach up to 5 files at a time");
    const accepted = chosen.slice(0, Math.max(room, 0)).filter((f) => {
      const problem = fileProblem(f);
      if (problem) found.push(problem);
      return !problem;
    });
    setProblems(found);
    const added = accepted.map((f) => ({ key: `${f.name}-${f.size}-${Math.random()}`, name: f.name, size: f.size, progress: 0 }));
    onChange((current) => [...current, ...added]);
    accepted.forEach((f, i) => void upload(f, added[i].key));
    if (input.current) input.current.value = "";
  };

  return (
    <div className="space-y-2">
      <label className="inline-flex min-h-11 cursor-pointer items-center text-sm font-semibold text-primary">
        {label}
        <input
          ref={input}
          type="file"
          multiple
          accept={ACCEPT}
          className="sr-only"
          disabled={disabled || uploads.length >= MAX_FILES}
          onChange={(e) => choose(e.target.files)}
        />
      </label>
      {hint && <p className="text-xs text-body">{hint}</p>}
      {uploads.length > 0 && (
        <ul aria-label="Attached files" className="space-y-1 text-sm">
          {uploads.map((u) => (
            <li key={u.key} className="flex items-center justify-between gap-3 rounded-xl border border-line px-3 py-2">
              <span className="min-w-0">
                <span className="block truncate font-semibold text-navy">{u.file?.display_filename ?? u.name}</span>
                <span className="block text-xs text-body">{statusText(u, true)}</span>
              </span>
              <button
                type="button"
                className="min-h-11 text-xs font-semibold text-primary"
                onClick={() => onChange((c) => c.filter((x) => x.key !== u.key))}
                aria-label={`Remove ${u.name}`}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      <div role="status" className="sr-only">
        {uploads.map((u) => (
          <span key={u.key}>{`${u.name}: ${statusText(u, false)}`}</span>
        ))}
      </div>
      {problems.length > 0 && (
        <ul role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">
          {problems.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
````

New file `frontend/src/pages/cases/labels.ts`:

````ts
import type { BadgeTone } from "@/ui";

/** Limits shared with the API (spec 8a, sections 5 and 8). */
export const MAX_TITLE = 120;
export const MAX_TEXT = 5000;
export const MAX_FILES = 5;
export const MAX_FILE_BYTES = 10 * 1024 * 1024;
export const ACCEPT = "image/jpeg,image/png,image/webp,application/pdf";
const ACCEPTED_TYPES = ACCEPT.split(",");

export const ISSUE_STATUSES: Record<string, [string, BadgeTone]> = {
  submitted: ["Submitted", "amber"],
  under_review: ["Under review", "blue"],
  action_being_arranged: ["Action being arranged", "blue"],
  in_progress: ["In progress", "blue"],
  awaiting_completion: ["Awaiting completion", "purple"],
  resolved: ["Resolved", "green"],
  reopened: ["Reopened", "red"],
};

export const PRIORITIES: Record<string, string> = { low: "Low", normal: "Normal", high: "High", urgent: "Urgent" };

export const ISSUE_CATEGORIES: Record<string, string> = {
  plumbing: "Plumbing and water",
  heating: "Heating and hot water",
  electrical: "Electrical",
  gas: "Gas",
  appliances: "Appliances",
  damp_mould: "Damp and mould",
  doors_windows_locks: "Doors, windows and locks",
  roof_structure: "Roof and structure",
  pests: "Pests",
  outside: "Outside areas",
  other: "Other",
};

export const COMPLAINT_STATUSES: Record<string, [string, BadgeTone]> = {
  submitted: ["Submitted", "amber"],
  acknowledged: ["Acknowledged", "blue"],
  under_investigation: ["Under investigation", "blue"],
  escalated: ["Escalated", "red"],
  closed: ["Closed", "gray"],
};

export const OUTCOMES: Record<string, string> = {
  upheld: "Upheld",
  partly_upheld: "Partly upheld",
  not_upheld: "Not upheld",
  withdrawn: "Withdrawn",
};

/** "Service from the agency", or "from the owner" in a self-managed workspace. */
export function complaintCategories(selfManaged: boolean): Record<string, string> {
  return {
    service: selfManaged ? "Service from the owner" : "Service from the agency",
    repairs_handling: "Handling of repairs",
    communication: "Communication",
    staff_conduct: "Staff conduct",
    fees_charges: "Fees and charges",
    deposit: "Deposit",
    other: "Other",
  };
}

export function options(labels: Record<string, string>): { value: string; label: string }[] {
  return Object.entries(labels).map(([value, label]) => ({ value, label }));
}

export function issueStatusLabel(status: string): string {
  return ISSUE_STATUSES[status]?.[0] ?? status;
}

export function complaintStatusLabel(status: string): string {
  return COMPLAINT_STATUSES[status]?.[0] ?? status;
}

/** Client-side checks before an upload; the server checks again from the bytes. */
export function fileProblem(file: File): string | null {
  if (!ACCEPTED_TYPES.includes(file.type)) return `${file.name}: Attach a photo (JPEG, PNG or WebP) or a PDF`;
  if (file.size > MAX_FILE_BYTES) return `${file.name}: Each file must be 10 MB or smaller`;
  return null;
}

export function textProblem(value: string, max: number, message: string): string | undefined {
  const length = value.trim().length;
  return length === 0 || length > max ? message : undefined;
}
````

New file `frontend/src/pages/issues/IssueNew.tsx`:

````tsx
import { useMutation, useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { Button, Card, EmptyState, FormError, PageHeader, SelectField, Spinner, TextArea, TextField, useFocusFirstError } from "@/ui";
import { Forbidden } from "../Forbidden";
import { EvidenceUploader, blocking, readyIds, type Upload } from "../cases/EvidenceUploader";
import { ISSUE_CATEGORIES, MAX_TEXT, MAX_TITLE, options, textProblem } from "../cases/labels";
import { type Issue, useRefreshIssues } from "./queries";

const DESCRIPTION_HINT = "Say where it is, when it started and what you have noticed.";
const PHOTO_HINT = "Photos are stripped of location and camera details before they are stored.";

/** Report an issue (tenants) or record one (managing side), spec 8a, section 11. */
export function IssueNew() {
  const { can } = useAuth();
  if (!can("issues.report") && !can("issues.manage")) return <Forbidden />;
  return <IssueNewBody manage={can("issues.manage")} />;
}

function useTenantTenancies(enabled: boolean) {
  return useQuery({
    queryKey: ["tenancies", { status: "active", mine: true }],
    enabled,
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/tenancies", { params: { query: { status: "active", limit: 25 } } }));
      return [...page.items].sort((a, b) => a.start_date.localeCompare(b.start_date));
    },
  });
}

function usePropertySearch(q: string, enabled: boolean) {
  return useQuery({
    queryKey: ["properties", "issue-target", q],
    enabled,
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/properties", { params: { query: { q: q || undefined, limit: 25 } } }));
      return page.items.map((p) => ({ value: p.id, label: `${p.address_line1}, ${p.town} ${p.postcode}` }));
    },
  });
}

function usePropertyTenancies(propertyId: string) {
  return useQuery({
    queryKey: ["tenancies", { property_id: propertyId, status: "active" }],
    enabled: propertyId !== "",
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/tenancies", { params: { query: { property_id: propertyId, status: "active", limit: 25 } } }));
      return page.items.map((t) => ({ value: t.id, label: t.lead_tenant_name ? `${t.property_address} (${t.lead_tenant_name})` : t.property_address }));
    },
  });
}

function Confirmation({ issue }: { issue: Issue }) {
  const selfManaged = useSelfManaged();
  return (
    <div className="space-y-4">
      <PageHeader title={`Issue ${issue.reference} received`} />
      <Card>
        <p role="status" className="text-sm text-body">
          {selfManaged ? "We have let the owner know." : "We have let your agent know."} You can follow its progress here.
        </p>
        <Link to={`/issues/${issue.id}`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
          View issue
        </Link>
      </Card>
    </div>
  );
}

function IssueNewBody({ manage }: { manage: boolean }) {
  const selfManaged = useSelfManaged();
  const navigate = useNavigate();
  const refresh = useRefreshIssues();
  const [params] = useSearchParams();
  const [tenancyId, setTenancyId] = useState(params.get("tenancy") ?? "");
  const [propertyId, setPropertyId] = useState(params.get("property") ?? "");
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [problems, setProblems] = useState<Record<string, string | undefined>>({});
  const [attempt, setAttempt] = useState(0);
  const [created, setCreated] = useState<Issue | null>(null);
  const form = useRef<HTMLFormElement>(null);
  useFocusFirstError(form, attempt);

  const tenancies = useTenantTenancies(!manage);
  const properties = usePropertySearch(search.trim(), manage);
  const propertyTenancies = usePropertyTenancies(manage ? propertyId : "");
  const ownTenancy = tenancyId || tenancies.data?.[0]?.id || "";
  const target = manage ? { property_id: propertyId || undefined, tenancy_id: tenancyId || undefined } : { tenancy_id: ownTenancy || undefined };
  const hasTarget = manage ? propertyId !== "" : ownTenancy !== "";

  const submit = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/issues", {
          body: { ...target, category, title, description, file_ids: readyIds(uploads) },
        }),
      ),
    onSuccess: async (issue) => {
      await refresh();
      if (manage) navigate(`/issues/${issue.id}`);
      else setCreated(issue);
    },
    onError: () => setAttempt((n) => n + 1),
  });

  if (created) return <Confirmation issue={created} />;
  if (!manage && tenancies.isPending) return <Spinner />;
  if (!manage && (tenancies.data ?? []).length === 0) {
    return (
      <div className="space-y-4">
        <PageHeader title="Report an issue" back="/issues" />
        <EmptyState title="You don't have an active tenancy" text="You can report an issue while your tenancy is active." />
      </div>
    );
  }

  const server = fieldErrors(submit.error);
  const errors = { ...server, ...Object.fromEntries(Object.entries(problems).filter(([, v]) => v)) } as Record<string, string | undefined>;
  const check = () => {
    const found = {
      property_id: manage && !propertyId ? "Choose a property" : undefined,
      category: category ? undefined : "Choose a category",
      title: textProblem(title, MAX_TITLE, "Enter a short summary of up to 120 characters"),
      description: textProblem(description, MAX_TEXT, "Describe the problem in up to 5,000 characters"),
    };
    setProblems(found);
    return Object.values(found).every((v) => !v);
  };

  return (
    <div className="space-y-4">
      <PageHeader title="Report an issue" back="/issues" />
      {!manage && (
        <div role="note" className="rounded-card border border-line bg-surface p-4 text-sm text-body">
          {selfManaged ? "Your owner arranges any repair." : "Your agent arranges any repair."} This app records your report and their updates.
        </div>
      )}
      <form
        ref={form}
        noValidate
        className="space-y-4 rounded-card border border-line bg-white p-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (check()) submit.mutate();
          else setAttempt((n) => n + 1);
        }}
      >
        {!manage && (tenancies.data ?? []).length > 1 && (
          <SelectField
            label="Tenancy"
            name="tenancy_id"
            value={ownTenancy}
            onChange={setTenancyId}
            options={(tenancies.data ?? []).map((t) => ({ value: t.id, label: t.property_address }))}
            error={errors.tenancy_id}
          />
        )}
        {!manage && (tenancies.data ?? []).length === 1 && errors.tenancy_id && (
          <p role="alert" className="text-sm text-red-700">{errors.tenancy_id}</p>
        )}
        {manage && (
          <>
            <TextField label="Search by address" name="property-search" value={search} onChange={setSearch} />
            <SelectField
              label="Property"
              name="property_id"
              value={propertyId}
              onChange={(v) => {
                setPropertyId(v);
                setTenancyId("");
              }}
              options={[{ value: "", label: properties.isPending ? "Loading properties" : "Select a property" }, ...(properties.data ?? [])]}
              error={errors.property_id}
              required
            />
            <SelectField
              label="Tenancy (optional)"
              name="tenancy_id"
              value={tenancyId}
              onChange={setTenancyId}
              options={[{ value: "", label: "No tenancy" }, ...(propertyTenancies.data ?? [])]}
              error={errors.tenancy_id}
            />
          </>
        )}
        <SelectField
          label="Category"
          name="category"
          value={category}
          onChange={setCategory}
          options={[{ value: "", label: "Select a category" }, ...options(ISSUE_CATEGORIES)]}
          error={errors.category}
          required
        />
        <TextField label="Short summary" name="title" value={title} onChange={setTitle} maxLength={MAX_TITLE} error={errors.title} required />
        <TextArea
          label="What is the problem?"
          name="description"
          value={description}
          onChange={setDescription}
          maxLength={MAX_TEXT}
          hint={DESCRIPTION_HINT}
          rows={5}
          error={errors.description}
          required
        />
        <div>
          <p className="text-sm font-semibold text-navy">Photos or files</p>
          <EvidenceUploader
            label="Add photos or files"
            hint={hasTarget ? PHOTO_HINT : `${PHOTO_HINT} Choose a property first.`}
            uploads={uploads}
            onChange={setUploads}
            disabled={!hasTarget}
            presign={async (file) =>
              unwrap(await api.POST("/api/v1/issues/files/presign", { body: { ...target, filename: file.name, size_bytes: file.size } }))
            }
          />
          {errors.file_ids && <p role="alert" className="text-sm text-red-700">{errors.file_ids}</p>}
        </div>
        <FormError error={submit.error} fallback="Could not submit the issue" />
        <Button type="submit" loading={submit.isPending} disabled={blocking(uploads)}>
          Submit issue
        </Button>
      </form>
    </div>
  );
}
````

New file `frontend/src/pages/issues/IssuesList.tsx`:

````tsx
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Badge, Button, Card, CheckboxField, EmptyState, LinkRow, PageHeader, SelectField, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { ISSUE_CATEGORIES, ISSUE_STATUSES, PRIORITIES, options } from "../cases/labels";
import { ISSUES_KEY, type IssueItem } from "./queries";

const LINK = "inline-flex h-11 w-full items-center justify-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark md:w-auto";

export function IssueStatusBadge({ status }: { status: string }) {
  const [text, tone] = ISSUE_STATUSES[status] ?? [status, "gray"];
  return <Badge tone={tone}>{text}</Badge>;
}

/** Address, category, priority (when shown) and last update of a row. */
export function issueLines(i: IssueItem, showPriority: boolean): string[] {
  const second = [ISSUE_CATEGORIES[i.category] ?? i.category, showPriority ? `${PRIORITIES[i.priority]} priority` : null, `Updated ${formatDate(i.last_activity_at)}`];
  return [i.address, second.filter(Boolean).join(" · ")];
}

export function IssueRow({ issue, showPriority }: { issue: IssueItem; showPriority: boolean }) {
  return (
    <LinkRow
      to={`/issues/${issue.id}`}
      icon="alert"
      title={`${issue.reference} · ${issue.title}`}
      lines={issueLines(issue, showPriority)}
      badge={<IssueStatusBadge status={issue.status} />}
    />
  );
}

function usePropertyOptions(enabled: boolean) {
  return useQuery({
    queryKey: ["properties", "issue-filter"],
    enabled,
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/properties", { params: { query: { limit: 100 } } }));
      return page.items.map((p) => ({ value: p.id, label: `${p.address_line1}, ${p.town} ${p.postcode}` }));
    },
  });
}

/** Issues the person can see (spec 8a, section 11): open only by default, with filters. */
export function IssuesList() {
  const { can } = useAuth();
  if (!can("issues.view")) return <Forbidden />;
  return <IssuesListBody />;
}

function IssuesListBody() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const managing = can("issues.manage");
  const tenant = can("issues.report");
  const showPriority = !tenant;
  const open = params.get("open") !== "false";
  const status = params.get("status") ?? "";
  const priority = params.get("priority") ?? "";
  const category = params.get("category") ?? "";
  const property = params.get("property") ?? "";
  const mine = params.get("handler") === "me";
  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };
  const properties = usePropertyOptions(!tenant);
  const filters = { open, status, priority, category, property, mine };
  const list = useCursorList<IssueItem>([...ISSUES_KEY, filters], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/issues", {
        params: {
          query: {
            open,
            status: (status || undefined) as IssueItem["status"] | undefined,
            priority: (priority || undefined) as IssueItem["priority"] | undefined,
            category: (category || undefined) as IssueItem["category"] | undefined,
            property_id: property || undefined,
            handler: mine ? "me" : undefined,
            cursor: cursor ?? undefined,
            limit: 25,
          },
        },
      }),
    ),
  );
  const action = tenant ? (
    <Link to="/issues/new" className={LINK}>Report an issue</Link>
  ) : managing ? (
    <Link to="/issues/new" className={LINK}>Record an issue</Link>
  ) : null;
  return (
    <div className="space-y-4">
      <PageHeader title="Issues" actions={action} />
      <Card>
        <div className="grid gap-3 md:grid-cols-3">
          <SelectField label="Status" name="status" value={status} onChange={(v) => set("status", v)} options={[{ value: "", label: "Any status" }, ...options(Object.fromEntries(Object.entries(ISSUE_STATUSES).map(([k, [t]]) => [k, t])))]} />
          {showPriority && (
            <SelectField label="Priority" name="priority" value={priority} onChange={(v) => set("priority", v)} options={[{ value: "", label: "Any priority" }, ...options(PRIORITIES)]} />
          )}
          <SelectField label="Category" name="category" value={category} onChange={(v) => set("category", v)} options={[{ value: "", label: "Any category" }, ...options(ISSUE_CATEGORIES)]} />
          {!tenant && (
            <SelectField label="Property" name="property" value={property} onChange={(v) => set("property", v)} options={[{ value: "", label: "All properties" }, ...(properties.data ?? [])]} />
          )}
        </div>
        <div className="mt-2 flex flex-wrap gap-x-6">
          <CheckboxField label="Open only" name="open" checked={open} onChange={(v) => set("open", v ? "" : "false")} />
          {managing && <CheckboxField label="Assigned to me" name="mine" checked={mine} onChange={(v) => set("handler", v ? "me" : "")} />}
        </div>
      </Card>
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <EmptyState title="Couldn't load issues" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState title="No issues reported" text="Issues reported about a tenancy or a property appear here." />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((i) => (
              <li key={i.id}>
                <IssueRow issue={i} showPriority={showPriority} />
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
````

New file `frontend/src/pages/issues/queries.ts`:

````ts
import { useQueryClient } from "@tanstack/react-query";
import type { components } from "@/api/schema";
import { SUMMARY_KEY } from "@/pages/notifications/queries";

export type IssueItem = components["schemas"]["IssueListItem"];
export type Issue = components["schemas"]["IssueOut"];
export type IssueUpdate = components["schemas"]["IssueUpdateOut"];
export type IssueStatus = Issue["status"];

export const ISSUES_KEY = ["issues"] as const;

export function issueKey(id: string) {
  return ["issue", id] as const;
}

/** After a report or an update: the lists, the issue, its timeline and the bell change. */
export function useRefreshIssues() {
  const queryClient = useQueryClient();
  return async (id?: string) => {
    await queryClient.invalidateQueries({ queryKey: ISSUES_KEY });
    await queryClient.invalidateQueries({ queryKey: SUMMARY_KEY });
    if (id) await queryClient.invalidateQueries({ queryKey: issueKey(id) });
  };
}
````

Diff for `frontend/src/routes.tsx`:

````diff
diff --git a/frontend/src/routes.tsx b/frontend/src/routes.tsx
index c1df02e..400b685 100644
--- a/frontend/src/routes.tsx
+++ b/frontend/src/routes.tsx
@@ -9,6 +9,8 @@ import { AppLayout } from "@/layout/AppLayout";
 import { COMING_SOON_ROUTES, homePath, roleGroup } from "@/layout/nav";
 import { ComingSoon } from "@/pages/ComingSoon";
 import { Home } from "@/pages/Home";
+import { IssueNew } from "@/pages/issues/IssueNew";
+import { IssuesList } from "@/pages/issues/IssuesList";
 import { ConversationPage } from "@/pages/messages/ConversationPage";
 import { MessagesList } from "@/pages/messages/MessagesList";
 import { MyApplications } from "@/pages/MyApplications";
@@ -104,6 +106,8 @@ function MainRoutes() {
         <Route path="/notifications" element={<NotificationsPage />} />
         <Route path="/messages" element={<MessagesList />} />
         <Route path="/messages/:conversationId" element={<ConversationPage />} />
+        <Route path="/issues" element={<IssuesList />} />
+        <Route path="/issues/new" element={<IssueNew />} />
         <Route path="/team" element={<Team />} />
         <Route path="/properties" element={<PropertiesList />} />
         <Route path="/properties/new" element={<PropertyNew />} />
````

- [ ] **Step 4: Run the tests and the gate**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npm run lint && npm run typecheck && npm test
```

Expected: clean lint and type-check; every frontend test passes.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/layout/nav.ts frontend/src/pages/cases/EvidenceUploader.tsx frontend/src/pages/cases/labels.ts frontend/src/pages/issues/IssueNew.tsx frontend/src/pages/issues/IssuesList.tsx frontend/src/pages/issues/issues.test.tsx frontend/src/pages/issues/queries.ts frontend/src/routes.tsx frontend/src/test/fixtures.ts
git commit -m "feat(frontend): issues list and the report or record form with photo upload" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task F-2: Issue detail: files, timeline, composer, resolve, reopen, handler and priority

`/issues/:issueId` shows the reference and summary, status, priority (not to tenants), category, address, tenancy link (managing side), "Reported by {name} ({role}) on {date}" and, for the managing side, "Handler: {name}" or "Unassigned" with "Change". The description and every update carry their files: photo thumbnails, "Checking file" while pending, "This file could not be accepted" when refused, and "Download" once clean. The timeline reads oldest to newest ("{name} changed the status to In progress"). Updaters get "Add an update" with "Change status to" (choosing Resolved asks "What was done to resolve it?" and requires it) and the managing-side note; tenants get "Add a comment"; a resolved issue offers "Report that this is not fixed" ("What is still wrong?"). A tenant whose tenancy ended reads "This tenancy has ended. You can still read this issue."

**Files:**

- Create: `frontend/src/pages/cases/ChoiceDialog.tsx`
- Create: `frontend/src/pages/cases/FileGallery.tsx`
- Create: `frontend/src/pages/cases/TextDialog.tsx`
- Create: `frontend/src/pages/issues/IssueComposer.tsx`
- Create: `frontend/src/pages/issues/IssueDetail.tsx`
- Create: `frontend/src/pages/issues/IssueTimeline.tsx`
- Create: `frontend/src/pages/issues/issue-detail.test.tsx`
- Modify: `frontend/src/routes.tsx`

**Interfaces:**

- `src/pages/cases/FileGallery.tsx`: `FileGallery({ files, label })`, `fileState(file)`; `ChoiceDialog.tsx`: `ChoiceDialog`; `TextDialog.tsx`: `TextDialog` (one required text).
- `src/pages/issues/IssueTimeline.tsx`: `IssueTimeline`, `updateHeadline(update)`; `IssueComposer.tsx`: `IssueComposer({ issue, onPosted })`; `IssueDetail.tsx`: `IssueDetail` (route `/issues/:issueId`).

- [ ] **Step 1: Write the tests**

New file `frontend/src/pages/issues/issue-detail.test.tsx`:

````tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { components } from "@/api/schema";
import { externalRedirect } from "@/auth/externalRedirect";
import { AppRoutes } from "@/routes";
import { evidenceFixture, issueFixture, issueUpdateFixture, meFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

type Schemas = components["schemas"];

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

function issueServer(issue: Schemas["IssueOut"], updates: Schemas["IssueUpdateOut"][] = []) {
  server.use(
    http.get("*/api/v1/issues/:id", () => HttpResponse.json(issue)),
    http.get("*/api/v1/issues/:id/updates", () => HttpResponse.json({ items: updates, next_cursor: null })),
    http.get("*/api/v1/evidence/:id/thumbnail", ({ params }) => HttpResponse.json({ url: `https://documents.test/thumb/${String(params.id)}`, expires_in: 300 })),
  );
}

afterEach(() => vi.restoreAllMocks());

test("the managing side sees the header, files, timeline and the repair note", async () => {
  signIn("agency_staff");
  issueServer(
    issueFixture({
      priority: "high",
      handler_name: "Sam Patel",
      files: [evidenceFixture(), evidenceFixture({ id: "f-pdf", display_filename: "quote.pdf", content_type: "application/pdf", has_thumbnail: false }), evidenceFixture({ id: "f-bad", display_filename: "bad.png", scan_status: "infected", has_thumbnail: false })],
    }),
    [
      issueUpdateFixture({ id: "u-0", kind: "reported", body: "" }),
      issueUpdateFixture({ id: "u-1", kind: "status_change", from_status: "submitted", to_status: "in_progress", author: { name: "Sam Patel", role_label: "Agent", is_me: false }, body: "Plumber booked." }),
      issueUpdateFixture({ id: "u-2", kind: "handler_change", handler_name: "Sam Patel", author: { name: "Emma Carter", role_label: "Agent", is_me: true }, body: "" }),
    ],
  );
  const go = vi.spyOn(externalRedirect, "go").mockImplementation(() => undefined);
  server.use(http.get("*/api/v1/evidence/:id/download", () => HttpResponse.json({ url: "https://documents.test/get/quote", expires_in: 300 })));
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  expect(await screen.findByRole("heading", { name: "ISS-00001 · Leak under the kitchen sink" })).toBeInTheDocument();
  expect(screen.getByText("High priority")).toBeInTheDocument();
  expect(screen.getByText("Reported by Sarah Williams (Tenant) on 14 Jan 2027")).toBeInTheDocument();
  expect(screen.getByText("Handler: Sam Patel")).toBeInTheDocument();
  const files = screen.getByRole("list", { name: "Issue files" });
  expect(within(files).getByText("This file could not be accepted")).toBeInTheDocument();
  expect(within(files).queryByRole("button", { name: "Download bad.png" })).toBeNull();
  await vi.waitFor(() => expect(files.querySelector("img")).toHaveAttribute("src", "https://documents.test/thumb/f-leak"));
  await userEvent.click(within(files).getByRole("button", { name: "Download quote.pdf" }));
  await vi.waitFor(() => expect(go).toHaveBeenCalledWith("https://documents.test/get/quote"));
  const timeline = await screen.findByRole("list", { name: "Timeline" });
  expect(within(timeline).getByText("Sarah Williams reported this issue")).toBeInTheDocument();
  expect(within(timeline).getByText("Sam Patel changed the status to In progress")).toBeInTheDocument();
  expect(within(timeline).getByText("You assigned this to Sam Patel")).toBeInTheDocument();
  expect(screen.getByText("Arrange any repair yourself outside the app, then record progress here.")).toBeInTheDocument();
});

test("an updater resolves an issue with the required note", async () => {
  signIn("agency_staff");
  issueServer(issueFixture({ status: "in_progress", allowed_statuses: ["submitted", "under_review", "resolved"] }));
  let sent: unknown = null;
  server.use(
    http.post("*/api/v1/issues/:id/updates", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(issueUpdateFixture({ id: "u-new" }), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  await userEvent.selectOptions(await screen.findByLabelText("Change status to"), "resolved");
  expect(screen.getByLabelText(/What was done to resolve it\?/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Post update" }));
  expect(await screen.findByText("Say what was done to resolve it")).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText(/What was done to resolve it\?/), "Replaced the trap.");
  await userEvent.click(screen.getByRole("button", { name: "Post update" }));
  await vi.waitFor(() => expect(sent).toEqual({ body: "Replaced the trap.", status: "resolved", file_ids: [] }));
});

test("the managing side changes the handler", async () => {
  signIn("agency_admin");
  issueServer(issueFixture());
  let patched: unknown = null;
  server.use(
    http.get("*/api/v1/handlers", () => HttpResponse.json([{ user_id: "u-sam", name: "Sam Patel" }])),
    http.patch("*/api/v1/issues/:id", async ({ request }) => {
      patched = await request.json();
      return HttpResponse.json(issueFixture({ handler_name: "Sam Patel", handler_user_id: "u-sam" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  expect(await screen.findByText("Unassigned")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Change handler" }));
  const dialog = await screen.findByRole("dialog", { name: "Change handler" });
  await userEvent.selectOptions(within(dialog).getByLabelText("Handler"), "u-sam");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  await vi.waitFor(() => expect(patched).toEqual({ handler_user_id: "u-sam" }));
  await vi.waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
});

test("a tenant comments, sees no handler or priority, and reopens a resolved issue", async () => {
  signIn("tenant");
  issueServer(issueFixture({ status: "resolved", can_update: false, can_comment: true, can_reopen: true, allowed_statuses: [] }));
  let reopened: unknown = null;
  server.use(
    http.post("*/api/v1/issues/:id/reopen", async ({ request }) => {
      reopened = await request.json();
      return HttpResponse.json(issueUpdateFixture({ id: "u-new" }), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  expect(await screen.findByText("Resolved")).toBeInTheDocument();
  expect(screen.queryByText(/priority/i)).toBeNull();
  expect(screen.queryByText("Unassigned")).toBeNull();
  expect(screen.queryByLabelText("Add a comment")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Report that this is not fixed" }));
  const dialog = await screen.findByRole("dialog", { name: "Report that this is not fixed" });
  await userEvent.type(within(dialog).getByLabelText(/What is still wrong\?/), "Still dripping.");
  await userEvent.click(within(dialog).getByRole("button", { name: "Reopen issue" }));
  await vi.waitFor(() => expect(reopened).toEqual({ reason: "Still dripping.", file_ids: [] }));
});

test("a tenant adds a comment on an open issue", async () => {
  signIn("tenant");
  issueServer(issueFixture({ can_update: false, allowed_statuses: [] }));
  let sent: unknown = null;
  server.use(
    http.post("*/api/v1/issues/:id/updates", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(issueUpdateFixture(), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  expect(screen.queryByLabelText("Change status to")).toBeNull();
  await userEvent.type(await screen.findByLabelText(/Add a comment/), "It is getting worse.");
  await userEvent.click(screen.getByRole("button", { name: "Post comment" }));
  await vi.waitFor(() => expect(sent).toEqual({ body: "It is getting worse.", status: null, file_ids: [] }));
});

test("a tenant whose tenancy ended can read but not add", async () => {
  signIn("tenant");
  issueServer(issueFixture({ tenancy_status: "ended", can_update: false, can_comment: false, allowed_statuses: [] }));
  renderWithProviders(<AppRoutes />, { route: "/issues/i-leak" });
  expect(await screen.findByText("This tenancy has ended. You can still read this issue.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Post comment" })).toBeNull();
});
````

- [ ] **Step 2: Run them and see them fail**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npx vitest run src/pages/issues/issue-detail.test.tsx
```

Expected: all six tests fail: `/issues/:issueId` is not a route yet.

- [ ] **Step 3: Implement**

New file `frontend/src/pages/cases/ChoiceDialog.tsx`:

````tsx
import { useState } from "react";
import { Button, Dialog, FormError, SelectField } from "@/ui";

/** A small dialog with one choice and Save: a handler, a priority. */
export function ChoiceDialog({
  title,
  label,
  initial,
  options,
  saving,
  error,
  onSave,
  onClose,
}: {
  title: string;
  label: string;
  initial: string;
  options: { value: string; label: string }[];
  saving: boolean;
  error: unknown;
  onSave: (value: string) => void;
  onClose: () => void;
}) {
  const [value, setValue] = useState(initial);
  return (
    <Dialog open title={title} onClose={onClose}>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          onSave(value);
        }}
      >
        <SelectField label={label} name="choice" value={value} onChange={setValue} options={options} />
        <FormError error={error} fallback="Could not save the change" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={saving}>
            Save
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
````

New file `frontend/src/pages/cases/FileGallery.tsx`:

````tsx
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { externalRedirect } from "@/auth/externalRedirect";
import { sizeText } from "@/pages/messages/labels";
import { Button, useToast } from "@/ui";

type FileOut = components["schemas"]["FileOut"];

/** What people see instead of a download while a file is not clean (spec 8a, section 11). */
export function fileState(f: FileOut): string | null {
  if (f.display_filename === "") return "File removed under the retention policy";
  if (f.scan_status === "pending") return "Checking file";
  if (f.scan_status !== "clean") return "This file could not be accepted";
  return null;
}

function Thumbnail({ file }: { file: FileOut }) {
  const link = useQuery({
    queryKey: ["evidence-thumbnail", file.id],
    staleTime: 4 * 60 * 1000,
    queryFn: async () => unwrap(await api.GET("/api/v1/evidence/{file_id}/thumbnail", { params: { path: { file_id: file.id } } })),
  });
  if (!link.data) return <span className="block h-20 w-20 rounded-lg bg-surface" aria-hidden />;
  return <img src={link.data.url} alt="" className="h-20 w-20 rounded-lg object-cover" />;
}

function FileItem({ file }: { file: FileOut }) {
  const toast = useToast();
  const state = fileState(file);
  const download = useMutation({
    mutationFn: async () => unwrap(await api.GET("/api/v1/evidence/{file_id}/download", { params: { path: { file_id: file.id } } })),
    onSuccess: (out) => externalRedirect.go(out.url),
    onError: (e) => toast.show(errorText(e, "Could not download the file"), "error"),
  });
  const picture = state === null && file.has_thumbnail;
  return (
    <li className="flex items-center justify-between gap-3 rounded-xl border border-line px-3 py-2 text-sm">
      <span className="flex min-w-0 items-center gap-3">
        {picture && <Thumbnail file={file} />}
        <span className="min-w-0">
          <span className="block truncate font-semibold text-navy">{file.display_filename || "Removed file"}</span>
          <span className="block text-xs text-body">{state ?? sizeText(file.size_bytes)}</span>
        </span>
      </span>
      {state === null && (
        <Button variant="ghost" loading={download.isPending} onClick={() => download.mutate()} aria-label={`Download ${file.display_filename}`}>
          Download
        </Button>
      )}
    </li>
  );
}

/** Photos and files of an issue, a complaint or one of their updates: photos as thumbnails,
 * PDFs as file rows, each with "Download" once it is clean. */
export function FileGallery({ files, label = "Files" }: { files: FileOut[]; label?: string }) {
  if (files.length === 0) return null;
  return (
    <ul aria-label={label} className="space-y-1">
      {files.map((f) => (
        <FileItem key={f.id} file={f} />
      ))}
    </ul>
  );
}
````

New file `frontend/src/pages/cases/TextDialog.tsx`:

````tsx
import { useState } from "react";
import { fieldErrors } from "@/api/errors";
import { Button, Dialog, FormError, TextArea } from "@/ui";
import { MAX_TEXT } from "./labels";

/** A dialog that asks for one required text: "What is still wrong?", "Why is this being escalated?". */
export function TextDialog({
  title,
  label,
  submitLabel,
  saving,
  error,
  field,
  onSave,
  onClose,
}: {
  title: string;
  label: string;
  submitLabel: string;
  saving: boolean;
  error: unknown;
  field: string;
  onSave: (value: string) => void;
  onClose: () => void;
}) {
  const [value, setValue] = useState("");
  const [missing, setMissing] = useState(false);
  const server = fieldErrors(error)[field];
  return (
    <Dialog open title={title} onClose={onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (value.trim() === "") setMissing(true);
          else onSave(value);
        }}
      >
        <TextArea label={label} name={field} value={value} onChange={setValue} maxLength={MAX_TEXT} rows={4} required error={missing ? "Add a note to explain this change" : server} />
        <FormError error={server ? null : error} fallback="Could not save the change" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={saving}>
            {submitLabel}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
````

New file `frontend/src/pages/issues/IssueComposer.tsx`:

````tsx
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { Button, FormError, SelectField, TextArea } from "@/ui";
import { EvidenceUploader, blocking, readyIds, type Upload } from "../cases/EvidenceUploader";
import { MAX_TEXT, issueStatusLabel } from "../cases/labels";
import type { Issue } from "./queries";

/** "Add an update" for updaters (with "Change status to") and "Add a comment" for tenants. */
export function IssueComposer({ issue, onPosted }: { issue: Issue; onPosted: () => Promise<void> }) {
  const updater = issue.can_update;
  const [body, setBody] = useState("");
  const [status, setStatus] = useState("");
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [missing, setMissing] = useState(false);
  const resolving = status === "resolved";
  const post = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/issues/{issue_id}/updates", {
          params: { path: { issue_id: issue.id } },
          body: { body, status: (status || null) as Issue["status"] | null, file_ids: readyIds(uploads) },
        }),
      ),
    onSuccess: async () => {
      setBody("");
      setStatus("");
      setUploads([]);
      setMissing(false);
      await onPosted();
    },
  });
  const errors = fieldErrors(post.error);
  const label = resolving ? "What was done to resolve it?" : updater ? "Add an update" : "Add a comment";
  return (
    <form
      noValidate
      className="space-y-3 rounded-card border border-line bg-white p-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (body.trim() === "" && (resolving || !status)) {
          setMissing(true);
          return;
        }
        post.mutate();
      }}
    >
      <TextArea
        label={label}
        name="body"
        value={body}
        onChange={setBody}
        maxLength={MAX_TEXT}
        rows={3}
        required={resolving || !status}
        error={missing ? (resolving ? "Say what was done to resolve it" : "Enter your update") : errors.body}
      />
      {updater && (
        <SelectField
          label="Change status to"
          name="status"
          value={status}
          onChange={setStatus}
          options={[{ value: "", label: "No change" }, ...issue.allowed_statuses.map((s) => ({ value: s, label: issueStatusLabel(s) }))]}
          error={errors.status}
        />
      )}
      <EvidenceUploader
        label="Attach photos or files"
        uploads={uploads}
        onChange={setUploads}
        presign={async (file) =>
          unwrap(
            await api.POST("/api/v1/issues/{issue_id}/files/presign", {
              params: { path: { issue_id: issue.id } },
              body: { filename: file.name, size_bytes: file.size },
            }),
          )
        }
      />
      {errors.file_ids && <p role="alert" className="text-sm text-red-700">{errors.file_ids}</p>}
      <FormError error={post.error && !errors.body && !errors.file_ids ? post.error : null} fallback="Could not post the update" />
      <Button type="submit" loading={post.isPending} disabled={blocking(uploads)}>
        {updater ? "Post update" : "Post comment"}
      </Button>
    </form>
  );
}
````

New file `frontend/src/pages/issues/IssueDetail.tsx`:

````tsx
import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate } from "@/lib/format";
import { Badge, Button, Card, LoadError, PageHeader, Spinner } from "@/ui";
import { ChoiceDialog } from "../cases/ChoiceDialog";
import { FileGallery } from "../cases/FileGallery";
import { ISSUE_CATEGORIES, PRIORITIES, options } from "../cases/labels";
import { TextDialog } from "../cases/TextDialog";
import { IssueComposer } from "./IssueComposer";
import { IssueStatusBadge } from "./IssuesList";
import { IssueTimeline } from "./IssueTimeline";
import { issueKey, type Issue, useRefreshIssues } from "./queries";

const UNASSIGNED = "";

function useIssue(id: string) {
  return useQuery({
    queryKey: issueKey(id),
    queryFn: async () => unwrap(await api.GET("/api/v1/issues/{issue_id}", { params: { path: { issue_id: id } } })),
  });
}

function useHandlers(enabled: boolean) {
  return useQuery({
    queryKey: ["handlers", "issues"],
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/handlers", { params: { query: { for: "issues" } } })),
  });
}

function usePatch(issue: Issue, done: () => void) {
  const refresh = useRefreshIssues();
  return useMutation({
    mutationFn: async (body: { priority?: Issue["priority"]; handler_user_id?: string | null }) =>
      unwrap(await api.PATCH("/api/v1/issues/{issue_id}", { params: { path: { issue_id: issue.id } }, body })),
    onSuccess: async () => {
      done();
      await refresh(issue.id);
    },
  });
}

function Header({ issue, manage }: { issue: Issue; manage: boolean }) {
  const { can } = useAuth();
  const [editing, setEditing] = useState<"handler" | "priority" | null>(null);
  const handlers = useHandlers(manage && editing === "handler");
  const patch = usePatch(issue, () => setEditing(null));
  const tenant = can("issues.report");
  const close = () => {
    setEditing(null);
    patch.reset();
  };
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2">
        <IssueStatusBadge status={issue.status} />
        {!tenant && <Badge tone={issue.priority === "urgent" || issue.priority === "high" ? "red" : "gray"}>{`${PRIORITIES[issue.priority]} priority`}</Badge>}
        <Badge tone="gray">{ISSUE_CATEGORIES[issue.category] ?? issue.category}</Badge>
      </div>
      <dl className="mt-3 space-y-1 text-sm text-body">
        <div>
          <dt className="sr-only">Address</dt>
          <dd className="font-semibold text-navy">{issue.address}</dd>
        </div>
        {issue.tenancy_id && !tenant && (
          <div>
            <dt className="sr-only">Tenancy</dt>
            <dd>
              <Link className="font-semibold text-primary" to={`/tenancies/${issue.tenancy_id}`}>
                View tenancy
              </Link>
            </dd>
          </div>
        )}
        <div>
          <dt className="sr-only">Reported</dt>
          <dd>{`Reported by ${issue.reported_by.is_me ? "you" : issue.reported_by.name} (${issue.reported_by.role_label}) on ${formatDate(issue.reported_at)}`}</dd>
        </div>
        {manage && (
          <div className="flex items-center gap-2">
            <dt className="sr-only">Handler</dt>
            <dd>{issue.handler_name ? `Handler: ${issue.handler_name}` : "Unassigned"}</dd>
            <button type="button" className="min-h-11 text-sm font-semibold text-primary" aria-label="Change handler" onClick={() => setEditing("handler")}>
              Change
            </button>
          </div>
        )}
        {issue.can_update && (
          <div className="flex items-center gap-2">
            <dt className="sr-only">Priority</dt>
            <dd>{`Priority: ${PRIORITIES[issue.priority]}`}</dd>
            <button type="button" className="min-h-11 text-sm font-semibold text-primary" aria-label="Change priority" onClick={() => setEditing("priority")}>
              Change
            </button>
          </div>
        )}
      </dl>
      {editing === "handler" &&
        (handlers.isPending ? (
          <Spinner />
        ) : (
          <ChoiceDialog
            title="Change handler"
            label="Handler"
            initial={issue.handler_user_id ?? UNASSIGNED}
            options={[{ value: UNASSIGNED, label: "Unassigned" }, ...(handlers.data ?? []).map((h) => ({ value: h.user_id, label: h.name }))]}
            saving={patch.isPending}
            error={patch.error ?? handlers.error}
            onSave={(v) => patch.mutate({ handler_user_id: v || null })}
            onClose={close}
          />
        ))}
      {editing === "priority" && (
        <ChoiceDialog
          title="Change priority"
          label="Priority"
          initial={issue.priority}
          options={options(PRIORITIES)}
          saving={patch.isPending}
          error={patch.error}
          onSave={(v) => patch.mutate({ priority: v as Issue["priority"] })}
          onClose={close}
        />
      )}
    </Card>
  );
}

function Reopen({ issue, onDone }: { issue: Issue; onDone: () => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const reopen = useMutation({
    mutationFn: async (reason: string) =>
      unwrap(await api.POST("/api/v1/issues/{issue_id}/reopen", { params: { path: { issue_id: issue.id } }, body: { reason, file_ids: [] } })),
    onSuccess: async () => {
      setOpen(false);
      await onDone();
    },
  });
  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}>
        Report that this is not fixed
      </Button>
      {open && (
        <TextDialog
          title="Report that this is not fixed"
          label="What is still wrong?"
          submitLabel="Reopen issue"
          field="reason"
          saving={reopen.isPending}
          error={reopen.error}
          onSave={(reason) => reopen.mutate(reason)}
          onClose={() => {
            setOpen(false);
            reopen.reset();
          }}
        />
      )}
    </>
  );
}

/** One issue (spec 8a, section 11): header, description and files, the timeline oldest to newest,
 * and the composer or the reopen action for the people who may use them. */
export function IssueDetail() {
  const { issueId = "" } = useParams();
  const { can } = useAuth();
  const issue = useIssue(issueId);
  const refresh = useRefreshIssues();
  const updates = useInfiniteQuery({
    queryKey: [...issueKey(issueId), "updates"],
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET("/api/v1/issues/{issue_id}/updates", {
          params: { path: { issue_id: issueId }, query: { cursor: pageParam ?? undefined, limit: 50 } },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? null,
  });
  if (issue.isPending) return <Spinner />;
  if (issue.error) return <LoadError error={issue.error} thing="issue" onRetry={() => void issue.refetch()} />;
  const i = issue.data;
  const manage = can("issues.manage");
  const tenant = can("issues.report");
  const ended = tenant && i.tenancy_status !== null && i.tenancy_status !== "active";
  const after = async () => {
    await refresh(i.id);
  };
  return (
    <div className="space-y-4">
      <PageHeader title={`${i.reference} · ${i.title}`} back="/issues" />
      <Header issue={i} manage={manage} />
      <Card title="Description">
        <p className="whitespace-pre-wrap break-words text-sm text-navy">{i.description}</p>
        <div className="mt-3">
          <FileGallery files={i.files} label="Issue files" />
        </div>
      </Card>
      {ended && (
        <div role="note" className="rounded-card border border-line bg-surface p-4 text-sm text-body">
          This tenancy has ended. You can still read this issue.
        </div>
      )}
      {updates.isPending ? (
        <Spinner />
      ) : updates.error ? (
        <LoadError error={updates.error} thing="timeline" onRetry={() => void updates.refetch()} />
      ) : (
        <IssueTimeline updates={(updates.data?.pages ?? []).flatMap((p) => p.items)} />
      )}
      {updates.hasNextPage && (
        <Button variant="secondary" className="w-full" loading={updates.isFetchingNextPage} onClick={() => void updates.fetchNextPage()}>
          Load more
        </Button>
      )}
      {i.can_reopen && <Reopen issue={i} onDone={after} />}
      {i.can_update && !tenant && (
        <p role="note" className="text-sm text-body">
          Arrange any repair yourself outside the app, then record progress here.
        </p>
      )}
      {(i.can_update || i.can_comment) && i.status !== "resolved" && <IssueComposer issue={i} onPosted={after} />}
    </div>
  );
}
````

New file `frontend/src/pages/issues/IssueTimeline.tsx`:

````tsx
import { formatDateTime } from "@/lib/format";
import { FileGallery } from "../cases/FileGallery";
import { PRIORITIES, issueStatusLabel } from "../cases/labels";
import type { IssueUpdate } from "./queries";

/** The headline of one timeline entry: "Sam Patel changed the status to In progress". */
export function updateHeadline(u: IssueUpdate): string {
  const who = u.author.is_me ? "You" : u.author.name;
  switch (u.kind) {
    case "reported":
      return `${who} reported this issue`;
    case "status_change":
      return `${who} changed the status to ${issueStatusLabel(u.to_status ?? "")}`;
    case "priority_change":
      return `${who} changed the priority to ${PRIORITIES[u.priority ?? ""] ?? u.priority}`;
    case "handler_change":
      return u.handler_name ? `${who} assigned this to ${u.handler_name}` : `${who} removed the handler`;
    default:
      return who;
  }
}

/** Oldest to newest: comments, status, priority and handler changes, each with its files. */
export function IssueTimeline({ updates }: { updates: IssueUpdate[] }) {
  return (
    <ol aria-label="Timeline" className="space-y-3">
      {updates.map((u) => (
        <li key={u.id} aria-label={updateHeadline(u)} className="space-y-2 rounded-card border border-line bg-white p-3">
          <p className="text-xs text-body">
            <span className="font-semibold text-navy">{updateHeadline(u)}</span> · {u.author.role_label} · {formatDateTime(u.created_at)}
          </p>
          {u.blanked ? (
            <p className="text-sm italic text-body">This update was removed under the retention policy.</p>
          ) : (
            u.body && <p className="whitespace-pre-wrap break-words text-sm text-navy">{u.body}</p>
          )}
          <FileGallery files={u.files} label="Update files" />
        </li>
      ))}
    </ol>
  );
}
````

Diff for `frontend/src/routes.tsx`:

````diff
diff --git a/frontend/src/routes.tsx b/frontend/src/routes.tsx
index 400b685..3cf139a 100644
--- a/frontend/src/routes.tsx
+++ b/frontend/src/routes.tsx
@@ -9,6 +9,7 @@ import { AppLayout } from "@/layout/AppLayout";
 import { COMING_SOON_ROUTES, homePath, roleGroup } from "@/layout/nav";
 import { ComingSoon } from "@/pages/ComingSoon";
 import { Home } from "@/pages/Home";
+import { IssueDetail } from "@/pages/issues/IssueDetail";
 import { IssueNew } from "@/pages/issues/IssueNew";
 import { IssuesList } from "@/pages/issues/IssuesList";
 import { ConversationPage } from "@/pages/messages/ConversationPage";
@@ -108,6 +109,7 @@ function MainRoutes() {
         <Route path="/messages/:conversationId" element={<ConversationPage />} />
         <Route path="/issues" element={<IssuesList />} />
         <Route path="/issues/new" element={<IssueNew />} />
+        <Route path="/issues/:issueId" element={<IssueDetail />} />
         <Route path="/team" element={<Team />} />
         <Route path="/properties" element={<PropertiesList />} />
         <Route path="/properties/new" element={<PropertyNew />} />
````

- [ ] **Step 4: Run the tests and the gate**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npm run lint && npm run typecheck && npm test
```

Expected: clean lint and type-check; every frontend test passes.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/cases/ChoiceDialog.tsx frontend/src/pages/cases/FileGallery.tsx frontend/src/pages/cases/TextDialog.tsx frontend/src/pages/issues/IssueComposer.tsx frontend/src/pages/issues/IssueDetail.tsx frontend/src/pages/issues/IssueTimeline.tsx frontend/src/pages/issues/issue-detail.test.tsx frontend/src/routes.tsx
git commit -m "feat(frontend): issue detail with files, timeline, composer, reopen, handler and priority" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task F-3: Complaints: list, form and detail for the managing side, the complainant and landlords

`/complaints` lists a tenant's own complaints ("Make a complaint"), all complaints for the managing side with filters for status, category, property, "Overdue only" and "Assigned to me" ("Record a complaint"), and summaries for landlords without the summary text; overdue rows carry an "Overdue" badge. `/complaints/new` has the intro pointing to issues, the categories with "Service from the agency" (or "from the owner"), and for the managing side "Tenant" and "Date received". `/complaints/:complaintId` serves three audiences: the managing side (deadline and handler with "Change", "Acknowledge", "Start investigation", "Escalate" asking why, "Close complaint" asking for an outcome and a final response, internal entries tinted and labelled, and a composer defaulting to "Internal note" whose responses ask to confirm "The tenant will see this response."), the complainant ("Being handled by your agent", shared timeline, "Add to your complaint", the outcome and final response at the top once closed) and landlords (the summary card and the confidentiality note). The icon `flag` is added.

**Files:**

- Modify: `frontend/src/layout/Icon.tsx`
- Create: `frontend/src/pages/complaints/ComplaintComposer.tsx`
- Create: `frontend/src/pages/complaints/ComplaintDetail.tsx`
- Create: `frontend/src/pages/complaints/ComplaintNew.tsx`
- Create: `frontend/src/pages/complaints/ComplaintTimeline.tsx`
- Create: `frontend/src/pages/complaints/ComplaintsList.tsx`
- Create: `frontend/src/pages/complaints/complaints.test.tsx`
- Create: `frontend/src/pages/complaints/queries.ts`
- Modify: `frontend/src/routes.tsx`
- Modify: `frontend/src/test/fixtures.ts`

**Interfaces:**

- `src/pages/complaints/queries.ts`: `COMPLAINTS_KEY`, `complaintKey(id)`, `isFull(complaint)`, `useRefreshComplaints()`.
- `ComplaintsList.tsx`: `ComplaintsList`, `ComplaintRow`, `ComplaintStatusBadge`, `ComplaintBadges`; `ComplaintNew.tsx`: `ComplaintNew`; `ComplaintDetail.tsx`: `ComplaintDetail`; `ComplaintTimeline.tsx`: `ComplaintTimeline`, `complaintHeadline`; `ComplaintComposer.tsx`: `ComplaintComposer` (routes `/complaints`, `/complaints/new`, `/complaints/:complaintId`).
- `src/test/fixtures.ts`: `complaintItemFixture`, `complaintFixture`, `complaintSummaryFixture`, `complaintUpdateFixture`.

- [ ] **Step 1: Write the tests**

New file `frontend/src/pages/complaints/complaints.test.tsx`:

````tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { components } from "@/api/schema";
import { AppRoutes } from "@/routes";
import {
  PROPERTY_LIST,
  TENANCY_LIST,
  TENANT_SARAH,
  complaintFixture,
  complaintItemFixture,
  complaintSummaryFixture,
  complaintUpdateFixture,
  meFixture,
  tenancyFixture,
  type Role,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

type Schemas = components["schemas"];

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

function complaintServer(c: Schemas["ComplaintOut"] | Schemas["ComplaintSummaryOut"], updates: Schemas["ComplaintUpdateOut"][] = []) {
  server.use(
    http.get("*/api/v1/complaints/:id", () => HttpResponse.json(c)),
    http.get("*/api/v1/complaints/:id/updates", () => HttpResponse.json({ items: updates, next_cursor: null })),
  );
}

test("the managing side lists complaints with an overdue badge and filters", async () => {
  signIn("agency_staff");
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("*/api/v1/properties", () => HttpResponse.json({ items: PROPERTY_LIST, next_cursor: null })),
    http.get("*/api/v1/complaints", ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json({ items: [complaintItemFixture({ overdue: true })], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/complaints" });
  const row = await screen.findByRole("link", { name: /CMP-00001 · Unexpected admin fee/ });
  expect(within(row).getByText("Overdue")).toBeInTheDocument();
  expect(within(row).getByText("Fees and charges · Received 14 Jan 2027")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Record a complaint" })).toBeInTheDocument();
  await userEvent.click(screen.getByLabelText("Overdue only"));
  await vi.waitFor(() => expect(asked.at(-1)?.get("overdue")).toBe("true"));
});

test("landlords see summaries without the summary text and no filters", async () => {
  signIn("landlord");
  server.use(
    http.get("*/api/v1/complaints", () => HttpResponse.json({ items: [complaintItemFixture({ level: "summary", title: null })], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/complaints" });
  expect(await screen.findByRole("link", { name: /^CMP-00001/ })).toBeInTheDocument();
  expect(screen.queryByText(/Unexpected admin fee/)).toBeNull();
  expect(screen.queryByLabelText("Status")).toBeNull();
  expect(screen.queryByRole("link", { name: /complaint/i })).toBeNull();
});

test("a tenant makes a complaint and sees the confirmation", async () => {
  signIn("tenant");
  let sent: unknown = null;
  server.use(
    http.get("*/api/v1/complaints", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.post("*/api/v1/complaints", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(complaintFixture({ can_manage: false }), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/complaints" });
  expect(await screen.findByText("No complaints")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("link", { name: "Make a complaint" }));
  expect(await screen.findByRole("heading", { name: "Make a complaint" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "report an issue" })).toHaveAttribute("href", "/issues/new");
  expect(screen.getByRole("option", { name: "Service from the agency" })).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText(/Category/), "fees_charges");
  await userEvent.type(screen.getByLabelText(/Short summary/), "Unexpected admin fee");
  await userEvent.type(screen.getByLabelText(/Your complaint/), "Not in my agreement.");
  await userEvent.click(screen.getByRole("button", { name: "Submit complaint" }));
  expect(await screen.findByRole("heading", { name: "Complaint CMP-00001 received" })).toBeInTheDocument();
  expect(screen.getByText("You will see updates here.")).toBeInTheDocument();
  expect(sent).toEqual({ tenancy_id: "t-riverside", category: "fees_charges", title: "Unexpected admin fee", description: "Not in my agreement.", file_ids: [] });
});

test("the managing side records a complaint for a tenant with the date received", async () => {
  signIn("agency_admin");
  let sent: unknown = null;
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/:id", () => HttpResponse.json(tenancyFixture())),
    http.post("*/api/v1/complaints", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(complaintFixture(), { status: 201 });
    }),
  );
  complaintServer(complaintFixture());
  renderWithProviders(<AppRoutes />, { route: "/complaints/new" });
  await userEvent.click(await screen.findByRole("button", { name: "Submit complaint" }));
  expect(await screen.findByText("Choose a tenancy")).toBeInTheDocument();
  expect(screen.getByText("Choose a tenant of this tenancy")).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText(/^Tenancy/), "t-riverside");
  await userEvent.selectOptions(await screen.findByLabelText(/^Tenant/), String(TENANT_SARAH.user_id));
  await userEvent.type(screen.getByLabelText(/Date received/), "2027-01-10");
  await userEvent.selectOptions(screen.getByLabelText(/Category/), "communication");
  await userEvent.type(screen.getByLabelText(/Short summary/), "No replies");
  await userEvent.type(screen.getByLabelText(/Your complaint/), "Phoned three times.");
  await userEvent.click(screen.getByRole("button", { name: "Submit complaint" }));
  await vi.waitFor(() =>
    expect(sent).toEqual({
      tenancy_id: "t-riverside",
      category: "communication",
      title: "No replies",
      description: "Phoned three times.",
      file_ids: [],
      complainant_user_id: TENANT_SARAH.user_id,
      received_on: "2027-01-10",
    }),
  );
});

test("the managing side sees internal notes, acknowledges and sends a confirmed response", async () => {
  signIn("agency_staff");
  complaintServer(complaintFixture(), [
    complaintUpdateFixture({ id: "cu-0", kind: "submitted", body: "" }),
    complaintUpdateFixture({ id: "cu-1", kind: "internal_note", visibility: "internal", author: { name: "Sam Patel", role_label: "Agent", is_me: false }, body: "Check the fee schedule." }),
  ]);
  const statuses: unknown[] = [];
  let sent: unknown = null;
  server.use(
    http.post("*/api/v1/complaints/:id/status", async ({ request }) => {
      statuses.push(await request.json());
      return HttpResponse.json(complaintUpdateFixture({ id: "cu-s", kind: "status_change" }));
    }),
    http.post("*/api/v1/complaints/:id/updates", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(complaintUpdateFixture({ id: "cu-r", kind: "response" }), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  expect(await screen.findByText("Complainant: Sarah Williams")).toBeInTheDocument();
  expect(screen.getByText("Response due 11 Feb 2027")).toBeInTheDocument();
  expect(screen.getByText("Unassigned")).toBeInTheDocument();
  const timeline = await screen.findByRole("list", { name: "Timeline" });
  const note = within(timeline).getByRole("listitem", { name: "Sam Patel added an internal note" });
  expect(within(note).getByText("Internal note: not visible to the tenant")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Acknowledge" }));
  await vi.waitFor(() => expect(statuses).toEqual([{ status: "acknowledged", note: "" }]));
  expect(screen.getByLabelText("Type")).toHaveDisplayValue("Internal note");
  await userEvent.selectOptions(screen.getByLabelText("Type"), "response");
  await userEvent.type(screen.getByLabelText(/^Response to the tenant/), "We are refunding the fee.");
  await userEvent.click(screen.getByRole("button", { name: "Send response" }));
  const confirm = await screen.findByRole("dialog", { name: "Send this response?" });
  expect(confirm).toHaveTextContent("The tenant will see this response.");
  expect(sent).toBeNull();
  await userEvent.click(within(confirm).getByRole("button", { name: "Send response" }));
  await vi.waitFor(() => expect(sent).toEqual({ kind: "response", body: "We are refunding the fee.", file_ids: [] }));
});

test("escalating asks why and closing asks for an outcome and a final response", async () => {
  signIn("agency_admin");
  complaintServer(complaintFixture({ status: "under_investigation" }));
  const statuses: unknown[] = [];
  let closed: unknown = null;
  server.use(
    http.post("*/api/v1/complaints/:id/status", async ({ request }) => {
      statuses.push(await request.json());
      return HttpResponse.json(complaintUpdateFixture({ id: "cu-s", kind: "status_change" }));
    }),
    http.post("*/api/v1/complaints/:id/close", async ({ request }) => {
      closed = await request.json();
      return HttpResponse.json(complaintUpdateFixture({ id: "cu-c", kind: "closed" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  expect(await screen.findByRole("button", { name: "Escalate" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Acknowledge" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Escalate" }));
  const why = await screen.findByRole("dialog", { name: "Escalate complaint" });
  await userEvent.type(within(why).getByLabelText(/Why is this being escalated\?/), "Tenant asked for a manager.");
  await userEvent.click(within(why).getByRole("button", { name: "Escalate" }));
  await vi.waitFor(() => expect(statuses).toEqual([{ status: "escalated", note: "Tenant asked for a manager." }]));
  await userEvent.click(screen.getByRole("button", { name: "Close complaint" }));
  const dialog = await screen.findByRole("dialog", { name: "Close complaint" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Close complaint" }));
  expect(await within(dialog).findByText("Choose an outcome")).toBeInTheDocument();
  expect(within(dialog).getByText("Write the final response to the tenant")).toBeInTheDocument();
  await userEvent.selectOptions(within(dialog).getByLabelText(/Outcome/), "partly_upheld");
  await userEvent.type(within(dialog).getByLabelText(/Final response to the tenant/), "We will refund half.");
  await userEvent.click(within(dialog).getByRole("button", { name: "Close complaint" }));
  await vi.waitFor(() => expect(closed).toEqual({ outcome: "partly_upheld", final_response: "We will refund half.", file_ids: [] }));
});

test("the complainant sees no handler, adds to the complaint, and sees the outcome once closed", async () => {
  signIn("tenant");
  complaintServer(complaintFixture({ can_manage: false, complainant: { name: "Emma Carter", is_me: true } }));
  let sent: unknown = null;
  server.use(
    http.post("*/api/v1/complaints/:id/updates", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(complaintUpdateFixture(), { status: 201 });
    }),
  );
  const view = renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  expect(await screen.findByText("Being handled by your agent")).toBeInTheDocument();
  expect(screen.queryByText("Unassigned")).toBeNull();
  expect(screen.queryByLabelText("Type")).toBeNull();
  await userEvent.type(screen.getByLabelText(/Add to your complaint/), "Any news?");
  await userEvent.click(screen.getByRole("button", { name: "Add to your complaint" }));
  await vi.waitFor(() => expect(sent).toEqual({ kind: "comment", body: "Any news?", file_ids: [] }));
  view.unmount();
  complaintServer(complaintFixture({ status: "closed", outcome: "upheld", can_manage: false, can_comment: false }), [
    complaintUpdateFixture({ id: "cu-c", kind: "closed", outcome: "upheld", body: "We are sorry and have refunded the fee." }),
  ]);
  renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  const outcome = await screen.findByRole("region", { name: "Outcome" });
  expect(within(outcome).getByText("Outcome: Upheld")).toBeInTheDocument();
  expect(within(outcome).getByText("We are sorry and have refunded the fee.")).toBeInTheDocument();
  expect(screen.queryByLabelText(/Add to your complaint/)).toBeNull();
});

test("a landlord sees the summary card only", async () => {
  signIn("landlord");
  complaintServer(complaintSummaryFixture());
  renderWithProviders(<AppRoutes />, { route: "/complaints/c-fees" });
  expect(await screen.findByRole("heading", { name: "Complaint CMP-00001" })).toBeInTheDocument();
  expect(screen.getByText("Complaint details are kept confidential between the tenant and the agency.")).toBeInTheDocument();
  expect(screen.getByText("Acknowledged")).toBeInTheDocument();
  expect(screen.getByText("Yes")).toBeInTheDocument();
  expect(screen.queryByRole("list", { name: "Timeline" })).toBeNull();
});
````

Diff for `frontend/src/test/fixtures.ts`:

````diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index 0862618..63a57fe 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -723,3 +723,80 @@ export function issueUpdateFixture(overrides: Partial<Schemas["IssueUpdateOut"]>
     ...overrides,
   };
 }
+
+export function complaintItemFixture(overrides: Partial<Schemas["ComplaintListItem"]> = {}): Schemas["ComplaintListItem"] {
+  return {
+    level: "full",
+    id: "c-fees",
+    reference: "CMP-00001",
+    title: "Unexpected admin fee",
+    category: "fees_charges",
+    status: "submitted",
+    property_id: "p-riverside",
+    address: "24 Riverside Apartments, London E14 2AB",
+    received_on: "2027-01-14",
+    response_due_on: "2027-02-11",
+    overdue: false,
+    outcome: null,
+    closed_at: null,
+    last_activity_at: "2027-01-14T10:30:00Z",
+    handler_name: null,
+    ...overrides,
+  };
+}
+
+export function complaintFixture(overrides: Partial<Schemas["ComplaintOut"]> = {}): Schemas["ComplaintOut"] {
+  return {
+    ...complaintItemFixture(),
+    level: "full",
+    title: "Unexpected admin fee",
+    tenancy_id: "t-riverside",
+    description: "I was charged a fee that was not in my agreement.",
+    complainant: { name: "Sarah Williams", is_me: false },
+    recorded_by_role: "Tenant",
+    files: [],
+    handler_user_id: null,
+    escalated_at: null,
+    tenancy_status: "active",
+    can_comment: true,
+    can_manage: true,
+    ...overrides,
+  };
+}
+
+export function complaintSummaryFixture(overrides: Partial<Schemas["ComplaintSummaryOut"]> = {}): Schemas["ComplaintSummaryOut"] {
+  return {
+    level: "summary",
+    id: "c-fees",
+    reference: "CMP-00001",
+    category: "fees_charges",
+    status: "acknowledged",
+    property_id: "p-riverside",
+    address: "24 Riverside Apartments, London E14 2AB",
+    received_on: "2027-01-14",
+    response_due_on: "2027-02-11",
+    overdue: true,
+    outcome: null,
+    closed_at: null,
+    ...overrides,
+  };
+}
+
+export function complaintUpdateFixture(overrides: Partial<Schemas["ComplaintUpdateOut"]> = {}): Schemas["ComplaintUpdateOut"] {
+  return {
+    id: "cu-1",
+    kind: "comment",
+    visibility: "shared",
+    author: { name: "Sarah Williams", role_label: "Tenant", is_me: false },
+    from_status: null,
+    to_status: null,
+    response_due_on: null,
+    outcome: null,
+    handler_name: null,
+    body: "Any news?",
+    blanked: false,
+    files: [],
+    created_at: "2027-01-15T09:00:00Z",
+    ...overrides,
+  };
+}
````

- [ ] **Step 2: Run them and see them fail**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npx vitest run src/pages/complaints
```

Expected: all eight tests fail: the complaint routes do not exist yet.

- [ ] **Step 3: Implement**

Diff for `frontend/src/layout/Icon.tsx`:

````diff
diff --git a/frontend/src/layout/Icon.tsx b/frontend/src/layout/Icon.tsx
index d65f866..9e45eb9 100644
--- a/frontend/src/layout/Icon.tsx
+++ b/frontend/src/layout/Icon.tsx
@@ -6,6 +6,7 @@ const PATHS = {
   wallet: "M3 7a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 10h18",
   clip: "M9 4h6a1 1 0 0 1 1 1v1H8V5a1 1 0 0 1 1-1M8 6H6a1 1 0 0 0-1 1v13a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V7a1 1 0 0 0-1-1h-2M9 14l2 2 4-4",
   alert: "M12 3l9 16H3zM12 10v4M12 17h.01",
+  flag: "M5 21V4M5 4h11l-2 4 2 4H5",
   msg: "M21 12a8 8 0 0 1-11.6 7.1L3 21l1.9-6.4A8 8 0 1 1 21 12",
   receipt: "M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6",
   activity: "M3 12h4l3-8 4 16 3-8h4",
````

New file `frontend/src/pages/complaints/ComplaintComposer.tsx`:

````tsx
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { Button, Dialog, FormError, SelectField, TextArea } from "@/ui";
import { EvidenceUploader, blocking, readyIds, type Upload } from "../cases/EvidenceUploader";
import { MAX_TEXT } from "../cases/labels";
import type { Complaint } from "./queries";

type Kind = "response" | "internal_note" | "comment";

const KINDS = [
  { value: "internal_note", label: "Internal note" },
  { value: "response", label: "Response to the tenant" },
];

/** The managing side chooses "Response to the tenant" or "Internal note" (default); a response asks
 * to confirm first. The complainant adds to their complaint while it is open. */
export function ComplaintComposer({ complaint, onPosted }: { complaint: Complaint; onPosted: () => Promise<void> }) {
  const manage = complaint.can_manage;
  const [kind, setKind] = useState<Kind>(manage ? "internal_note" : "comment");
  const [body, setBody] = useState("");
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [missing, setMissing] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const post = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/complaints/{complaint_id}/updates", {
          params: { path: { complaint_id: complaint.id } },
          body: { kind, body, file_ids: readyIds(uploads) },
        }),
      ),
    onSuccess: async () => {
      setBody("");
      setUploads([]);
      setMissing(false);
      setConfirming(false);
      await onPosted();
    },
  });
  const errors = fieldErrors(post.error);
  return (
    <form
      noValidate
      className="space-y-3 rounded-card border border-line bg-white p-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (body.trim() === "") setMissing(true);
        else if (kind === "response") setConfirming(true);
        else post.mutate();
      }}
    >
      {manage && <SelectField label="Type" name="kind" value={kind} onChange={(v) => setKind(v as Kind)} options={KINDS} />}
      <TextArea
        label={manage ? (kind === "response" ? "Response to the tenant" : "Internal note") : "Add to your complaint"}
        name="body"
        value={body}
        onChange={setBody}
        maxLength={MAX_TEXT}
        rows={3}
        required
        error={missing ? "Enter some text" : errors.body}
      />
      <EvidenceUploader
        label="Attach photos or files"
        uploads={uploads}
        onChange={setUploads}
        presign={async (file) =>
          unwrap(
            await api.POST("/api/v1/complaints/{complaint_id}/files/presign", {
              params: { path: { complaint_id: complaint.id } },
              body: { filename: file.name, size_bytes: file.size },
            }),
          )
        }
      />
      {errors.file_ids && <p role="alert" className="text-sm text-red-700">{errors.file_ids}</p>}
      <FormError error={post.error && !errors.body && !errors.file_ids ? post.error : null} fallback="Could not post the update" />
      <Button type="submit" loading={post.isPending && !confirming} disabled={blocking(uploads)}>
        {manage ? (kind === "response" ? "Send response" : "Add note") : "Add to your complaint"}
      </Button>
      <Dialog
        open={confirming}
        title="Send this response?"
        onClose={() => setConfirming(false)}
        actions={
          <>
            <Button type="button" variant="secondary" onClick={() => setConfirming(false)}>
              Cancel
            </Button>
            <Button type="button" loading={post.isPending} onClick={() => post.mutate()}>
              Send response
            </Button>
          </>
        }
      >
        The tenant will see this response.
      </Dialog>
    </form>
  );
}
````

New file `frontend/src/pages/complaints/ComplaintDetail.tsx`:

````tsx
import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { useSelfManaged } from "@/auth/workspace";
import { formatDate } from "@/lib/format";
import { Button, Card, DateField, Dialog, FormError, KeyValue, LoadError, PageHeader, SelectField, Spinner, TextArea } from "@/ui";
import { ChoiceDialog } from "../cases/ChoiceDialog";
import { FileGallery } from "../cases/FileGallery";
import { MAX_TEXT, OUTCOMES, complaintCategories, complaintStatusLabel, options } from "../cases/labels";
import { TextDialog } from "../cases/TextDialog";
import { ComplaintComposer } from "./ComplaintComposer";
import { ComplaintBadges } from "./ComplaintsList";
import { ComplaintTimeline } from "./ComplaintTimeline";
import { complaintKey, isFull, type Complaint, type ComplaintSummary, type ComplaintUpdate, useRefreshComplaints } from "./queries";

type Edit = "handler" | "deadline" | "escalate" | "close" | null;

function SummaryCard({ c }: { c: ComplaintSummary }) {
  const categories = complaintCategories(useSelfManaged());
  return (
    <div className="space-y-4">
      <PageHeader title={`Complaint ${c.reference}`} subtitle={c.address} back="/complaints" />
      <Card>
        <KeyValue
          rows={[
            { label: "Reference", value: c.reference },
            { label: "Category", value: categories[c.category] ?? c.category },
            { label: "Status", value: complaintStatusLabel(c.status) },
            { label: "Received", value: formatDate(c.received_on) },
            { label: "Response due", value: c.response_due_on ? formatDate(c.response_due_on) : "No deadline set" },
            { label: "Overdue", value: c.overdue ? "Yes" : "No" },
            { label: "Outcome", value: c.outcome ? OUTCOMES[c.outcome] : "Not closed" },
            { label: "Closed", value: c.closed_at ? formatDate(c.closed_at) : "Not closed" },
          ]}
        />
        <p className="mt-3 text-sm text-body">Complaint details are kept confidential between the tenant and the agency.</p>
      </Card>
    </div>
  );
}

function CloseDialog({ complaint, onDone, onClose }: { complaint: Complaint; onDone: () => Promise<void>; onClose: () => void }) {
  const [outcome, setOutcome] = useState("");
  const [response, setResponse] = useState("");
  const [problems, setProblems] = useState<Record<string, string | undefined>>({});
  const close = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/complaints/{complaint_id}/close", {
          params: { path: { complaint_id: complaint.id } },
          body: { outcome, final_response: response, file_ids: [] },
        }),
      ),
    onSuccess: onDone,
  });
  const server = fieldErrors(close.error);
  return (
    <Dialog open title="Close complaint" onClose={onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const found = {
            outcome: outcome ? undefined : "Choose an outcome",
            final_response: response.trim() ? undefined : "Write the final response to the tenant",
          };
          setProblems(found);
          if (!found.outcome && !found.final_response) close.mutate();
        }}
      >
        <SelectField label="Outcome" name="outcome" value={outcome} onChange={setOutcome} options={[{ value: "", label: "Select an outcome" }, ...options(OUTCOMES)]} required error={problems.outcome ?? server.outcome} />
        <TextArea label="Final response to the tenant" name="final_response" value={response} onChange={setResponse} maxLength={MAX_TEXT} rows={4} required error={problems.final_response ?? server.final_response} />
        <FormError error={server.outcome || server.final_response ? null : close.error} fallback="Could not close the complaint" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={close.isPending}>
            Close complaint
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function DeadlineDialog({ complaint, saving, error, onSave, onClose }: { complaint: Complaint; saving: boolean; error: unknown; onSave: (v: string | null) => void; onClose: () => void }) {
  const [due, setDue] = useState(complaint.response_due_on ?? "");
  return (
    <Dialog open title="Change response deadline" onClose={onClose}>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          onSave(due || null);
        }}
      >
        <DateField label="Response due" name="response_due_on" value={due} onChange={setDue} min={complaint.received_on} hint="Leave empty for no deadline." error={fieldErrors(error).response_due_on} />
        <FormError error={fieldErrors(error).response_due_on ? null : error} fallback="Could not save the change" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={saving}>
            Save
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function ManageHeader({ c, onChanged }: { c: Complaint; onChanged: () => Promise<void> }) {
  const [editing, setEditing] = useState<Edit>(null);
  const handlers = useQuery({
    queryKey: ["handlers", "complaints"],
    enabled: editing === "handler",
    queryFn: async () => unwrap(await api.GET("/api/v1/handlers", { params: { query: { for: "complaints" } } })),
  });
  const done = async () => {
    setEditing(null);
    await onChanged();
  };
  const patch = useMutation({
    mutationFn: async (body: { handler_user_id?: string | null; response_due_on?: string | null }) =>
      unwrap(await api.PATCH("/api/v1/complaints/{complaint_id}", { params: { path: { complaint_id: c.id } }, body })),
    onSuccess: done,
  });
  const status = useMutation({
    mutationFn: async (body: { status: "acknowledged" | "under_investigation" | "escalated"; note?: string }) =>
      unwrap(await api.POST("/api/v1/complaints/{complaint_id}/status", { params: { path: { complaint_id: c.id } }, body: { status: body.status, note: body.note ?? "" } })),
    onSuccess: done,
  });
  const close = () => {
    setEditing(null);
    patch.reset();
    status.reset();
  };
  const open = c.status !== "closed";
  return (
    <>
      <dl className="mt-3 space-y-1 text-sm text-body">
        <div className="flex items-center gap-2">
          <dt className="sr-only">Response due</dt>
          <dd>{c.response_due_on ? `Response due ${formatDate(c.response_due_on)}` : "No deadline set"}</dd>
          {open && (
            <button type="button" className="min-h-11 text-sm font-semibold text-primary" aria-label="Change response deadline" onClick={() => setEditing("deadline")}>
              Change
            </button>
          )}
        </div>
        <div className="flex items-center gap-2">
          <dt className="sr-only">Handler</dt>
          <dd>{c.handler_name ? `Handler: ${c.handler_name}` : "Unassigned"}</dd>
          {open && (
            <button type="button" className="min-h-11 text-sm font-semibold text-primary" aria-label="Change handler" onClick={() => setEditing("handler")}>
              Change
            </button>
          )}
        </div>
      </dl>
      {open && (
        <div className="mt-3 flex flex-wrap gap-2">
          {c.status === "submitted" && (
            <Button variant="secondary" loading={status.isPending && status.variables?.status === "acknowledged"} onClick={() => status.mutate({ status: "acknowledged" })}>
              Acknowledge
            </Button>
          )}
          {(c.status === "submitted" || c.status === "acknowledged") && (
            <Button variant="secondary" loading={status.isPending && status.variables?.status === "under_investigation"} onClick={() => status.mutate({ status: "under_investigation" })}>
              Start investigation
            </Button>
          )}
          {c.status !== "escalated" && (
            <Button variant="secondary" onClick={() => setEditing("escalate")}>
              Escalate
            </Button>
          )}
          <Button onClick={() => setEditing("close")}>Close complaint</Button>
        </div>
      )}
      {editing !== "escalate" && status.error ? <FormError error={status.error} fallback="Could not change the status" /> : null}
      {editing === "handler" &&
        (handlers.isPending ? (
          <Spinner />
        ) : (
          <ChoiceDialog
            title="Change handler"
            label="Handler"
            initial={c.handler_user_id ?? ""}
            options={[{ value: "", label: "Unassigned" }, ...(handlers.data ?? []).map((h) => ({ value: h.user_id, label: h.name }))]}
            saving={patch.isPending}
            error={patch.error ?? handlers.error}
            onSave={(v) => patch.mutate({ handler_user_id: v || null })}
            onClose={close}
          />
        ))}
      {editing === "deadline" && <DeadlineDialog complaint={c} saving={patch.isPending} error={patch.error} onSave={(v) => patch.mutate({ response_due_on: v })} onClose={close} />}
      {editing === "escalate" && (
        <TextDialog
          title="Escalate complaint"
          label="Why is this being escalated?"
          submitLabel="Escalate"
          field="note"
          saving={status.isPending}
          error={status.error}
          onSave={(note) => status.mutate({ status: "escalated", note })}
          onClose={close}
        />
      )}
      {editing === "close" && <CloseDialog complaint={c} onDone={done} onClose={close} />}
    </>
  );
}

function FinalResponse({ updates }: { updates: ComplaintUpdate[] }) {
  const closing = [...updates].reverse().find((u) => u.kind === "closed");
  if (!closing) return null;
  return (
    <section aria-label="Outcome" className="rounded-card border border-primary/30 bg-primary-soft p-4">
      <h2 className="text-base font-semibold text-navy">{`Outcome: ${OUTCOMES[closing.outcome ?? ""] ?? closing.outcome}`}</h2>
      {!closing.blanked && <p className="mt-1 whitespace-pre-wrap break-words text-sm text-navy">{closing.body}</p>}
    </section>
  );
}

function FullView({ c }: { c: Complaint }) {
  const selfManaged = useSelfManaged();
  const categories = complaintCategories(selfManaged);
  const refresh = useRefreshComplaints();
  const updates = useInfiniteQuery({
    queryKey: [...complaintKey(c.id), "updates"],
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET("/api/v1/complaints/{complaint_id}/updates", {
          params: { path: { complaint_id: c.id }, query: { cursor: pageParam ?? undefined, limit: 50 } },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? null,
  });
  const items = (updates.data?.pages ?? []).flatMap((p) => p.items);
  const after = () => refresh(c.id);
  const complainantView = !c.can_manage;
  return (
    <div className="space-y-4">
      <PageHeader title={`${c.reference} · ${c.title}`} back="/complaints" />
      {complainantView && c.status === "closed" && <FinalResponse updates={items} />}
      <Card>
        <ComplaintBadges status={c.status} overdue={c.overdue} />
        <dl className="mt-3 space-y-1 text-sm text-body">
          <div>
            <dt className="sr-only">Category</dt>
            <dd>{categories[c.category] ?? c.category}</dd>
          </div>
          <div>
            <dt className="sr-only">Address</dt>
            <dd className="font-semibold text-navy">{c.address}</dd>
          </div>
          {c.can_manage && (
            <div>
              <dt className="sr-only">Complainant</dt>
              <dd>{`Complainant: ${c.complainant.name}`}</dd>
            </div>
          )}
          <div>
            <dt className="sr-only">Received</dt>
            <dd>{`Received ${formatDate(c.received_on)}`}</dd>
          </div>
          {complainantView && (
            <div>
              <dt className="sr-only">Handled by</dt>
              <dd>{selfManaged ? "Being handled by the owner" : "Being handled by your agent"}</dd>
            </div>
          )}
          {complainantView && c.response_due_on && (
            <div>
              <dt className="sr-only">Response due</dt>
              <dd>{`Response due ${formatDate(c.response_due_on)}`}</dd>
            </div>
          )}
        </dl>
        {c.can_manage && <ManageHeader c={c} onChanged={after} />}
      </Card>
      <Card title="Complaint">
        <p className="whitespace-pre-wrap break-words text-sm text-navy">{c.description}</p>
        <div className="mt-3">
          <FileGallery files={c.files} label="Complaint files" />
        </div>
      </Card>
      {updates.isPending ? (
        <Spinner />
      ) : updates.error ? (
        <LoadError error={updates.error} thing="timeline" onRetry={() => void updates.refetch()} />
      ) : (
        <ComplaintTimeline updates={items} />
      )}
      {updates.hasNextPage && (
        <Button variant="secondary" className="w-full" loading={updates.isFetchingNextPage} onClick={() => void updates.fetchNextPage()}>
          Load more
        </Button>
      )}
      {c.status !== "closed" && (c.can_manage || c.can_comment) && <ComplaintComposer complaint={c} onPosted={after} />}
    </div>
  );
}

/** One complaint (spec 8a, section 11), by audience: the managing side, the complainant, or a landlord
 * who sees a summary only. */
export function ComplaintDetail() {
  const { complaintId = "" } = useParams();
  const complaint = useQuery({
    queryKey: complaintKey(complaintId),
    queryFn: async () => unwrap(await api.GET("/api/v1/complaints/{complaint_id}", { params: { path: { complaint_id: complaintId } } })),
  });
  if (complaint.isPending) return <Spinner />;
  if (complaint.error) return <LoadError error={complaint.error} thing="complaint" onRetry={() => void complaint.refetch()} />;
  const c = complaint.data;
  return isFull(c) ? <FullView c={c} /> : <SummaryCard c={c} />;
}
````

New file `frontend/src/pages/complaints/ComplaintNew.tsx`:

````tsx
import { useMutation, useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { Button, Card, DateField, EmptyState, FormError, PageHeader, SelectField, Spinner, TextArea, TextField, useFocusFirstError } from "@/ui";
import { Forbidden } from "../Forbidden";
import { EvidenceUploader, blocking, readyIds, type Upload } from "../cases/EvidenceUploader";
import { MAX_TEXT, MAX_TITLE, complaintCategories, options, textProblem } from "../cases/labels";
import { type Complaint, useRefreshComplaints } from "./queries";

/** Make a complaint (tenants) or record one received another way (managing side), spec 8a, section 11. */
export function ComplaintNew() {
  const { can } = useAuth();
  if (!can("complaints.raise") && !can("complaints.manage")) return <Forbidden />;
  return <ComplaintNewBody manage={can("complaints.manage")} />;
}

function useActiveTenancies() {
  return useQuery({
    queryKey: ["tenancies", { status: "active", complaints: true }],
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/tenancies", { params: { query: { status: "active", limit: 100 } } }));
      return [...page.items].sort((a, b) => a.start_date.localeCompare(b.start_date));
    },
  });
}

function useTenants(tenancyId: string, enabled: boolean) {
  return useQuery({
    queryKey: ["tenancy", tenancyId, "tenants"],
    enabled: enabled && tenancyId !== "",
    queryFn: async () => {
      const t = unwrap(await api.GET("/api/v1/tenancies/{tenancy_id}", { params: { path: { tenancy_id: tenancyId } } }));
      return t.tenants.flatMap((p) => (p.user_id && !p.pending_invite ? [{ value: p.user_id, label: p.full_name }] : []));
    },
  });
}

function ComplaintNewBody({ manage }: { manage: boolean }) {
  const selfManaged = useSelfManaged();
  const categories = complaintCategories(selfManaged);
  const navigate = useNavigate();
  const refresh = useRefreshComplaints();
  const [params] = useSearchParams();
  const [tenancyId, setTenancyId] = useState(params.get("tenancy") ?? "");
  const [complainant, setComplainant] = useState("");
  const [receivedOn, setReceivedOn] = useState("");
  const [category, setCategory] = useState("");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [problems, setProblems] = useState<Record<string, string | undefined>>({});
  const [attempt, setAttempt] = useState(0);
  const [created, setCreated] = useState<Complaint | null>(null);
  const form = useRef<HTMLFormElement>(null);
  useFocusFirstError(form, attempt);
  const tenancies = useActiveTenancies();
  const chosen = tenancyId || (manage ? "" : tenancies.data?.[0]?.id ?? "");
  const tenants = useTenants(chosen, manage);

  const submit = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/complaints", {
          body: {
            tenancy_id: chosen,
            category,
            title,
            description,
            file_ids: readyIds(uploads),
            ...(manage ? { complainant_user_id: complainant || null, received_on: receivedOn || null } : {}),
          },
        }),
      ),
    onSuccess: async (complaint) => {
      await refresh();
      if (manage) navigate(`/complaints/${complaint.id}`);
      else setCreated(complaint);
    },
    onError: () => setAttempt((n) => n + 1),
  });

  if (created) {
    return (
      <div className="space-y-4">
        <PageHeader title={`Complaint ${created.reference} received`} />
        <Card>
          <p className="text-sm text-body">You will see updates here.</p>
          <Link to={`/complaints/${created.id}`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
            View complaint
          </Link>
        </Card>
      </div>
    );
  }
  if (tenancies.isPending) return <Spinner />;
  if (!manage && (tenancies.data ?? []).length === 0) {
    return (
      <div className="space-y-4">
        <PageHeader title="Make a complaint" back="/complaints" />
        <EmptyState title="You don't have an active tenancy" text="You can make a complaint while your tenancy is active." />
      </div>
    );
  }
  const server = fieldErrors(submit.error);
  const errors = { ...server, ...Object.fromEntries(Object.entries(problems).filter(([, v]) => v)) } as Record<string, string | undefined>;
  const check = () => {
    const found = {
      tenancy_id: chosen ? undefined : "Choose a tenancy",
      complainant_user_id: manage && !complainant ? "Choose a tenant of this tenancy" : undefined,
      category: category ? undefined : "Choose a category",
      title: textProblem(title, MAX_TITLE, "Enter a short summary of up to 120 characters"),
      description: textProblem(description, MAX_TEXT, "Describe the problem in up to 5,000 characters"),
    };
    setProblems(found);
    return Object.values(found).every((v) => !v);
  };
  const tenancyOptions = (tenancies.data ?? []).map((t) => ({ value: t.id, label: t.property_address }));
  return (
    <div className="space-y-4">
      <PageHeader title="Make a complaint" back="/complaints" />
      <p className="text-sm text-body">
        Use this form for a formal complaint about how your tenancy is managed. To report something that needs repairing,{" "}
        <Link to="/issues/new" className="font-semibold text-primary">report an issue</Link> instead.
      </p>
      <form
        ref={form}
        noValidate
        className="space-y-4 rounded-card border border-line bg-white p-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (check()) submit.mutate();
          else setAttempt((n) => n + 1);
        }}
      >
        {(manage || tenancyOptions.length > 1) && (
          <SelectField
            label="Tenancy"
            name="tenancy_id"
            value={chosen}
            onChange={(v) => {
              setTenancyId(v);
              setComplainant("");
            }}
            options={manage ? [{ value: "", label: "Select a tenancy" }, ...tenancyOptions] : tenancyOptions}
            error={errors.tenancy_id}
            required
          />
        )}
        {!manage && tenancyOptions.length === 1 && errors.tenancy_id && <p role="alert" className="text-sm text-red-700">{errors.tenancy_id}</p>}
        {manage && (
          <>
            <SelectField
              label="Tenant"
              name="complainant_user_id"
              value={complainant}
              onChange={setComplainant}
              options={[{ value: "", label: "Select a tenant" }, ...(tenants.data ?? [])]}
              error={errors.complainant_user_id}
              required
            />
            <DateField label="Date received" name="received_on" value={receivedOn} onChange={setReceivedOn} hint="Leave empty for today." error={errors.received_on} />
          </>
        )}
        <SelectField
          label="Category"
          name="category"
          value={category}
          onChange={setCategory}
          options={[{ value: "", label: "Select a category" }, ...options(categories)]}
          error={errors.category}
          required
        />
        <TextField label="Short summary" name="title" value={title} onChange={setTitle} maxLength={MAX_TITLE} error={errors.title} required />
        <TextArea label="Your complaint" name="description" value={description} onChange={setDescription} maxLength={MAX_TEXT} rows={6} error={errors.description} required />
        <div>
          <p className="text-sm font-semibold text-navy">Supporting files</p>
          <EvidenceUploader
            label="Add supporting files"
            uploads={uploads}
            onChange={setUploads}
            disabled={!chosen}
            presign={async (file) =>
              unwrap(await api.POST("/api/v1/complaints/files/presign", { body: { tenancy_id: chosen, filename: file.name, size_bytes: file.size } }))
            }
          />
          {errors.file_ids && <p role="alert" className="text-sm text-red-700">{errors.file_ids}</p>}
        </div>
        <FormError error={submit.error} fallback="Could not submit the complaint" />
        <Button type="submit" loading={submit.isPending} disabled={blocking(uploads)}>
          Submit complaint
        </Button>
      </form>
    </div>
  );
}
````

New file `frontend/src/pages/complaints/ComplaintTimeline.tsx`:

````tsx
import { formatDate, formatDateTime } from "@/lib/format";
import { FileGallery } from "../cases/FileGallery";
import { OUTCOMES, complaintStatusLabel } from "../cases/labels";
import type { ComplaintUpdate } from "./queries";

export function complaintHeadline(u: ComplaintUpdate): string {
  const who = u.author.is_me ? "You" : u.author.name;
  switch (u.kind) {
    case "submitted":
      return `${who} made this complaint`;
    case "response":
      return `${who} responded`;
    case "internal_note":
      return `${who} added an internal note`;
    case "status_change":
      return `${who} changed the status to ${complaintStatusLabel(u.to_status ?? "")}`;
    case "handler_change":
      return u.handler_name ? `${who} assigned this to ${u.handler_name}` : `${who} removed the handler`;
    case "deadline_change":
      return u.response_due_on ? `${who} set the response deadline to ${formatDate(u.response_due_on)}` : `${who} removed the response deadline`;
    case "closed":
      return `${who} closed this complaint: ${OUTCOMES[u.outcome ?? ""] ?? u.outcome}`;
    default:
      return who;
  }
}

/** Oldest to newest; internal entries on a tinted background, labelled for the managing side. */
export function ComplaintTimeline({ updates }: { updates: ComplaintUpdate[] }) {
  return (
    <ol aria-label="Timeline" className="space-y-3">
      {updates.map((u) => {
        const internal = u.visibility === "internal";
        return (
          <li key={u.id} aria-label={complaintHeadline(u)} className={`space-y-2 rounded-card border p-3 ${internal ? "border-amber-200 bg-amber-50" : "border-line bg-white"}`}>
            {internal && <p className="text-xs font-semibold text-warning">Internal note: not visible to the tenant</p>}
            <p className="text-xs text-body">
              <span className="font-semibold text-navy">{complaintHeadline(u)}</span> · {u.author.role_label} · {formatDateTime(u.created_at)}
            </p>
            {u.blanked ? (
              <p className="text-sm italic text-body">This update was removed under the retention policy.</p>
            ) : (
              u.body && <p className="whitespace-pre-wrap break-words text-sm text-navy">{u.body}</p>
            )}
            <FileGallery files={u.files} label="Update files" />
          </li>
        );
      })}
    </ol>
  );
}
````

New file `frontend/src/pages/complaints/ComplaintsList.tsx`:

````tsx
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Badge, Button, Card, CheckboxField, EmptyState, LinkRow, PageHeader, SelectField, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { COMPLAINT_STATUSES, complaintCategories, options } from "../cases/labels";
import { COMPLAINTS_KEY, type ComplaintItem } from "./queries";

const LINK = "inline-flex h-11 w-full items-center justify-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark md:w-auto";

export function ComplaintStatusBadge({ status }: { status: string }) {
  const [text, tone] = COMPLAINT_STATUSES[status] ?? [status, "gray"];
  return <Badge tone={tone}>{text}</Badge>;
}

export function ComplaintBadges({ status, overdue }: { status: string; overdue: boolean }) {
  return (
    <span className="flex flex-wrap gap-1">
      <ComplaintStatusBadge status={status} />
      {overdue && <Badge tone="red">Overdue</Badge>}
    </span>
  );
}

export function ComplaintRow({ complaint, categories }: { complaint: ComplaintItem; categories: Record<string, string> }) {
  const lines = [complaint.address, `${categories[complaint.category] ?? complaint.category} · Received ${formatDate(complaint.received_on)}`];
  return (
    <LinkRow
      to={`/complaints/${complaint.id}`}
      icon="flag"
      title={complaint.title ? `${complaint.reference} · ${complaint.title}` : complaint.reference}
      lines={lines}
      badge={<ComplaintBadges status={complaint.status} overdue={complaint.overdue} />}
    />
  );
}

/** Complaints the person can see (spec 8a, section 11): tenants their own, the managing side all
 * with filters, landlords summaries of complaints about their properties. */
export function ComplaintsList() {
  const { can } = useAuth();
  if (!can("complaints.view")) return <Forbidden />;
  return <ComplaintsListBody />;
}

function ComplaintsListBody() {
  const { can } = useAuth();
  const selfManaged = useSelfManaged();
  const categories = complaintCategories(selfManaged);
  const [params, setParams] = useSearchParams();
  const managing = can("complaints.manage");
  const tenant = can("complaints.raise");
  const status = params.get("status") ?? "";
  const category = params.get("category") ?? "";
  const property = params.get("property") ?? "";
  const overdue = params.get("overdue") === "true";
  const mine = params.get("handler") === "me";
  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };
  const properties = useQuery({
    queryKey: ["properties", "complaint-filter"],
    enabled: managing,
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/properties", { params: { query: { limit: 100 } } }));
      return page.items.map((p) => ({ value: p.id, label: `${p.address_line1}, ${p.town} ${p.postcode}` }));
    },
  });
  const filters = { status, category, property, overdue, mine };
  const list = useCursorList<ComplaintItem>([...COMPLAINTS_KEY, filters], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/complaints", {
        params: {
          query: {
            status: (status || undefined) as ComplaintItem["status"] | undefined,
            category: (category || undefined) as ComplaintItem["category"] | undefined,
            property_id: property || undefined,
            overdue: overdue || undefined,
            handler: mine ? "me" : undefined,
            cursor: cursor ?? undefined,
            limit: 25,
          },
        },
      }),
    ),
  );
  const action = tenant ? (
    <Link to="/complaints/new" className={LINK}>Make a complaint</Link>
  ) : managing ? (
    <Link to="/complaints/new" className={LINK}>Record a complaint</Link>
  ) : null;
  return (
    <div className="space-y-4">
      <PageHeader title="Complaints" actions={action} />
      {managing && (
        <Card>
          <div className="grid gap-3 md:grid-cols-3">
            <SelectField label="Status" name="status" value={status} onChange={(v) => set("status", v)} options={[{ value: "", label: "Any status" }, ...options(Object.fromEntries(Object.entries(COMPLAINT_STATUSES).map(([k, [t]]) => [k, t])))]} />
            <SelectField label="Category" name="category" value={category} onChange={(v) => set("category", v)} options={[{ value: "", label: "Any category" }, ...options(categories)]} />
            <SelectField label="Property" name="property" value={property} onChange={(v) => set("property", v)} options={[{ value: "", label: "All properties" }, ...(properties.data ?? [])]} />
          </div>
          <div className="mt-2 flex flex-wrap gap-x-6">
            <CheckboxField label="Overdue only" name="overdue" checked={overdue} onChange={(v) => set("overdue", v ? "true" : "")} />
            <CheckboxField label="Assigned to me" name="mine" checked={mine} onChange={(v) => set("handler", v ? "me" : "")} />
          </div>
        </Card>
      )}
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <EmptyState title="Couldn't load complaints" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState title="No complaints" text="Formal complaints about how a tenancy is managed appear here." />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((c) => (
              <li key={c.id}>
                <ComplaintRow complaint={c} categories={categories} />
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
````

New file `frontend/src/pages/complaints/queries.ts`:

````ts
import { useQueryClient } from "@tanstack/react-query";
import type { components } from "@/api/schema";
import { SUMMARY_KEY } from "@/pages/notifications/queries";

export type ComplaintItem = components["schemas"]["ComplaintListItem"];
export type Complaint = components["schemas"]["ComplaintOut"];
export type ComplaintSummary = components["schemas"]["ComplaintSummaryOut"];
export type ComplaintUpdate = components["schemas"]["ComplaintUpdateOut"];

export const COMPLAINTS_KEY = ["complaints"] as const;

export function complaintKey(id: string) {
  return ["complaint", id] as const;
}

/** The full shape carries a description; the landlord's summary does not. */
export function isFull(c: Complaint | ComplaintSummary): c is Complaint {
  return "description" in c;
}

export function useRefreshComplaints() {
  const queryClient = useQueryClient();
  return async (id?: string) => {
    await queryClient.invalidateQueries({ queryKey: COMPLAINTS_KEY });
    await queryClient.invalidateQueries({ queryKey: SUMMARY_KEY });
    if (id) await queryClient.invalidateQueries({ queryKey: complaintKey(id) });
  };
}
````

Diff for `frontend/src/routes.tsx`:

````diff
diff --git a/frontend/src/routes.tsx b/frontend/src/routes.tsx
index 3cf139a..7f7e3f4 100644
--- a/frontend/src/routes.tsx
+++ b/frontend/src/routes.tsx
@@ -12,6 +12,9 @@ import { Home } from "@/pages/Home";
 import { IssueDetail } from "@/pages/issues/IssueDetail";
 import { IssueNew } from "@/pages/issues/IssueNew";
 import { IssuesList } from "@/pages/issues/IssuesList";
+import { ComplaintDetail } from "@/pages/complaints/ComplaintDetail";
+import { ComplaintNew } from "@/pages/complaints/ComplaintNew";
+import { ComplaintsList } from "@/pages/complaints/ComplaintsList";
 import { ConversationPage } from "@/pages/messages/ConversationPage";
 import { MessagesList } from "@/pages/messages/MessagesList";
 import { MyApplications } from "@/pages/MyApplications";
@@ -110,6 +113,9 @@ function MainRoutes() {
         <Route path="/issues" element={<IssuesList />} />
         <Route path="/issues/new" element={<IssueNew />} />
         <Route path="/issues/:issueId" element={<IssueDetail />} />
+        <Route path="/complaints" element={<ComplaintsList />} />
+        <Route path="/complaints/new" element={<ComplaintNew />} />
+        <Route path="/complaints/:complaintId" element={<ComplaintDetail />} />
         <Route path="/team" element={<Team />} />
         <Route path="/properties" element={<PropertiesList />} />
         <Route path="/properties/new" element={<PropertyNew />} />
````

- [ ] **Step 4: Run the tests and the gate**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npm run lint && npm run typecheck && npm test
```

Expected: clean lint and type-check; every frontend test passes.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/layout/Icon.tsx frontend/src/pages/complaints/ComplaintComposer.tsx frontend/src/pages/complaints/ComplaintDetail.tsx frontend/src/pages/complaints/ComplaintNew.tsx frontend/src/pages/complaints/ComplaintTimeline.tsx frontend/src/pages/complaints/ComplaintsList.tsx frontend/src/pages/complaints/complaints.test.tsx frontend/src/pages/complaints/queries.ts frontend/src/routes.tsx frontend/src/test/fixtures.ts
git commit -m "feat(frontend): complaints list, form and detail for the managing side, the complainant and landlords" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task F-4: Home and record cards, navigation and the /support redirect, notification switches, the open complaint blocker

Home gains "Open issues" (by status and priority, "Unassigned: n" for the managing side) and "Open complaints" (open, overdue, and escalated for the managing side) for the managing side and landlords, and "Your issues" with "Report an issue" plus "Your complaints" (only when there are any) for tenants. Tenancy and property pages gain an "Issues" card (open first; "Record an issue" for the managing side) and My tenancy one with "Report an issue". Navigation follows spec 11: agency "Issues" and "Complaints", landlord and owner "Issues" and "Complaints", tenant "Issues" and "Complaints" in place of "Support" (mobile tab too), and `/support` redirects to `/issues`. The profile gains the email switches "Issues" and "Complaints", the notification type labels cover the ten new types, and the person page explains the `open_complaint` blocker. Default MSW handlers answer the new list and summary requests; three navigation tests change with the menus.

**Files:**

- Modify: `frontend/src/layout/layout.test.tsx`
- Modify: `frontend/src/layout/nav.ts`
- Modify: `frontend/src/pages/Home.tsx`
- Create: `frontend/src/pages/cases/HomeCards.tsx`
- Create: `frontend/src/pages/cases/cases-cards.test.tsx`
- Modify: `frontend/src/pages/complaints/complaints.test.tsx`
- Create: `frontend/src/pages/issues/IssuesCard.tsx`
- Modify: `frontend/src/pages/notifications/labels.ts`
- Modify: `frontend/src/pages/owner.test.tsx`
- Modify: `frontend/src/pages/people/PersonPage.tsx`
- Modify: `frontend/src/pages/properties/PropertyDetail.tsx`
- Modify: `frontend/src/pages/properties/landlord-own.test.tsx`
- Modify: `frontend/src/pages/tenancies/MyTenancy.tsx`
- Modify: `frontend/src/pages/tenancies/TenancyDetail.tsx`
- Modify: `frontend/src/routes.tsx`
- Modify: `frontend/src/test/handlers.ts`

**Interfaces:**

- `src/pages/cases/HomeCards.tsx`: `OpenIssuesCard`, `OpenComplaintsCard`, `YourIssuesCard`, `YourComplaintsCard`.
- `src/pages/issues/IssuesCard.tsx`: `IssuesCard({ scope, action, showPriority })` with `scope` `{ tenancyId }` or `{ propertyId }`.
- `src/pages/notifications/labels.ts`: `CATEGORIES` gains `issues` and `complaints`; `typeLabel` knows the ten types.

- [ ] **Step 1: Write the tests**

Diff for `frontend/src/layout/layout.test.tsx`:

````diff
diff --git a/frontend/src/layout/layout.test.tsx b/frontend/src/layout/layout.test.tsx
index 714da56..537e109 100644
--- a/frontend/src/layout/layout.test.tsx
+++ b/frontend/src/layout/layout.test.tsx
@@ -14,7 +14,7 @@ test("agency admin sees the full agency sidebar including Team", async () => {
   signIn("agency_admin");
   renderWithProviders(<AppRoutes />, { route: "/home" });
   const main = await screen.findByRole("navigation", { name: "Main" });
-  for (const label of ["Dashboard", "Properties", "Agreements", "Applications", "Issues and complaints", "Team", "Profile"]) {
+  for (const label of ["Dashboard", "Properties", "Agreements", "Applications", "Issues", "Complaints", "Team", "Profile"]) {
     expect(within(main).getByRole("link", { name: label })).toBeInTheDocument();
   }
   const tabs = screen.getByRole("navigation", { name: "Tabs" });
@@ -28,7 +28,16 @@ test("tenant navigation has tenancy items and no Team", async () => {
   expect(within(main).getByRole("link", { name: "My tenancy" })).toBeInTheDocument();
   expect(within(main).queryByRole("link", { name: "Team" })).toBeNull();
   const tabs = screen.getByRole("navigation", { name: "Tabs" });
-  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Home", "My Tenancy", "Payments", "Support", "Profile"]);
+  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Home", "My Tenancy", "Payments", "Issues", "Profile"]);
+  expect(within(main).getByRole("link", { name: "Issues" })).toHaveAttribute("href", "/issues");
+  expect(within(main).getByRole("link", { name: "Complaints" })).toHaveAttribute("href", "/complaints");
+  expect(within(main).queryByRole("link", { name: "Support" })).toBeNull();
+});
+
+test("the old support address opens Issues", async () => {
+  signIn("tenant");
+  renderWithProviders(<AppRoutes />, { route: "/support" });
+  expect(await screen.findByRole("heading", { name: "Issues" })).toBeInTheDocument();
 });
 
 test("unbuilt sections show Coming soon", async () => {
````

New file `frontend/src/pages/cases/cases-cards.test.tsx`:

````tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import {
  TENANCY_LIST,
  complaintItemFixture,
  issueItemFixture,
  meFixture,
  personFixture,
  propertyFixture,
  tenancyFixture,
  type Role,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

const SUMMARY = { open_by_status: { submitted: 2, in_progress: 1 }, open_by_priority: { normal: 2, urgent: 1 }, unassigned: 2 };

test("the managing side's home shows open issue and complaint counts", async () => {
  signIn("agency_staff");
  server.use(
    http.get("*/api/v1/issues/summary", () => HttpResponse.json(SUMMARY)),
    http.get("*/api/v1/complaints/summary", () => HttpResponse.json({ open: 3, overdue: 1, escalated: 1 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const issues = await screen.findByRole("region", { name: "Open issues" });
  expect(await within(issues).findByText("Submitted: 2")).toBeInTheDocument();
  expect(within(issues).getByText("In progress: 1")).toBeInTheDocument();
  expect(within(issues).getByText("Urgent: 1")).toBeInTheDocument();
  expect(within(issues).getByText("Unassigned: 2")).toBeInTheDocument();
  expect(within(issues).getByRole("link", { name: "View issues" })).toHaveAttribute("href", "/issues");
  const complaints = screen.getByRole("region", { name: "Open complaints" });
  expect(await within(complaints).findByText("Open: 3")).toBeInTheDocument();
  expect(within(complaints).getByText("Overdue: 1")).toBeInTheDocument();
  expect(within(complaints).getByText("Escalated: 1")).toBeInTheDocument();
});

test("a landlord's home shows counts without unassigned or escalated", async () => {
  signIn("landlord");
  server.use(
    http.get("*/api/v1/issues/summary", () => HttpResponse.json({ ...SUMMARY, unassigned: null })),
    http.get("*/api/v1/complaints/summary", () => HttpResponse.json({ open: 1, overdue: 0, escalated: 0 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const issues = await screen.findByRole("region", { name: "Open issues" });
  expect(await within(issues).findByText("Submitted: 2")).toBeInTheDocument();
  expect(within(issues).queryByText(/Unassigned/)).toBeNull();
  const complaints = screen.getByRole("region", { name: "Open complaints" });
  expect(await within(complaints).findByText("Open: 1")).toBeInTheDocument();
  expect(within(complaints).queryByText(/Escalated/)).toBeNull();
});

test("a tenant's home shows their issues and, when they have any, their complaints", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/issues", () => HttpResponse.json({ items: [issueItemFixture({ status: "under_review" })], next_cursor: null })),
    http.get("*/api/v1/complaints", () => HttpResponse.json({ items: [complaintItemFixture()], next_cursor: null })),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const issues = await screen.findByRole("region", { name: "Your issues" });
  const row = await within(issues).findByRole("link", { name: /ISS-00001/ });
  expect(within(row).getByText("Under review")).toBeInTheDocument();
  expect(within(row).queryByText(/priority/)).toBeNull();
  expect(within(issues).getByRole("link", { name: "Report an issue" })).toHaveAttribute("href", "/issues/new");
  const complaints = await screen.findByRole("region", { name: "Your complaints" });
  expect(within(complaints).getByRole("link", { name: /CMP-00001/ })).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Open issues" })).toBeNull();
});

test("a tenant without complaints sees no complaints card", async () => {
  signIn("tenant");
  renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByText("You have no open issues.")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Your complaints" })).toBeNull();
});

test("the tenancy page lists its issues with a record link", async () => {
  signIn("agency_staff");
  const asked: string[] = [];
  server.use(
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ status: "active" }))),
    http.get("*/api/v1/issues", ({ request }) => {
      asked.push(new URL(request.url).searchParams.get("tenancy_id") ?? "");
      return HttpResponse.json({ items: [issueItemFixture()], next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const card = await screen.findByRole("region", { name: "Issues" });
  expect(await within(card).findByRole("link", { name: /ISS-00001/ })).toHaveAttribute("href", "/issues/i-leak");
  expect(within(card).getByRole("link", { name: "Record an issue" })).toHaveAttribute("href", expect.stringContaining("tenancy=t-riverside"));
  expect(asked).toContain("t-riverside");
});

test("the property page shows open issues before resolved ones", async () => {
  signIn("landlord");
  server.use(
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture({ can_manage: false }))),
    http.get("*/api/v1/issues", () =>
      HttpResponse.json({
        items: [issueItemFixture({ id: "i-old", reference: "ISS-00002", status: "resolved" }), issueItemFixture({ status: "in_progress" })],
        next_cursor: null,
      }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const card = await screen.findByRole("region", { name: "Issues" });
  await within(card).findByRole("link", { name: /ISS-00002/ });
  expect(within(card).getAllByRole("link", { name: /ISS-/ }).map((a) => a.getAttribute("href"))).toEqual(["/issues/i-leak", "/issues/i-old"]);
  expect(within(card).queryByRole("link", { name: "Record an issue" })).toBeNull();
});

test("My tenancy shows the tenancy's issues and a report link", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ status: "active" }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  const card = await screen.findByRole("region", { name: "Issues" });
  expect(within(card).getByRole("link", { name: "Report an issue" })).toHaveAttribute("href", "/issues/new?tenancy=t-riverside");
});

test("the profile has email switches for issues and complaints", async () => {
  signIn("tenant");
  const saved: unknown[] = [];
  server.use(
    http.put("*/api/v1/me/notification-preferences", async ({ request }) => {
      saved.push(await request.json());
      return HttpResponse.json({ categories: [{ category: "issues", email_enabled: false }] });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const issues = await screen.findByRole("checkbox", { name: "Email me about issues" });
  expect(screen.getByRole("checkbox", { name: "Email me about complaints" })).toBeChecked();
  await userEvent.click(issues);
  await vi.waitFor(() => expect(saved).toEqual([{ categories: [{ category: "issues", email_enabled: false }] }]));
});

test("an open complaint is explained as an erasure blocker", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))),
    http.get("*/api/v1/people/u-amelia", () => HttpResponse.json(personFixture({ can_erase: false, erase_blockers: ["open_complaint"] }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
  const section = await screen.findByRole("region", { name: "Personal data" });
  expect(within(section).getByText("They have an open complaint. Close it first.")).toBeInTheDocument();
});
````

Diff for `frontend/src/pages/complaints/complaints.test.tsx`:

````diff
diff --git a/frontend/src/pages/complaints/complaints.test.tsx b/frontend/src/pages/complaints/complaints.test.tsx
index ca9fb30..ce31088 100644
--- a/frontend/src/pages/complaints/complaints.test.tsx
+++ b/frontend/src/pages/complaints/complaints.test.tsx
@@ -59,7 +59,7 @@ test("landlords see summaries without the summary text and no filters", async ()
   expect(await screen.findByRole("link", { name: /^CMP-00001/ })).toBeInTheDocument();
   expect(screen.queryByText(/Unexpected admin fee/)).toBeNull();
   expect(screen.queryByLabelText("Status")).toBeNull();
-  expect(screen.queryByRole("link", { name: /complaint/i })).toBeNull();
+  expect(screen.queryByRole("link", { name: /a complaint$/ })).toBeNull();
 });
 
 test("a tenant makes a complaint and sees the confirmation", async () => {
````

Diff for `frontend/src/pages/owner.test.tsx`:

````diff
diff --git a/frontend/src/pages/owner.test.tsx b/frontend/src/pages/owner.test.tsx
index 30cfd2d..b1762a2 100644
--- a/frontend/src/pages/owner.test.tsx
+++ b/frontend/src/pages/owner.test.tsx
@@ -33,7 +33,7 @@ test("owners get their own navigation, without Team", async () => {
   expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
   const main = screen.getByRole("navigation", { name: "Main" });
   expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual([
-    "Dashboard", "Properties", "Listings", "Applications", "Viewings", "Tenancies", "Agreements", "Messages", "People", "Profile",
+    "Dashboard", "Properties", "Listings", "Applications", "Viewings", "Tenancies", "Agreements", "Issues", "Complaints", "Messages", "People", "Profile",
   ]);
   const tabs = screen.getByRole("navigation", { name: "Tabs" });
   expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Home", "Properties", "Applications", "Tenancies", "Profile"]);
````

Diff for `frontend/src/pages/properties/landlord-own.test.tsx`:

````diff
diff --git a/frontend/src/pages/properties/landlord-own.test.tsx b/frontend/src/pages/properties/landlord-own.test.tsx
index c0281a5..e2232f8 100644
--- a/frontend/src/pages/properties/landlord-own.test.tsx
+++ b/frontend/src/pages/properties/landlord-own.test.tsx
@@ -30,7 +30,7 @@ test("the landlord sidebar has Listings after My properties", async () => {
   renderWithProviders(<AppRoutes />, { route: "/home" });
   const main = await screen.findByRole("navigation", { name: "Main" });
   expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual([
-    "Dashboard", "My properties", "Listings", "Agreements", "Finance", "Inspections", "Issues", "Messages", "Activity", "Profile",
+    "Dashboard", "My properties", "Listings", "Agreements", "Finance", "Inspections", "Issues", "Complaints", "Messages", "Activity", "Profile",
   ]);
 });
 
````

Diff for `frontend/src/test/handlers.ts`:

````diff
diff --git a/frontend/src/test/handlers.ts b/frontend/src/test/handlers.ts
index 9445f61..f79ec0f 100644
--- a/frontend/src/test/handlers.ts
+++ b/frontend/src/test/handlers.ts
@@ -34,12 +34,19 @@ export const handlers = [
       categories: [
         { category: "agreements", email_enabled: true },
         { category: "messages", email_enabled: true },
+        { category: "issues", email_enabled: true },
+        { category: "complaints", email_enabled: true },
       ],
     }),
   ),
   http.get("*/api/v1/me/notification-deliveries", () => HttpResponse.json({ items: [], next_cursor: null })),
   // Messages (7a): tenancy, property and My tenancy pages show a Messages card.
   http.get("*/api/v1/conversations", () => HttpResponse.json({ items: [], next_cursor: null })),
+  // Issues and complaints (8a): Home cards and the tenancy, property and My tenancy Issues cards.
+  http.get("*/api/v1/issues", () => HttpResponse.json({ items: [], next_cursor: null })),
+  http.get("*/api/v1/issues/summary", () => HttpResponse.json({ open_by_status: {}, open_by_priority: {}, unassigned: 0 })),
+  http.get("*/api/v1/complaints", () => HttpResponse.json({ items: [], next_cursor: null })),
+  http.get("*/api/v1/complaints/summary", () => HttpResponse.json({ open: 0, overdue: 0, escalated: 0 })),
   // S-F3: landlords' property pages ask who can access the property; 404 means the card stays hidden.
   http.get("*/api/v1/properties/:propertyId/access", () =>
     HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }),
````

- [ ] **Step 2: Run them and see them fail**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npx vitest run src/pages/cases src/layout src/pages/owner.test.tsx src/pages/properties/landlord-own.test.tsx
```

Expected: the new card, switch and blocker tests fail, and the navigation tests fail on the old menus (14 failures).

- [ ] **Step 3: Implement**

Diff for `frontend/src/layout/nav.ts`:

````diff
diff --git a/frontend/src/layout/nav.ts b/frontend/src/layout/nav.ts
index e10e2f7..25b2b3a 100644
--- a/frontend/src/layout/nav.ts
+++ b/frontend/src/layout/nav.ts
@@ -56,7 +56,7 @@ export const MOBILE_TABS: Record<RoleGroup, NavItem[]> = {
     { label: "Home", to: "/home", icon: "home" },
     { label: "My Tenancy", to: "/tenancy", icon: "file" },
     { label: "Payments", to: "/payments", icon: "wallet" },
-    { label: "Support", to: "/support", icon: "msg" },
+    { label: "Issues", to: "/issues", icon: "alert" },
     { label: "Profile", to: "/profile", icon: "user" },
   ],
   applicant: [
@@ -76,7 +76,8 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "Viewings", to: "/viewings", icon: "clip", permission: "viewings.manage", badge: "viewings" },
     { label: "Finance", to: "/finance", icon: "wallet" },
     { label: "Inspections", to: "/inspections", icon: "clip" },
-    { label: "Issues and complaints", to: "/issues", icon: "alert" },
+    { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" },
+    { label: "Complaints", to: "/complaints", icon: "flag", permission: "complaints.view" },
     { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
     { label: "Documents", to: "/documents", icon: "receipt" },
     { label: "Activity", to: "/activity", icon: "activity" },
@@ -92,6 +93,8 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "Viewings", to: "/viewings", icon: "clip", permission: "viewings.manage", badge: "viewings" },
     { label: "Tenancies", to: "/tenancies", icon: "file" },
     { label: "Agreements", to: "/agreements", icon: "receipt" },
+    { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" },
+    { label: "Complaints", to: "/complaints", icon: "flag", permission: "complaints.view" },
     { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
     { label: "People", to: "/people", icon: "team" },
     { label: "Profile", to: "/profile", icon: "user" },
@@ -104,7 +107,8 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "Agreements", to: "/agreements", icon: "file" },
     { label: "Finance", to: "/finance", icon: "wallet" },
     { label: "Inspections", to: "/inspections", icon: "clip" },
-    { label: "Issues", to: "/issues", icon: "alert" },
+    { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" },
+    { label: "Complaints", to: "/complaints", icon: "flag", permission: "complaints.view" },
     { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
     { label: "Activity", to: "/activity", icon: "activity" },
     { label: "Profile", to: "/profile", icon: "user" },
@@ -115,7 +119,8 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "Agreement", to: "/agreements", icon: "file" },
     { label: "Payments", to: "/payments", icon: "wallet" },
     { label: "Inspections", to: "/inspections", icon: "clip" },
-    { label: "Support", to: "/support", icon: "alert" },
+    { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" },
+    { label: "Complaints", to: "/complaints", icon: "flag", permission: "complaints.view" },
     { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
     { label: "Profile", to: "/profile", icon: "user" },
   ],
@@ -140,5 +145,4 @@ export const COMING_SOON_ROUTES = [
   { path: "/documents", title: "Documents" },
   { path: "/activity", title: "Activity" },
   { path: "/payments", title: "Payments" },
-  { path: "/support", title: "Support" },
 ];
````

Diff for `frontend/src/pages/Home.tsx`:

````diff
diff --git a/frontend/src/pages/Home.tsx b/frontend/src/pages/Home.tsx
index d425375..e8d7e2b 100644
--- a/frontend/src/pages/Home.tsx
+++ b/frontend/src/pages/Home.tsx
@@ -6,6 +6,7 @@ import { useAuth } from "@/auth/AuthProvider";
 import { useSelfManaged } from "@/auth/workspace";
 import { ROLE_LABELS } from "@/layout/nav";
 import { ActionNeededCard, AgreementSummaryCard } from "@/pages/agreements/AgreementsPage";
+import { OpenComplaintsCard, OpenIssuesCard, YourComplaintsCard, YourIssuesCard } from "@/pages/cases/HomeCards";
 import { Button, Card, Hero, useToast } from "@/ui";
 
 function greeting(date = new Date()): string {
@@ -44,7 +45,7 @@ function NewAccessNotice() {
 }
 
 export function Home() {
-  const { me, activeMembership, can } = useAuth();
+  const { me, activeMembership, can, role } = useAuth();
   const selfManaged = useSelfManaged();
   const firstName = me?.user.full_name.split(" ")[0] || "there";
   return (
@@ -56,6 +57,18 @@ export function Home() {
       <NewAccessNotice />
       <ActionNeededCard />
       {can("agreements.manage") && <AgreementSummaryCard />}
+      {(can("issues.manage") || (role === "landlord" && can("issues.view"))) && (
+        <div className="grid gap-4 md:grid-cols-2">
+          <OpenIssuesCard />
+          {can("complaints.view") && <OpenComplaintsCard />}
+        </div>
+      )}
+      {can("issues.report") && (
+        <div className="grid gap-4 md:grid-cols-2">
+          <YourIssuesCard />
+          {can("complaints.raise") && <YourComplaintsCard />}
+        </div>
+      )}
       <Hero title="Your dashboard is on its way" subtitle="Properties, agreements, rent and issues arrive in the next releases." />
       <Card title="What you can do now">
         <p className="text-sm text-body">
````

New file `frontend/src/pages/cases/HomeCards.tsx`:

````tsx
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { Card } from "@/ui";
import { ComplaintRow } from "../complaints/ComplaintsList";
import { COMPLAINTS_KEY } from "../complaints/queries";
import { IssueRow } from "../issues/IssuesList";
import { ISSUES_KEY } from "../issues/queries";
import { ISSUE_STATUSES, PRIORITIES, complaintCategories } from "./labels";

const MORE = "inline-flex h-11 items-center text-sm font-semibold text-primary";

function Counts({ label, counts, names }: { label: string; counts: Record<string, number>; names: Record<string, string> }) {
  const rows = Object.keys(names).filter((k) => (counts[k] ?? 0) > 0);
  return (
    <div>
      <h3 className="text-xs font-semibold uppercase tracking-wide text-body">{label}</h3>
      {rows.length === 0 ? (
        <p className="text-sm text-body">None</p>
      ) : (
        <ul aria-label={label} className="text-sm text-navy">
          {rows.map((k) => (
            <li key={k}>{`${names[k]}: ${counts[k]}`}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** "Open issues" for the managing side and landlords: counts by status and priority. */
export function OpenIssuesCard() {
  const summary = useQuery({
    queryKey: [...ISSUES_KEY, "summary"],
    queryFn: async () => unwrap(await api.GET("/api/v1/issues/summary")),
  });
  const statuses = Object.fromEntries(Object.entries(ISSUE_STATUSES).map(([k, [t]]) => [k, t]));
  return (
    <Card title="Open issues">
      {summary.isPending ? (
        <p className="text-sm text-body">Loading issues</p>
      ) : summary.isError ? (
        <p className="text-sm text-body">{errorText(summary.error, "Couldn't load issues.")}</p>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          <Counts label="By status" counts={summary.data.open_by_status} names={statuses} />
          <Counts label="By priority" counts={summary.data.open_by_priority} names={PRIORITIES} />
          {summary.data.unassigned !== null && <p className="text-sm font-semibold text-navy">{`Unassigned: ${summary.data.unassigned}`}</p>}
        </div>
      )}
      <Link to="/issues" className={MORE}>View issues</Link>
    </Card>
  );
}

/** "Open complaints": open and overdue, plus escalated for the managing side. */
export function OpenComplaintsCard() {
  const { can } = useAuth();
  const summary = useQuery({
    queryKey: [...COMPLAINTS_KEY, "summary"],
    queryFn: async () => unwrap(await api.GET("/api/v1/complaints/summary")),
  });
  return (
    <Card title="Open complaints">
      {summary.isPending ? (
        <p className="text-sm text-body">Loading complaints</p>
      ) : summary.isError ? (
        <p className="text-sm text-body">{errorText(summary.error, "Couldn't load complaints.")}</p>
      ) : (
        <ul aria-label="Complaint counts" className="text-sm text-navy">
          <li>{`Open: ${summary.data.open}`}</li>
          <li>{`Overdue: ${summary.data.overdue}`}</li>
          {can("complaints.manage") && <li>{`Escalated: ${summary.data.escalated}`}</li>}
        </ul>
      )}
      <Link to="/complaints" className={MORE}>View complaints</Link>
    </Card>
  );
}

/** A tenant's open issues with their status, and "Report an issue". */
export function YourIssuesCard() {
  const list = useQuery({
    queryKey: [...ISSUES_KEY, "home"],
    queryFn: async () => unwrap(await api.GET("/api/v1/issues", { params: { query: { open: true, limit: 5 } } })),
  });
  return (
    <Card title="Your issues">
      {list.isPending ? (
        <p className="text-sm text-body">Loading issues</p>
      ) : list.isError ? (
        <p className="text-sm text-body">{errorText(list.error, "Couldn't load issues.")}</p>
      ) : list.data.items.length === 0 ? (
        <p className="text-sm text-body">You have no open issues.</p>
      ) : (
        <ul className="divide-y divide-surface">
          {list.data.items.map((i) => (
            <li key={i.id}>
              <IssueRow issue={i} showPriority={false} />
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Link to="/issues/new" className="inline-flex h-11 items-center rounded-xl border border-line px-4 text-sm font-semibold text-navy hover:bg-surface">
          Report an issue
        </Link>
        <Link to="/issues" className={MORE}>View all issues</Link>
      </div>
    </Card>
  );
}

/** A tenant's complaints, shown only when they have any. */
export function YourComplaintsCard() {
  const categories = complaintCategories(useSelfManaged());
  const list = useQuery({
    queryKey: [...COMPLAINTS_KEY, "home"],
    queryFn: async () => unwrap(await api.GET("/api/v1/complaints", { params: { query: { limit: 5 } } })),
  });
  if (!list.data || list.data.items.length === 0) return null;
  return (
    <Card title="Your complaints">
      <ul className="divide-y divide-surface">
        {list.data.items.map((c) => (
          <li key={c.id}>
            <ComplaintRow complaint={c} categories={categories} />
          </li>
        ))}
      </ul>
      <Link to="/complaints" className={MORE}>View all complaints</Link>
    </Card>
  );
}
````

New file `frontend/src/pages/issues/IssuesCard.tsx`:

````tsx
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { Card } from "@/ui";
import { IssueRow } from "./IssuesList";
import { ISSUES_KEY } from "./queries";

type Scope = { tenancyId: string } | { propertyId: string };

/** Issues of a tenancy or a property on its page, open ones first (the issue history, spec 8a,
 * section 4). `action` is the "Report an issue" or "Record an issue" link, when the person may use it. */
export function IssuesCard({ scope, action, showPriority = true }: { scope: Scope; action?: { label: string; to: string }; showPriority?: boolean }) {
  const filter = "tenancyId" in scope ? { tenancy_id: scope.tenancyId } : { property_id: scope.propertyId };
  const query = useQuery({
    queryKey: [...ISSUES_KEY, "card", filter],
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/issues", { params: { query: { ...filter, open: false, limit: 10 } } }));
      const open = page.items.filter((i) => i.status !== "resolved");
      return [...open, ...page.items.filter((i) => i.status === "resolved")];
    },
  });
  return (
    <Card title="Issues">
      {query.isPending ? (
        <p className="text-sm text-body">Loading issues</p>
      ) : query.isError ? (
        <p className="text-sm text-body">{errorText(query.error, "Couldn't load issues.")}</p>
      ) : query.data.length === 0 ? (
        <p className="text-sm text-body">No issues reported.</p>
      ) : (
        <ul className="divide-y divide-surface">
          {query.data.map((i) => (
            <li key={i.id}>
              <IssueRow issue={i} showPriority={showPriority} />
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        {action && (
          <Link to={action.to} className="inline-flex h-11 items-center rounded-xl border border-line px-4 text-sm font-semibold text-navy hover:bg-surface">
            {action.label}
          </Link>
        )}
        <Link to="/issues" className="inline-flex h-11 items-center text-sm font-semibold text-primary">View all issues</Link>
      </div>
    </Card>
  );
}
````

Diff for `frontend/src/pages/notifications/labels.ts`:

````diff
diff --git a/frontend/src/pages/notifications/labels.ts b/frontend/src/pages/notifications/labels.ts
index 51d800e..2af692e 100644
--- a/frontend/src/pages/notifications/labels.ts
+++ b/frontend/src/pages/notifications/labels.ts
@@ -4,6 +4,8 @@ import type { Delivery } from "./queries";
 export const CATEGORIES = [
   { key: "agreements", label: "Agreements", hint: "Approvals, documents to sign, corrections and completed agreements" },
   { key: "messages", label: "Messages", hint: "New messages about your properties and tenancies" },
+  { key: "issues", label: "Issues", hint: "New issues, updates, status changes and issues assigned to you" },
+  { key: "complaints", label: "Complaints", hint: "New complaints, responses, outcomes and complaints assigned to you" },
 ] as const;
 
 const TYPE_LABELS: Record<string, string> = {
@@ -13,6 +15,16 @@ const TYPE_LABELS: Record<string, string> = {
   "agreement.correction_requested": "Agreement correction",
   "agreement.completed": "Agreement complete",
   "message.received": "New message",
+  "issue.reported": "New issue",
+  "issue.status_changed": "Issue status changed",
+  "issue.updated": "Issue update",
+  "issue.assigned": "Issue assigned to you",
+  "complaint.submitted": "New complaint",
+  "complaint.updated": "Complaint update",
+  "complaint.comment": "Tenant added to a complaint",
+  "complaint.assigned": "Complaint assigned to you",
+  "complaint.internal_note": "Internal note on a complaint",
+  "complaint.closed": "Complaint closed",
 };
 
 export function typeLabel(type: string): string {
````

Diff for `frontend/src/pages/people/PersonPage.tsx`:

````diff
diff --git a/frontend/src/pages/people/PersonPage.tsx b/frontend/src/pages/people/PersonPage.tsx
index d4062bd..b923185 100644
--- a/frontend/src/pages/people/PersonPage.tsx
+++ b/frontend/src/pages/people/PersonPage.tsx
@@ -22,6 +22,7 @@ const BLOCKERS: Record<string, string> = {
   staff_member: "They are a member of agency staff.",
   already_erased: "Their personal data has already been erased.",
   owns_workspace_properties: "They manage their own properties. Archive or hand over the properties first.",
+  open_complaint: "They have an open complaint. Close it first.",
 };
 
 // Owners never see "agency" (overview global constraints).
````

Diff for `frontend/src/pages/properties/PropertyDetail.tsx`:

````diff
diff --git a/frontend/src/pages/properties/PropertyDetail.tsx b/frontend/src/pages/properties/PropertyDetail.tsx
index 26f76ed..35c07e2 100644
--- a/frontend/src/pages/properties/PropertyDetail.tsx
+++ b/frontend/src/pages/properties/PropertyDetail.tsx
@@ -12,6 +12,7 @@ import { ListingCard } from "../listings/ListingCard";
 import { ApprovalToggle } from "./ApprovalToggle";
 import { PropertyActions } from "./PropertyActions";
 import { TenanciesCard } from "../tenancies/TenanciesCard";
+import { IssuesCard } from "../issues/IssuesCard";
 import { MessagesCard } from "../messages/MessagesCard";
 import { ViewingsCard } from "../viewings/ViewingsCard";
 import { LandlordsCard } from "./LandlordsCard";
@@ -107,6 +108,12 @@ function PropertyDetailBody({ propertyId }: { propertyId: string }) {
         {can("messages.use") && (can("messages.manage") || roleGroup(role) === "landlord") && (
           <MessagesCard scope={{ propertyId: p.id }} start={p.archived_at ? undefined : { kind: "property", propertyId: p.id }} />
         )}
+        {can("issues.view") && (
+          <IssuesCard
+            scope={{ propertyId: p.id }}
+            action={can("issues.manage") && !p.archived_at ? { label: "Record an issue", to: `/issues/new?property=${p.id}` } : undefined}
+          />
+        )}
       </div>
     </div>
   );
````

Diff for `frontend/src/pages/tenancies/MyTenancy.tsx`:

````diff
diff --git a/frontend/src/pages/tenancies/MyTenancy.tsx b/frontend/src/pages/tenancies/MyTenancy.tsx
index a728f8f..ff96ee3 100644
--- a/frontend/src/pages/tenancies/MyTenancy.tsx
+++ b/frontend/src/pages/tenancies/MyTenancy.tsx
@@ -9,6 +9,7 @@ import { JURISDICTION_LABELS, PROPERTY_TYPE_LABELS, label } from "@/lib/labels";
 import { Badge, Card, EmptyState, KeyValue, LoadError, PageHeader, SelectField, Spinner } from "@/ui";
 import { YourAgreement } from "../agreements/YourAgreement";
 import { Forbidden } from "../Forbidden";
+import { IssuesCard } from "../issues/IssuesCard";
 import { MessagesCard } from "../messages/MessagesCard";
 import { termText, useTenancyQuery } from "./queries";
 
@@ -100,6 +101,13 @@ function MyTenancyBody() {
             <KeyValue rows={[{ label: "Name", value: t.agency_name }]} />
           </Card>
           {can("messages.use") && <MessagesCard scope={{ tenancyId: t.id }} start={{ kind: "tenancy", tenancyId: t.id }} startLabel={selfManaged ? "Message the owner" : "Message the agent"} />}
+          {can("issues.view") && (
+            <IssuesCard
+              scope={{ tenancyId: t.id }}
+              showPriority={false}
+              action={can("issues.report") ? { label: "Report an issue", to: `/issues/new?tenancy=${t.id}` } : undefined}
+            />
+          )}
           {t.tenants.length > 1 && (
             <Card title="Tenants">
               <ul className="divide-y divide-surface">
````

Diff for `frontend/src/pages/tenancies/TenancyDetail.tsx`:

````diff
diff --git a/frontend/src/pages/tenancies/TenancyDetail.tsx b/frontend/src/pages/tenancies/TenancyDetail.tsx
index c634ed0..756b06b 100644
--- a/frontend/src/pages/tenancies/TenancyDetail.tsx
+++ b/frontend/src/pages/tenancies/TenancyDetail.tsx
@@ -7,6 +7,7 @@ import { END_REASON_LABELS, JURISDICTION_LABELS, label } from "@/lib/labels";
 import { Badge, Card, KeyValue, LoadError, PageHeader, Spinner, StatusBadge } from "@/ui";
 import { AgreementCard } from "../agreements/AgreementCard";
 import { Forbidden } from "../Forbidden";
+import { IssuesCard } from "../issues/IssuesCard";
 import { MessagesCard } from "../messages/MessagesCard";
 import { ActiveManagement } from "./ActiveManagement";
 import { DraftManagement } from "./DraftManagement";
@@ -80,6 +81,12 @@ function TenancyDetailBody({ tenancyId }: { tenancyId: string }) {
             start={t.status === "draft" || t.status === "active" ? { kind: "tenancy", tenancyId: t.id } : undefined}
           />
         )}
+        {can("issues.view") && (
+          <IssuesCard
+            scope={{ tenancyId: t.id }}
+            action={can("issues.manage") && t.status === "active" ? { label: "Record an issue", to: `/issues/new?property=${t.property_id}&tenancy=${t.id}` } : undefined}
+          />
+        )}
       </div>
       {t.agreement_status && can("agreements.view") && <AgreementCard tenancyId={t.id} />}
       {t.can_manage && t.status === "draft" && <DraftManagement key={`${t.id}-draft`} tenancy={t} />}
````

Diff for `frontend/src/routes.tsx`:

````diff
diff --git a/frontend/src/routes.tsx b/frontend/src/routes.tsx
index 7f7e3f4..b9a848b 100644
--- a/frontend/src/routes.tsx
+++ b/frontend/src/routes.tsx
@@ -111,6 +111,7 @@ function MainRoutes() {
         <Route path="/messages" element={<MessagesList />} />
         <Route path="/messages/:conversationId" element={<ConversationPage />} />
         <Route path="/issues" element={<IssuesList />} />
+        <Route path="/support" element={<Navigate to="/issues" replace />} />
         <Route path="/issues/new" element={<IssueNew />} />
         <Route path="/issues/:issueId" element={<IssueDetail />} />
         <Route path="/complaints" element={<ComplaintsList />} />
````

- [ ] **Step 4: Run the tests and the gate**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend && npm run lint && npm run typecheck && npm test
```

Expected: clean lint and type-check; every frontend test passes (407 in 47 files).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/layout/layout.test.tsx frontend/src/layout/nav.ts frontend/src/pages/Home.tsx frontend/src/pages/cases/HomeCards.tsx frontend/src/pages/cases/cases-cards.test.tsx frontend/src/pages/complaints/complaints.test.tsx frontend/src/pages/issues/IssuesCard.tsx frontend/src/pages/notifications/labels.ts frontend/src/pages/owner.test.tsx frontend/src/pages/people/PersonPage.tsx frontend/src/pages/properties/PropertyDetail.tsx frontend/src/pages/properties/landlord-own.test.tsx frontend/src/pages/tenancies/MyTenancy.tsx frontend/src/pages/tenancies/TenancyDetail.tsx frontend/src/routes.tsx frontend/src/test/handlers.ts
git commit -m "feat(frontend): home and record cards, navigation, notification switches and the open complaint blocker" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

