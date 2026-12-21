# Rent reminders (Sub-project 6b) Implementation Plan - Part 02: Infrastructure and frontend

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The jobs task can send email; the managing side sets reminders up on `/rent` and pauses one tenancy on its rent page; rent has its own notification labels and email switch.

**Architecture:** I-1 changes only `infra/`; F-1 and F-2 change only `frontend/`. They start from B-5 and can be done in any order between themselves, except F-2 after F-1 (shared MSW handlers).

**Tech Stack:** See `2026-12-21-rent-reminders-00-overview.md`.

**Spec:** `docs/superpowers/specs/2026-12-21-rent-and-money-design.md`, part 6b. The overview's Global Constraints, Decisions (D1 to D19) and Shared contracts apply to every task here.

---

### Task I-1: The jobs task can email rent reminders

Spec 6b, section 5: the jobs task needs the email settings and `ses:SendEmail`. It gets `PP_EMAIL_SENDER=ses` and
`PP_EMAIL_FROM` (the same from address as the API) and the same `SendEmail` statement as the API role, restricted to
the domain identity and `ses:FromAddress`, built by one local function so the two cannot drift. The migrate task
still cannot send. The jobs security group already has outbound access through the NAT gateway (it reaches S3
today), so no network change.

**Files:**

- Modify: `infra/pp_infra/app_service.py`
- Modify: `infra/tests/test_app_service.py`

**Interfaces:**

- Consumes: B-5 (the job sends through `build_email_sender(settings)`, which needs `PP_EMAIL_SENDER=ses` and an
  `@` in `PP_EMAIL_FROM` outside local).
- Produces: in `PpApp-<env>`, the `jobs` container's environment gains `PP_EMAIL_SENDER` and `PP_EMAIL_FROM`, and
  `JobsTaskTaskRole` gains the statement `SendEmail`.

- [ ] **Step 1: Write the failing tests**

Apply in this order.

Diff for `infra/tests/test_app_service.py`:

```diff
diff --git a/infra/tests/test_app_service.py b/infra/tests/test_app_service.py
index 96d9ac2..1d03843 100644
--- a/infra/tests/test_app_service.py
+++ b/infra/tests/test_app_service.py
@@ -552,17 +552,21 @@ def test_only_the_jobs_role_deletes_documents_attachments_and_evidence(cfg: EnvC
     (container,) = jobs["Properties"]["ContainerDefinitions"]
     assert container["Name"] == "jobs" and container["Command"] == PURGE_COMMAND
     assert "HealthCheck" not in container
-    names = {e["Name"] for e in container["Environment"]}
-    assert {"PP_DOCUMENTS_BUCKET", "PP_APPLICATION_RETENTION_DAYS"} <= names
+    env = {e["Name"]: e.get("Value") for e in container["Environment"]}
+    assert {"PP_DOCUMENTS_BUCKET", "PP_APPLICATION_RETENTION_DAYS"} <= set(env)
+    # Rent reminders are emailed by the daily job (rent spec 6b).
+    assert env["PP_EMAIL_SENDER"] == "ses" and env["PP_EMAIL_FROM"] == "no-reply@example.com"
     assert {s["Name"] for s in container["Secrets"]} == {"PP_DATABASE_SECRET", "PP_REPORT_IP_SALT"}
 
 
 def test_ses_domain_identity_and_send_permission(cfg: EnvConfig) -> None:
     t, _ = build(cfg)
     t.has_resource_properties("AWS::SES::EmailIdentity", {"EmailIdentity": "example.com"})
-    (send,) = [s for s in _role_statements(t, "ApiTaskTaskRole") if s.get("Sid") == "SendEmail"]
-    assert send["Action"] == "ses:SendEmail"
-    assert send["Condition"] == {"StringEquals": {"ses:FromAddress": "no-reply@example.com"}}
-    assert "SendEmail" not in json.dumps(_role_statements(t, "JobsTaskTaskRole"))
+    for role in ("ApiTaskTaskRole", "JobsTaskTaskRole"):  # the jobs task sends rent reminders
+        (send,) = [s for s in _role_statements(t, role) if s.get("Sid") == "SendEmail"]
+        assert send["Action"] == "ses:SendEmail"
+        assert send["Condition"] == {"StringEquals": {"ses:FromAddress": "no-reply@example.com"}}
+        assert "EmailIdentity" in json.dumps(send["Resource"])
+    assert "SendEmail" not in json.dumps(_role_statements(t, "MigrateTaskTaskRole"))
     # DKIM records for the identity are written to the hosted zone
     assert len(t.find_resources("AWS::Route53::RecordSet", {"Properties": {"Type": "CNAME"}})) >= 3
```

- [ ] **Step 2: Run them and see them fail**

```bash
cd infra
uv run pytest -q tests/test_app_service.py
```

Expected: `2 failed, 31 passed` (`test_only_the_jobs_role_deletes_documents_attachments_and_evidence` on the jobs task's missing email settings, `test_ses_domain_identity_and_send_permission` on the jobs role's missing `SendEmail`).

- [ ] **Step 3: Implement**

Apply in this order.

Diff for `infra/pp_infra/app_service.py`:

```diff
diff --git a/infra/pp_infra/app_service.py b/infra/pp_infra/app_service.py
index 65a8b13..2b81118 100644
--- a/infra/pp_infra/app_service.py
+++ b/infra/pp_infra/app_service.py
@@ -233,8 +233,10 @@ class AppStack(cdk.Stack):
                 resources=[data.documents_bucket.arn_for_objects(f"{p}*") for p in SCANNED_PREFIXES],
             )
         )
-        api_task.task_role.add_to_principal_policy(
-            iam.PolicyStatement(
+
+        # Notification email: from the API, and from the jobs task for rent reminders (rent spec 6b).
+        def send_email() -> iam.PolicyStatement:
+            return iam.PolicyStatement(
                 sid="SendEmail",
                 actions=["ses:SendEmail"],
                 resources=[
@@ -242,7 +244,8 @@ class AppStack(cdk.Stack):
                 ],
                 conditions={"StringEquals": {"ses:FromAddress": email_from}},
             )
-        )
+
+        api_task.task_role.add_to_principal_policy(send_email())
         api_task.task_role.add_to_principal_policy(
             iam.PolicyStatement(
                 sid="EraseDisablesUser",
@@ -497,7 +500,8 @@ class AppStack(cdk.Stack):
         # Daily retention purge (spec 5.6; agreements spec section 8): a task definition of its own,
         # because its role is the only one that may delete agreement documents and message attachments
         # (messages spec 10.3). Same image, settings
-        # and secrets as the API, no web server and no health check.
+        # and secrets as the API, no web server and no health check. It also sends rent reminders, so
+        # it has the email settings and the same SES permission as the API (rent spec 6b).
         jobs_task = ecs.FargateTaskDefinition(
             self,
             "JobsTask",
@@ -515,6 +519,9 @@ class AppStack(cdk.Stack):
                 **common_env,
                 "PP_APPLICATION_RETENTION_DAYS": str(APPLICATION_RETENTION_DAYS),
                 "PP_DOCUMENTS_BUCKET": data.documents_bucket.bucket_name,
+                # Rent reminders (rent spec 6b) are emailed by the daily job.
+                "PP_EMAIL_SENDER": "ses",
+                "PP_EMAIL_FROM": email_from,
             },
             secrets={
                 "PP_DATABASE_SECRET": ecs.Secret.from_secrets_manager(data.db_app_secret),
@@ -529,6 +536,7 @@ class AppStack(cdk.Stack):
                 resources=[data.documents_bucket.arn_for_objects(f"{p}*") for p in SCANNED_PREFIXES],
             )
         )
+        jobs_task.task_role.add_to_principal_policy(send_email())
         self.jobs_schedule_group_name = f"{cfg.prefix}-jobs"
         jobs_group = scheduler.CfnScheduleGroup(self, "JobsGroup", name=self.jobs_schedule_group_name)
         schedule_role = iam.Role(
```

- [ ] **Step 4: Run the gate**

```bash
cd infra
uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q
```

Expected: all checks pass, 107 tests.

- [ ] **Step 5: Commit**

```bash
git add infra/pp_infra/app_service.py infra/tests/test_app_service.py
git commit -m "feat(infra): the jobs task can email rent reminders" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task F-1: Reminder settings on the rent page and rent notification labels

`/rent` (managing side, no property filter) gains a **Rent reminders** card under the month's figures: "Reminders
are off" or "On since <date>", what is sent and when ("Emails never show amounts or dates"), and **Change
reminders**, which opens a form mounted only while editing (starts from the loaded settings once, never refilled):
the switch and the three day counts, checked in the browser with the server's messages, and a failed save keeps
what was typed. A failed load shows an error with **Retry**, never "off". The notification settings gain "Email
me about rent", and the recent emails and the centre name the three rent types. The default MSW handlers gain the
settings and the new rent account fields.

**Files:**

- Modify: `frontend/src/pages/notifications/labels.ts`
- Create: `frontend/src/pages/rent/ReminderSettings.tsx`
- Modify: `frontend/src/pages/rent/RentList.tsx`
- Create: `frontend/src/pages/rent/rent-reminders.test.tsx`
- Modify: `frontend/src/test/handlers.ts`

**Interfaces:**

- Consumes: B-3's routes through the types regenerated in B-5; `RENT_KEY` from `pages/rent/queries.ts`;
  `Card`, `CheckboxField`, `TextField`, `FormError`, `LoadError`, `Button`, `Spinner`, `useToast` from `@/ui`.
- Produces: `pages/rent/ReminderSettings.tsx`: `ReminderSettingsCard`, `REMINDER_SETTINGS_KEY = ["rent",
  "reminder-settings"]`; `CATEGORIES` gains `rent`; `TYPE_LABELS` gains `rent.due_soon` ("Rent due soon"),
  `rent.unpaid` ("Rent payment not recorded"), `rent.arrears` ("Late rent").

- [ ] **Step 1: Write the failing tests**

Apply in this order.

New file `frontend/src/pages/rent/rent-reminders.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

const OFF = { enabled: false, before_days: 3, after_days: 3, final_days: 14, enabled_on: null };

async function openForm() {
  renderWithProviders(<AppRoutes />, { route: "/rent" });
  const card = await screen.findByRole("region", { name: "Rent reminders" });
  await userEvent.click(await within(card).findByRole("button", { name: "Change reminders" }));
  return card;
}

test("reminders are off until the managing side turns them on with its own timings", async () => {
  signIn("agency_staff");
  let saved: unknown = null;
  server.use(
    http.put("*/api/v1/rent/reminder-settings", async ({ request }) => {
      saved = await request.json();
      return HttpResponse.json({ enabled: true, before_days: 5, after_days: 3, final_days: 21, enabled_on: "2027-03-10" });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/rent" });
  const card = await screen.findByRole("region", { name: "Rent reminders" });
  expect(await within(card).findByText("Reminders are off")).toBeInTheDocument();
  expect(within(card).getByText(/3 days before rent is due, then 3 days and 14 days after it/)).toBeInTheDocument();
  expect(within(card).getByText(/Emails never show amounts or dates/)).toBeInTheDocument();

  await userEvent.click(within(card).getByRole("button", { name: "Change reminders" }));
  await userEvent.click(within(card).getByRole("checkbox", { name: "Send rent reminders to tenants" }));
  const before = within(card).getByRole("textbox", { name: "Days before the due date" });
  await userEvent.clear(before);
  await userEvent.type(before, "5");
  const last = within(card).getByRole("textbox", { name: "Days after the due date, last reminder" });
  await userEvent.clear(last);
  await userEvent.type(last, "21");
  await userEvent.click(within(card).getByRole("button", { name: "Save reminders" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Reminder settings saved");
  expect(saved).toEqual({ enabled: true, before_days: 5, after_days: 3, final_days: 21 });
  expect(await within(card).findByText("On since 10 Mar 2027")).toBeInTheDocument();
  expect(within(card).getByText(/5 days before rent is due, then 3 days and 21 days after it/)).toBeInTheDocument();
});

test("timings are checked before anything is sent", async () => {
  signIn("owner_landlord");
  let calls = 0;
  server.use(
    http.put("*/api/v1/rent/reminder-settings", () => {
      calls += 1;
      return HttpResponse.json(OFF);
    }),
  );
  const card = await openForm();
  const before = within(card).getByRole("textbox", { name: "Days before the due date" });
  await userEvent.clear(before);
  await userEvent.type(before, "0");
  const after = within(card).getByRole("textbox", { name: "Days after the due date" });
  await userEvent.clear(after);
  await userEvent.type(after, "14");
  await userEvent.click(within(card).getByRole("button", { name: "Save reminders" }));
  expect(within(card).getByText("Choose between 1 and 14 days")).toBeInTheDocument();
  expect(within(card).getByText("The last reminder must come later than the first one after the due date")).toBeInTheDocument();
  expect(calls).toBe(0);
});

test("a refused save shows the server's message and keeps what was typed", async () => {
  signIn("agency_admin");
  server.use(
    http.put("*/api/v1/rent/reminder-settings", () =>
      HttpResponse.json(
        { type: "validation-error", title: "Invalid request", status: 422, errors: [{ loc: ["body", "after_days"], msg: "Choose between 1 and 29 days" }] },
        { status: 422 },
      ),
    ),
  );
  const card = await openForm();
  const after = within(card).getByRole("textbox", { name: "Days after the due date" });
  await userEvent.clear(after);
  await userEvent.type(after, "7");
  await userEvent.click(within(card).getByRole("checkbox", { name: "Send rent reminders to tenants" }));
  await userEvent.click(within(card).getByRole("button", { name: "Save reminders" }));
  expect(await within(card).findByText("Choose between 1 and 29 days")).toBeInTheDocument();
  expect(after).toHaveValue("7");
  expect(within(card).getByRole("checkbox", { name: "Send rent reminders to tenants" })).toBeChecked();
});

test("a failed load shows an error, never that reminders are off", async () => {
  signIn("agency_staff");
  server.use(
    http.get("*/api/v1/rent/reminder-settings", () =>
      HttpResponse.json({ type: "about:blank", title: "Error", status: 500, detail: "Server error" }, { status: 500 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/rent" });
  const card = await screen.findByRole("region", { name: "Rent reminders" });
  expect(await within(card).findByText("Couldn't load this reminder setup")).toBeInTheDocument();
  expect(within(card).queryByText("Reminders are off")).not.toBeInTheDocument();
});

test("rent has its own email switch and names its notifications", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/me/notification-preferences", () =>
      HttpResponse.json({ categories: [{ category: "rent", email_enabled: true }] }),
    ),
    http.get("*/api/v1/me/notification-deliveries", () =>
      HttpResponse.json({
        items: [{ id: "d-1", type: "rent.unpaid", channel: "email", status: "sent", created_at: "2027-03-13T07:00:00Z" }],
        next_cursor: null,
      }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  expect(await screen.findByRole("checkbox", { name: "Email me about rent" })).toBeChecked();
  const recent = screen.getByRole("region", { name: "Recent emails" });
  expect(await within(recent).findByText("Rent payment not recorded")).toBeInTheDocument();
});
```

Diff for `frontend/src/test/handlers.ts`:

```diff
diff --git a/frontend/src/test/handlers.ts b/frontend/src/test/handlers.ts
index dfb1654..16d67f6 100644
--- a/frontend/src/test/handlers.ts
+++ b/frontend/src/test/handlers.ts
@@ -67,10 +67,15 @@ export const handlers = [
       tenancy_id: params.tenancyId, tenancy_status: "active", tracked: false, purged: false, rent_pence: 185000,
       rent_frequency: "monthly", first_due_on: null, opening: null, balance_pence: null, arrears_pence: null,
       next_due_on: null, next_due_pence: null, today: "2027-03-10", can_set_up: false, can_change_setup: false, can_record: false,
+      reminders_paused: null, reminders_pause_note: null, can_pause: false,
     }),
   ),
   http.get("*/api/v1/tenancies/:tenancyId/rent/entries", () => HttpResponse.json({ items: [], next_cursor: null })),
   http.get("*/api/v1/rent", () => HttpResponse.json({ items: [], next_cursor: null })),
+  // Rent reminders (6b): off with the default timings.
+  http.get("*/api/v1/rent/reminder-settings", () =>
+    HttpResponse.json({ enabled: false, before_days: 3, after_days: 3, final_days: 14, enabled_on: null }),
+  ),
   http.get("*/api/v1/rent/summary", () =>
     HttpResponse.json({ month_start: "2027-03-01", expected_pence: 0, received_pence: 0, outstanding_pence: 0, tracked: 0, untracked: 0 }),
   ),
```

- [ ] **Step 2: Run them and see them fail**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend
npx vitest run src/pages/rent/rent-reminders.test.tsx
```

Expected: `Tests  5 failed (5)` (no **Rent reminders** card, no rent email switch, no rent labels).

- [ ] **Step 3: Implement**

Apply in this order.

New file `frontend/src/pages/rent/ReminderSettings.tsx`:

```tsx
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { formatDate } from "@/lib/format";
import { Button, Card, CheckboxField, FormError, LoadError, Spinner, TextField, useToast } from "@/ui";
import { RENT_KEY } from "./queries";

type Settings = components["schemas"]["ReminderSettingsOut"];
type Problems = Record<string, string | undefined>;

export const REMINDER_SETTINGS_KEY = [...RENT_KEY, "reminder-settings"];
// Spec 6b and the plan's limits: the server checks the same.
const LIMITS = {
  before_days: { low: 1, high: 14 },
  after_days: { low: 1, high: 29 },
  final_days: { low: 2, high: 30 },
} as const;
const ORDER_MESSAGE = "The last reminder must come later than the first one after the due date";

function days(text: string): number | null {
  return /^\d{1,2}$/.test(text.trim()) ? Number(text.trim()) : null;
}

function rangeProblem(field: keyof typeof LIMITS, text: string): string | undefined {
  const { low, high } = LIMITS[field];
  const value = days(text);
  return value === null || value < low || value > high ? `Choose between ${low} and ${high} days` : undefined;
}

function describe(s: Settings): string {
  return (
    `Tenants get an email and a notification ${s.before_days} days before rent is due, then ${s.after_days} days ` +
    `and ${s.final_days} days after it if no payment is recorded. Emails never show amounts or dates.`
  );
}

/** The workspace's rent reminders (spec 6b): off until the managing side turns them on. A failed
 * load shows an error, never "off". */
export function ReminderSettingsCard() {
  const query = useQuery({
    queryKey: REMINDER_SETTINGS_KEY,
    queryFn: async () => unwrap(await api.GET("/api/v1/rent/reminder-settings")),
  });
  const [editing, setEditing] = useState(false);
  return (
    <Card title="Rent reminders">
      {query.isPending ? (
        <Spinner />
      ) : query.data === undefined ? (
        <LoadError error={query.error} thing="reminder setup" onRetry={() => void query.refetch()} />
      ) : editing ? (
        <ReminderForm settings={query.data} onDone={() => setEditing(false)} />
      ) : (
        <div className="space-y-2 text-sm text-body">
          <p className="font-semibold text-navy">
            {query.data.enabled ? `On since ${formatDate(query.data.enabled_on ?? "")}` : "Reminders are off"}
          </p>
          <p>{describe(query.data)}</p>
          <p>You get one notification in the app when a payment is late. Reminders can be paused for one tenancy on its rent page.</p>
          <Button variant="secondary" onClick={() => setEditing(true)}>
            Change reminders
          </Button>
        </div>
      )}
    </Card>
  );
}

/** Mounted only while editing: starts from the settings once and is never refilled. A failed
 * save keeps what was typed. */
function ReminderForm({ settings, onDone }: { settings: Settings; onDone: () => void }) {
  const [enabled, setEnabled] = useState(settings.enabled);
  const [before, setBefore] = useState(String(settings.before_days));
  const [after, setAfter] = useState(String(settings.after_days));
  const [final, setFinal] = useState(String(settings.final_days));
  const [problems, setProblems] = useState<Problems>({});
  const queryClient = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.PUT("/api/v1/rent/reminder-settings", {
          body: { enabled, before_days: days(before), after_days: days(after), final_days: days(final) },
        }),
      ),
    onSuccess: (saved) => {
      queryClient.setQueryData(REMINDER_SETTINGS_KEY, saved);
      toast.show("Reminder settings saved");
      onDone();
    },
  });
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  return (
    <form
      noValidate
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        const next: Problems = {
          before_days: rangeProblem("before_days", before),
          after_days: rangeProblem("after_days", after),
          final_days: rangeProblem("final_days", final),
        };
        if (!next.after_days && !next.final_days && (days(final) ?? 0) <= (days(after) ?? 0)) next.final_days = ORDER_MESSAGE;
        setProblems(next);
        if (Object.values(next).every((v) => v === undefined)) save.mutate();
      }}
    >
      <CheckboxField
        label="Send rent reminders to tenants"
        name="enabled"
        checked={enabled}
        onChange={setEnabled}
        hint="Only for tracked, active tenancies. Turning reminders on sends nothing for rent that was due before today."
      />
      <TextField label="Days before the due date" name="before_days" value={before} onChange={setBefore} inputMode="numeric" required error={shown("before_days")} />
      <TextField label="Days after the due date" name="after_days" value={after} onChange={setAfter} inputMode="numeric" required error={shown("after_days")} />
      <TextField label="Days after the due date, last reminder" name="final_days" value={final} onChange={setFinal} inputMode="numeric" required error={shown("final_days")} />
      <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not save the reminder settings" />
      <div className="flex justify-end gap-2">
        <Button type="button" variant="secondary" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" loading={save.isPending}>
          Save reminders
        </Button>
      </div>
    </form>
  );
}
```

Diff for `frontend/src/pages/rent/RentList.tsx`:

```diff
diff --git a/frontend/src/pages/rent/RentList.tsx b/frontend/src/pages/rent/RentList.tsx
index fd06bcd..1937107 100644
--- a/frontend/src/pages/rent/RentList.tsx
+++ b/frontend/src/pages/rent/RentList.tsx
@@ -5,6 +5,7 @@ import { formatDate, formatMoney, formatRent } from "@/lib/format";
 import { Badge, Button, Card, EmptyState, LinkRow, LoadError, PageHeader, Spinner } from "@/ui";
 import { Forbidden } from "../Forbidden";
 import { HomeRentCard } from "./RentCards";
+import { ReminderSettingsCard } from "./ReminderSettings";
 import { useRentList, type RentFilter, type RentRow } from "./queries";
 
 const TABS: { key: RentFilter; label: string; empty: string }[] = [
@@ -45,6 +46,7 @@ function RentListPage() {
     <div className="space-y-4">
       <PageHeader title="Rent" subtitle="Rent due and received, as recorded. The app never takes or holds money." />
       {!propertyId && <HomeRentCard />}
+      {!propertyId && <ReminderSettingsCard />}
       <nav aria-label="Rent lists" className="flex flex-wrap gap-2">
         {TABS.map((t) => (
           <button
```

Diff for `frontend/src/pages/notifications/labels.ts`:

```diff
diff --git a/frontend/src/pages/notifications/labels.ts b/frontend/src/pages/notifications/labels.ts
index 7661385..80addca 100644
--- a/frontend/src/pages/notifications/labels.ts
+++ b/frontend/src/pages/notifications/labels.ts
@@ -7,6 +7,7 @@ export const CATEGORIES = [
   { key: "issues", label: "Issues", hint: "New issues, updates, status changes and issues assigned to you" },
   { key: "complaints", label: "Complaints", hint: "New complaints, responses, outcomes and complaints assigned to you" },
   { key: "inspections", label: "Inspections", hint: "Proposed visits, replies, reports and comments on inspections" },
+  { key: "rent", label: "Rent", hint: "Reminders before and after rent is due, and late rent alerts" },
 ] as const;
 
 const TYPE_LABELS: Record<string, string> = {
@@ -36,6 +37,9 @@ const TYPE_LABELS: Record<string, string> = {
   "inspection.report_shared": "Inspection report shared",
   "inspection.comment": "Comment on an inspection",
   "inspection.acknowledged": "Inspection report acknowledged",
+  "rent.due_soon": "Rent due soon",
+  "rent.unpaid": "Rent payment not recorded",
+  "rent.arrears": "Late rent",
 };
 
 export function typeLabel(type: string): string {
```

- [ ] **Step 4: Run the gate**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend
npm run lint && npm run typecheck && npm test
```

Expected: lint and typecheck clean; 56 files, 542 tests pass.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/notifications/labels.ts frontend/src/pages/rent/ReminderSettings.tsx frontend/src/pages/rent/RentList.tsx frontend/src/pages/rent/rent-reminders.test.tsx frontend/src/test/handlers.ts
git commit -m "feat(rent): reminder settings on the rent page and rent notification labels" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task F-2: Pause and resume reminders for one tenancy

On the rent page's **Summary**, the managing side sees "Reminders: Not paused" or "Paused: <note>", with **Pause
reminders** (a dialog with an optional note of up to 200 characters, mounted only while open, kept on a failed
save) or **Resume reminders** (saves at once; a failure is a toast). The answer replaces the cached rent account.
Tenants and landlords get `null` for the pause from the server and see nothing about it.

**Files:**

- Create: `frontend/src/pages/rent/ReminderPause.tsx`
- Modify: `frontend/src/pages/rent/RentPage.tsx`
- Create: `frontend/src/pages/rent/rent-pause.test.tsx`

**Interfaces:**

- Consumes: B-3's `PUT /api/v1/tenancies/{tenancy_id}/rent/reminders` and the `RentAccountOut` fields;
  `rentKey(tenancyId)`; `Dialog`, `TextArea`, `FormError`, `Button`, `useToast`.
- Produces: `pages/rent/ReminderPause.tsx`: `ReminderPause({ account })`, mounted in the Summary card of
  `RentPage.tsx`.

- [ ] **Step 1: Write the failing tests**

Apply in this order.

New file `frontend/src/pages/rent/rent-pause.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture, rentAccountFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

const RENT = "*/api/v1/tenancies/t-riverside/rent";
const PAUSE = "*/api/v1/tenancies/t-riverside/rent/reminders";

test("the managing side pauses reminders with a note and resumes them", async () => {
  signIn("agency_staff");
  const sent: unknown[] = [];
  server.use(
    http.get(RENT, () => HttpResponse.json(rentAccountFixture({ tenancy_id: "t-riverside" }))),
    http.put(PAUSE, async ({ request }) => {
      const body = (await request.json()) as { paused: boolean; note: string };
      sent.push(body);
      return HttpResponse.json(
        rentAccountFixture({ tenancy_id: "t-riverside", reminders_paused: body.paused, reminders_pause_note: body.note }),
      );
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside/rent" });
  const summary = await screen.findByRole("region", { name: "Summary" });
  expect(within(summary).getByText("Not paused")).toBeInTheDocument();
  await userEvent.click(within(summary).getByRole("button", { name: "Pause reminders" }));
  const dialog = await screen.findByRole("dialog", { name: "Pause rent reminders?" });
  await userEvent.type(within(dialog).getByRole("textbox", { name: "Note (optional)" }), "  Payment plan agreed ");
  await userEvent.click(within(dialog).getByRole("button", { name: "Pause reminders" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Reminders paused");
  expect(sent[0]).toEqual({ paused: true, note: "Payment plan agreed" });
  expect(await within(summary).findByText("Paused: Payment plan agreed")).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

  await userEvent.click(within(summary).getByRole("button", { name: "Resume reminders" }));
  expect(await within(summary).findByText("Not paused")).toBeInTheDocument();
  expect(sent[1]).toEqual({ paused: false, note: "" });
});

test("a failed pause keeps the note and says why", async () => {
  signIn("owner_landlord");
  server.use(
    http.get(RENT, () => HttpResponse.json(rentAccountFixture({ tenancy_id: "t-riverside" }))),
    http.put(PAUSE, () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "This rent record was removed under the retention policy" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside/rent" });
  await userEvent.click(await screen.findByRole("button", { name: "Pause reminders" }));
  const dialog = await screen.findByRole("dialog", { name: "Pause rent reminders?" });
  const note = within(dialog).getByRole("textbox", { name: "Note (optional)" });
  await userEvent.type(note, "Away until May");
  await userEvent.click(within(dialog).getByRole("button", { name: "Pause reminders" }));
  expect(await within(dialog).findByText("This rent record was removed under the retention policy")).toBeInTheDocument();
  expect(note).toHaveValue("Away until May");
});

test("tenants and landlords never see the pause or its note", async () => {
  for (const role of ["tenant", "landlord"] as Role[]) {
    signIn(role);
    server.use(
      http.get(RENT, () =>
        HttpResponse.json(
          rentAccountFixture({ tenancy_id: "t-riverside", can_record: false, can_pause: false, reminders_paused: null, reminders_pause_note: null }),
        ),
      ),
    );
    const { unmount } = renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside/rent" });
    await screen.findByRole("region", { name: "Summary" });
    expect(screen.queryByText(/Reminders:/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pause reminders" })).not.toBeInTheDocument();
    unmount();
  }
});
```

- [ ] **Step 2: Run them and see them fail**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend
npx vitest run src/pages/rent/rent-pause.test.tsx
```

Expected: `Tests  2 failed | 1 passed (3)`. The test that tenants and landlords see nothing about the pause passes already: it guards the later steps.

- [ ] **Step 3: Implement**

Apply in this order.

New file `frontend/src/pages/rent/ReminderPause.tsx`:

```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { errorText, fieldErrors, unwrap } from "@/api/errors";
import { Button, Dialog, FormError, TextArea, useToast } from "@/ui";
import { rentKey, type RentAccount } from "./queries";

const MAX_PAUSE_NOTE = 200;

function useSavePause(tenancyId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: { paused: boolean; note: string }) =>
      unwrap(await api.PUT("/api/v1/tenancies/{tenancy_id}/rent/reminders", { params: { path: { tenancy_id: tenancyId } }, body })),
    onSuccess: (saved) => queryClient.setQueryData(rentKey(tenancyId), saved),
  });
}

/** The managing side's pause of rent reminders for one tenancy (spec 6b). Tenants and landlords
 * never see it: the server sends no pause for them. */
export function ReminderPause({ account }: { account: RentAccount }) {
  const [pausing, setPausing] = useState(false);
  const resume = useSavePause(account.tenancy_id);
  const toast = useToast();
  if (account.reminders_paused === null || account.reminders_paused === undefined) return null;
  return (
    <div className="mt-3 space-y-2 border-t border-surface pt-3 text-sm text-body">
      <p>
        <span className="font-semibold text-navy">Reminders: </span>
        {account.reminders_paused ? `Paused${account.reminders_pause_note ? `: ${account.reminders_pause_note}` : ""}` : "Not paused"}
      </p>
      {account.can_pause &&
        (account.reminders_paused ? (
          <Button
            variant="secondary"
            loading={resume.isPending}
            onClick={() =>
              resume.mutate(
                { paused: false, note: "" },
                {
                  onSuccess: () => toast.show("Reminders resumed"),
                  onError: (e) => toast.show(errorText(e, "Could not resume the reminders"), "error"),
                },
              )
            }
          >
            Resume reminders
          </Button>
        ) : (
          <Button variant="secondary" onClick={() => setPausing(true)}>
            Pause reminders
          </Button>
        ))}
      {pausing && <PauseDialog tenancyId={account.tenancy_id} onClose={() => setPausing(false)} />}
    </div>
  );
}

/** Mounted only while open; a failed save keeps the note. */
function PauseDialog({ tenancyId, onClose }: { tenancyId: string; onClose: () => void }) {
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState<string | undefined>();
  const save = useSavePause(tenancyId);
  const toast = useToast();
  const server = fieldErrors(save.error).note;
  return (
    <Dialog open title="Pause rent reminders?" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const next = note.trim().length > MAX_PAUSE_NOTE ? `Enter up to ${MAX_PAUSE_NOTE} characters` : undefined;
          setProblem(next);
          if (!next)
            save.mutate(
              { paused: true, note: note.trim() },
              {
                onSuccess: () => {
                  toast.show("Reminders paused");
                  onClose();
                },
              },
            );
        }}
      >
        <p className="text-sm text-body">The tenants of this tenancy get no rent reminders until you resume them. You get no late rent alerts for it either.</p>
        <TextArea label="Note (optional)" name="note" value={note} onChange={setNote} maxLength={MAX_PAUSE_NOTE} rows={3} hint="Only the managing side sees this note" error={problem ?? server} />
        <FormError error={server ? null : save.error} fallback="Could not pause the reminders" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" disabled={save.isPending} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={save.isPending}>
            Pause reminders
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
```

Diff for `frontend/src/pages/rent/RentPage.tsx`:

```diff
diff --git a/frontend/src/pages/rent/RentPage.tsx b/frontend/src/pages/rent/RentPage.tsx
index 7aca8cb..02e1e51 100644
--- a/frontend/src/pages/rent/RentPage.tsx
+++ b/frontend/src/pages/rent/RentPage.tsx
@@ -11,6 +11,7 @@ import { Forbidden } from "../Forbidden";
 import { AdjustmentDialog, PaymentDialog, ReverseDialog } from "./EntryDialogs";
 import { AMOUNT_MESSAGE, KIND_LABELS, MAX_AMOUNT_PENCE, METHOD_LABELS, STATUS, isCredit } from "./labels";
 import { RENT_KEY, rentKey, useRentAccount, useRentEntries, type RentAccount, type RentEntry } from "./queries";
+import { ReminderPause } from "./ReminderPause";
 
 export function RentPage() {
   const { tenancyId = "" } = useParams();
@@ -70,6 +71,7 @@ function RentPageBody({ tenancyId }: { tenancyId: string }) {
               )}
             </div>
           )}
+          <ReminderPause account={a} />
         </Card>
       )}
       {a.tracked && <Ledger tenancyId={tenancyId} />}
```

- [ ] **Step 4: Run the gate**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
cd frontend
npm run lint && npm run typecheck && npm test
```

Expected: lint and typecheck clean; 57 files, 545 tests pass.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/rent/ReminderPause.tsx frontend/src/pages/rent/RentPage.tsx frontend/src/pages/rent/rent-pause.test.tsx
git commit -m "feat(rent): pause and resume reminders for one tenancy" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```
