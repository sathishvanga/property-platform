# Messages and Notifications (Sub-project 7a) Part 03: Frontend

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-17-messages-00-overview.md` first: its Global Constraints, owner decisions, plan-writer notes and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-17-messages-notifications-design.md` (binding).

### Task F-1: Notification bell, notification centre and notification settings on the profile

The header gains a bell with the unread count (refreshed every minute; no push in 7a), `/notifications` lists entries newest first with an unread filter and "Mark all as read", and opening one marks it read and follows its link. The profile gains "Notifications" (email on or off per category; in-app is always on) and "Recent emails" (the person's own delivery status). Default MSW handlers answer the bell and settings requests on every screen. The role fixtures gain the `messages.*` permissions. `/agreements` is the real agreements page now, so opening an agreement entry as a tenant lands on "Your agreement".

**Files:**

- Modify: `frontend/src/layout/AppLayout.tsx`
- Modify: `frontend/src/layout/Icon.tsx`
- Modify: `frontend/src/pages/Profile.tsx`
- Create: `frontend/src/pages/notifications/NotificationBell.tsx`
- Create: `frontend/src/pages/notifications/NotificationSettings.tsx`
- Create: `frontend/src/pages/notifications/NotificationsPage.tsx`
- Create: `frontend/src/pages/notifications/labels.ts`
- Create: `frontend/src/pages/notifications/notifications.test.tsx`
- Create: `frontend/src/pages/notifications/queries.ts`
- Modify: `frontend/src/routes.tsx`
- Modify: `frontend/src/test/fixtures.ts`
- Modify: `frontend/src/test/handlers.ts`

**Interfaces:**

- `src/pages/notifications/queries.ts`: `NOTIFICATIONS_KEY`, `SUMMARY_KEY`, `PREFERENCES_KEY`, `DELIVERIES_KEY`, `useNotificationSummary()`; types `NotificationItem`, `Delivery`.
- `src/pages/notifications/labels.ts`: `CATEGORIES`, `typeLabel(type)`, `deliveryLabel(status)`.
- Components: `NotificationBell`, `NotificationsPage` (route `/notifications`), `NotificationSettings` (on `/profile`).

- [ ] **Step 1: Write the tests**

New file `frontend/src/pages/notifications/notifications.test.tsx`:

````tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { components } from "@/api/schema";
import { AppRoutes } from "@/routes";
import { meFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

type NotificationOut = components["schemas"]["NotificationOut"];

function entry(overrides: Partial<NotificationOut> = {}): NotificationOut {
  return {
    id: "n-1",
    type: "message.received",
    category: "messages",
    target_type: "conversation",
    target_id: "c-1",
    title: "New message about 24 Riverside Apartments, London E14 2AB: Boiler access",
    link: "/messages/c-1",
    read_at: null,
    created_at: "2027-01-14T10:30:00Z",
    ...overrides,
  };
}

const ENTRIES = [
  entry(),
  entry({
    id: "n-2",
    type: "agreement.released",
    category: "agreements",
    target_type: "agreement",
    target_id: "ag-1",
    title: "Your agreement for 24 Riverside Apartments, London E14 2AB is ready to sign",
    link: "/agreements",
    read_at: "2027-01-13T09:00:00Z",
    created_at: "2027-01-13T08:00:00Z",
  }),
  entry({ id: "n-3", title: "This item is no longer available", link: null, created_at: "2027-01-12T08:00:00Z" }),
];

function signIn(unread = 2) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant"))),
    http.get("*/api/v1/notifications/summary", () => HttpResponse.json({ unread, unread_messages: 1 })),
  );
}

test("the header bell shows the unread count and opens the notification centre", async () => {
  signIn();
  server.use(http.get("*/api/v1/notifications", () => HttpResponse.json({ items: ENTRIES, next_cursor: null })));
  renderWithProviders(<AppRoutes />, { route: "/home" });
  await userEvent.click(await screen.findByRole("link", { name: "Notifications, 2 unread" }));
  expect(await screen.findByRole("heading", { level: 1, name: "Notifications" })).toBeInTheDocument();
  const first = screen.getByRole("button", { name: /Boiler access/ });
  expect(within(first).getByText("New message · 14 Jan 2027, 10:30 · Unread")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /ready to sign/ })).toHaveTextContent("Agreement ready to sign");
  // A target that is gone has no link and stays a plain entry.
  expect(screen.getByRole("button", { name: /no longer available/ })).toBeEnabled();
});

test("opening an entry marks it read and follows its link", async () => {
  signIn();
  const read: string[] = [];
  server.use(
    http.get("*/api/v1/notifications", () =>
      HttpResponse.json({ items: [{ ...ENTRIES[1], read_at: null }], next_cursor: null }),
    ),
    http.post("*/api/v1/notifications/:id/read", ({ params }) => {
      read.push(String(params.id));
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/notifications" });
  await userEvent.click(await screen.findByRole("button", { name: /ready to sign/ }));
  await vi.waitFor(() => expect(read).toEqual(["n-2"]));
  expect(await screen.findByRole("heading", { level: 1, name: "Your agreement" })).toBeInTheDocument();
});

test("unread filter and mark all as read", async () => {
  signIn();
  const asked: string[] = [];
  let markedAll = false;
  server.use(
    http.get("*/api/v1/notifications", ({ request }) => {
      asked.push(new URL(request.url).searchParams.get("unread") ?? "");
      return HttpResponse.json({ items: [ENTRIES[0]], next_cursor: null });
    }),
    http.post("*/api/v1/notifications/read-all", () => {
      markedAll = true;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/notifications" });
  await screen.findByRole("button", { name: /Boiler access/ });
  await userEvent.selectOptions(screen.getByLabelText("Show"), "unread");
  await vi.waitFor(() => expect(asked).toContain("true"));
  await userEvent.click(screen.getByRole("button", { name: "Mark all as read" }));
  expect(await screen.findByRole("status")).toHaveTextContent("All notifications marked as read");
  expect(markedAll).toBe(true);
});

test("an empty centre says so", async () => {
  signIn(0);
  server.use(http.get("*/api/v1/notifications", () => HttpResponse.json({ items: [], next_cursor: null })));
  renderWithProviders(<AppRoutes />, { route: "/notifications" });
  expect(await screen.findByText("No notifications yet")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Notifications" })).toBeInTheDocument();
});

test("profile notification settings switch emails per category and list recent emails", async () => {
  signIn();
  let saved: unknown = null;
  server.use(
    http.get("*/api/v1/me/notification-preferences", () =>
      HttpResponse.json({
        categories: [
          { category: "agreements", email_enabled: true },
          { category: "messages", email_enabled: true },
        ],
      }),
    ),
    http.put("*/api/v1/me/notification-preferences", async ({ request }) => {
      saved = await request.json();
      return HttpResponse.json({
        categories: [
          { category: "agreements", email_enabled: true },
          { category: "messages", email_enabled: false },
        ],
      });
    }),
    http.get("*/api/v1/me/notification-deliveries", () =>
      HttpResponse.json({
        items: [
          { id: "d-1", type: "message.received", channel: "email", status: "suppressed", created_at: "2027-01-14T10:30:00Z" },
          { id: "d-2", type: "agreement.released", channel: "email", status: "sent", created_at: "2027-01-13T08:00:00Z" },
        ],
        next_cursor: null,
      }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  const messages = await screen.findByRole("checkbox", { name: "Email me about messages" });
  expect(messages).toBeChecked();
  expect(screen.getByRole("checkbox", { name: "Email me about agreements" })).toBeChecked();
  await userEvent.click(messages);
  expect(saved).toEqual({ categories: [{ category: "messages", email_enabled: false }] });
  expect(await screen.findByRole("status")).toHaveTextContent("Notification settings saved");
  expect(screen.getByRole("checkbox", { name: "Email me about messages" })).not.toBeChecked();
  const recent = screen.getByRole("region", { name: "Recent emails" });
  expect(within(recent).getByText("Email off")).toBeInTheDocument();
  expect(within(recent).getByText("Emailed")).toBeInTheDocument();
  expect(within(recent).getByText("Agreement ready to sign")).toBeInTheDocument();
});
````

Diff for `frontend/src/test/fixtures.ts`:

````diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index 382463b..f278bb3 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -8,7 +8,7 @@ const AGENCY_PERMS = [
   "agreements.manage", "agreements.view",
   "applications.decide", "applications.review", "applications.view", "listings.manage", "people.view",
   "profile.view", "properties.manage", "properties.view", "staff.view", "tenancies.manage", "tenancies.view",
-  "viewings.manage", "viewings.view",
+  "viewings.manage", "viewings.view", "messages.manage", "messages.use",
 ];
 
 const ADMIN_PERMS = [...AGENCY_PERMS, "audit.view", "personal_data.erase", "staff.invite", "staff.remove"].sort();
@@ -23,10 +23,10 @@ const PERMS: Record<Role, string[]> = {
   landlord: [
     "agreements.approve", "agreements.sign", "agreements.view",
     "applications.decide", "applications.view", "listings.manage_own", "profile.view", "properties.manage_own",
-    "properties.set_approval", "properties.view", "tenancies.view", "viewings.view",
+    "properties.set_approval", "properties.view", "tenancies.view", "viewings.view", "messages.use",
   ],
-  tenant: ["agreements.sign", "agreements.view", "profile.view", "tenancies.view"],
-  applicant: ["agreements.sign", "agreements.view", "applications.apply", "applications.view", "profile.view", "viewings.request", "viewings.view"],
+  tenant: ["agreements.sign", "agreements.view", "profile.view", "tenancies.view", "messages.use"],
+  applicant: ["agreements.sign", "agreements.view", "applications.apply", "applications.view", "profile.view", "viewings.request", "viewings.view", "messages.use"],
 };
 
 export function meFixture(role: Role, overrides: Partial<Me> = {}): Me {
````

Diff for `frontend/src/test/handlers.ts`:

````diff
diff --git a/frontend/src/test/handlers.ts b/frontend/src/test/handlers.ts
index c11497e..0eb89f9 100644
--- a/frontend/src/test/handlers.ts
+++ b/frontend/src/test/handlers.ts
@@ -27,6 +27,17 @@ export const handlers = [
   http.get("*/api/v1/tenancies/:tenancyId/agreement", () =>
     HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }),
   ),
+  // Notifications (7a): the header bell asks on every signed-in screen, the profile page shows the settings.
+  http.get("*/api/v1/notifications/summary", () => HttpResponse.json({ unread: 0, unread_messages: 0 })),
+  http.get("*/api/v1/me/notification-preferences", () =>
+    HttpResponse.json({
+      categories: [
+        { category: "agreements", email_enabled: true },
+        { category: "messages", email_enabled: true },
+      ],
+    }),
+  ),
+  http.get("*/api/v1/me/notification-deliveries", () => HttpResponse.json({ items: [], next_cursor: null })),
   // S-F3: landlords' property pages ask who can access the property; 404 means the card stays hidden.
   http.get("*/api/v1/properties/:propertyId/access", () =>
     HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }),
````

- [ ] **Step 2: Run them and see them fail**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && cd frontend && npx vitest run src/pages/notifications
```

Expected: the notifications tests fail: no bell link and no `/notifications` route.

- [ ] **Step 3: Implement**

Diff for `frontend/src/layout/AppLayout.tsx`:

````diff
diff --git a/frontend/src/layout/AppLayout.tsx b/frontend/src/layout/AppLayout.tsx
index 41b939d..23a926a 100644
--- a/frontend/src/layout/AppLayout.tsx
+++ b/frontend/src/layout/AppLayout.tsx
@@ -1,5 +1,6 @@
 import { NavLink, Outlet } from "react-router-dom";
 import { useAuth } from "@/auth/AuthProvider";
+import { NotificationBell } from "@/pages/notifications/NotificationBell";
 import { ViewingsBadge } from "@/pages/viewings/ViewingsBadge";
 import { Icon } from "./Icon";
 import { MOBILE_TABS, ROLE_LABELS, SIDEBAR, initials, roleGroup } from "./nav";
@@ -37,9 +38,12 @@ export function AppLayout() {
       <div className="flex min-h-screen flex-1 flex-col">
         <header className="flex items-center justify-between px-5 pb-2 pt-6 md:px-8">
           <p className="truncate text-sm font-semibold text-body">{activeMembership?.agency_name}</p>
-          <NavLink to="/profile" aria-label="Profile" className="flex h-10 w-10 items-center justify-center rounded-full bg-primary text-sm font-bold text-white">
-            {initials(me?.user.full_name ?? "")}
-          </NavLink>
+          <div className="flex items-center gap-2">
+            <NotificationBell />
+            <NavLink to="/profile" aria-label="Profile" className="flex h-10 w-10 items-center justify-center rounded-full bg-primary text-sm font-bold text-white">
+              {initials(me?.user.full_name ?? "")}
+            </NavLink>
+          </div>
         </header>
         <main className="mx-auto w-full max-w-5xl flex-1 px-5 pb-28 md:px-8 md:pb-10">
           <Outlet />
````

Diff for `frontend/src/layout/Icon.tsx`:

````diff
diff --git a/frontend/src/layout/Icon.tsx b/frontend/src/layout/Icon.tsx
index f7eb434..d65f866 100644
--- a/frontend/src/layout/Icon.tsx
+++ b/frontend/src/layout/Icon.tsx
@@ -15,6 +15,7 @@ const PATHS = {
   chevronRight: "M9 18l6-6-6-6",
   search: "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16M21 21l-4.3-4.3",
   shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z",
+  bell: "M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0",
   photo: "M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1M3 16l5-5 4 4 3-3 6 6M15.5 9.5h.01",
 } as const;
 
````

Diff for `frontend/src/pages/Profile.tsx`:

````diff
diff --git a/frontend/src/pages/Profile.tsx b/frontend/src/pages/Profile.tsx
index b284030..8c7d21f 100644
--- a/frontend/src/pages/Profile.tsx
+++ b/frontend/src/pages/Profile.tsx
@@ -5,6 +5,7 @@ import { useAuth } from "@/auth/AuthProvider";
 import { externalRedirect } from "@/auth/externalRedirect";
 import { isOwnWorkspace, membershipTitle, ownWorkspaceMembership } from "@/auth/workspace";
 import { ROLE_LABELS } from "@/layout/nav";
+import { NotificationSettings } from "@/pages/notifications/NotificationSettings";
 import { Button, Card, KeyValue, ListRow, useToast } from "@/ui";
 
 export function Profile() {
@@ -45,6 +46,7 @@ export function Profile() {
           ]}
         />
       </Card>
+      <NotificationSettings />
       {others.length > 0 && (
         <Card title="Switch role">
           {others.map((m) => (
````

New file `frontend/src/pages/notifications/NotificationBell.tsx`:

````tsx
import { NavLink } from "react-router-dom";
import { Icon } from "@/layout/Icon";
import { useNotificationSummary } from "./queries";

/** Header bell with the unread count (spec 7a, section 8). */
export function NotificationBell() {
  const summary = useNotificationSummary();
  const unread = summary.data?.unread ?? 0;
  return (
    <NavLink
      to="/notifications"
      aria-label={unread > 0 ? `Notifications, ${unread} unread` : "Notifications"}
      className="relative flex h-10 w-10 items-center justify-center rounded-full border border-line bg-white text-navy hover:bg-surface"
    >
      <Icon name="bell" />
      {unread > 0 && (
        <span aria-hidden className="absolute -right-1 -top-1 min-w-5 rounded-full bg-primary px-1.5 text-center text-[11px] font-bold leading-5 text-white">
          {unread > 99 ? "99+" : unread}
        </span>
      )}
    </NavLink>
  );
}
````

New file `frontend/src/pages/notifications/NotificationSettings.tsx`:

````tsx
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { formatDateTime } from "@/lib/format";
import { Card, CheckboxField, Spinner, useToast } from "@/ui";
import { CATEGORIES, deliveryLabel, typeLabel } from "./labels";
import { DELIVERIES_KEY, PREFERENCES_KEY } from "./queries";

/** Email preferences per category and the person's recent emails (spec D9 to D11). One setting applies
 * in every workspace the person belongs to. In-app notifications are always on. */
export function NotificationSettings() {
  const toast = useToast();
  const queryClient = useQueryClient();
  const prefs = useQuery({
    queryKey: PREFERENCES_KEY,
    queryFn: async () => unwrap(await api.GET("/api/v1/me/notification-preferences")),
  });
  const deliveries = useQuery({
    queryKey: DELIVERIES_KEY,
    queryFn: async () => unwrap(await api.GET("/api/v1/me/notification-deliveries", { params: { query: { limit: 10 } } })),
  });
  const save = useMutation({
    mutationFn: async (change: { category: string; email_enabled: boolean }) =>
      unwrap(await api.PUT("/api/v1/me/notification-preferences", { body: { categories: [change] } })),
    onSuccess: (data) => {
      queryClient.setQueryData(PREFERENCES_KEY, data);
      toast.show("Notification settings saved");
    },
    onError: (e) => toast.show(errorText(e, "Could not save your notification settings"), "error"),
  });
  const enabled = (key: string) => prefs.data?.categories.find((c) => c.category === key)?.email_enabled ?? true;

  return (
    <>
      <Card title="Notifications">
        <p className="mb-2 text-sm text-body">You always see notifications in the app. Choose which ones also come by email.</p>
        {prefs.isPending ? (
          <Spinner />
        ) : prefs.error ? (
          <p className="text-sm text-body">{errorText(prefs.error, "Couldn't load your notification settings.")}</p>
        ) : (
          CATEGORIES.map((c) => (
            <CheckboxField
              key={c.key}
              name={`email-${c.key}`}
              label={`Email me about ${c.label.toLowerCase()}`}
              hint={c.hint}
              checked={enabled(c.key)}
              onChange={(value) => save.mutate({ category: c.key, email_enabled: value })}
            />
          ))
        )}
      </Card>
      <Card title="Recent emails">
        {deliveries.isPending ? (
          <Spinner />
        ) : deliveries.error ? (
          <p className="text-sm text-body">{errorText(deliveries.error, "Couldn't load your recent emails.")}</p>
        ) : deliveries.data.items.length === 0 ? (
          <p className="text-sm text-body">No emails in the last 90 days.</p>
        ) : (
          <ul className="divide-y divide-surface">
            {deliveries.data.items.map((d) => (
              <li key={d.id} className="flex items-center justify-between gap-3 py-2 text-sm">
                <span className="min-w-0">
                  <span className="block font-semibold text-navy">{typeLabel(d.type)}</span>
                  <span className="block text-xs text-body">{formatDateTime(d.created_at)}</span>
                </span>
                <span className="shrink-0 text-xs font-semibold text-body">{deliveryLabel(d.status)}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}
````

New file `frontend/src/pages/notifications/NotificationsPage.tsx`:

````tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { formatDateTime } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, EmptyState, PageHeader, SelectField, Spinner, useToast } from "@/ui";
import { typeLabel } from "./labels";
import { NOTIFICATIONS_KEY, type NotificationItem } from "./queries";

const FILTERS = [
  { value: "", label: "All notifications" },
  { value: "unread", label: "Unread only" },
];

/** The notification centre (spec 7a, section 8): newest first, opening one marks it read. */
export function NotificationsPage() {
  const [params, setParams] = useSearchParams();
  const unread = params.get("filter") === "unread";
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();
  const list = useCursorList<NotificationItem>([...NOTIFICATIONS_KEY, { unread }], async (cursor) =>
    unwrap(await api.GET("/api/v1/notifications", { params: { query: { unread, cursor: cursor ?? undefined, limit: 25 } } })),
  );
  const refresh = () => queryClient.invalidateQueries({ queryKey: NOTIFICATIONS_KEY });
  const markOne = useMutation({
    mutationFn: async (id: string) =>
      unwrap(await api.POST("/api/v1/notifications/{notification_id}/read", { params: { path: { notification_id: id } } })),
    onSettled: refresh,
  });
  const markAll = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/notifications/read-all")),
    onSuccess: () => toast.show("All notifications marked as read"),
    onError: (e) => toast.show(errorText(e, "Could not mark notifications as read"), "error"),
    onSettled: refresh,
  });
  const open = (n: NotificationItem) => {
    if (!n.read_at) markOne.mutate(n.id);
    if (n.link) navigate(n.link);
  };
  const setFilter = (value: string) => setParams(value ? { filter: value } : {}, { replace: true });

  return (
    <div className="space-y-4">
      <PageHeader
        title="Notifications"
        actions={
          <Button variant="secondary" loading={markAll.isPending} onClick={() => markAll.mutate()}>
            Mark all as read
          </Button>
        }
      />
      <div className="md:w-1/2">
        <SelectField label="Show" name="filter" value={unread ? "unread" : ""} onChange={setFilter} options={FILTERS} />
      </div>
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <EmptyState title="Couldn't load notifications" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState title={unread ? "Nothing unread" : "No notifications yet"} text="Agreement steps and new messages appear here." />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((n) => (
              <li key={n.id}>
                <button
                  type="button"
                  onClick={() => open(n)}
                  disabled={!n.link && Boolean(n.read_at)}
                  className="flex w-full items-start gap-3 px-1 py-3 text-left hover:bg-surface disabled:hover:bg-transparent"
                >
                  <span aria-hidden className={`mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full ${n.read_at ? "bg-transparent" : "bg-primary"}`} />
                  <span className="min-w-0 flex-1">
                    <span className={`block text-sm text-navy ${n.read_at ? "" : "font-semibold"}`}>{n.title}</span>
                    <span className="block text-xs text-body">
                      {typeLabel(n.type)} · {formatDateTime(n.created_at)}
                      {n.read_at ? "" : " · Unread"}
                    </span>
                  </span>
                </button>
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

New file `frontend/src/pages/notifications/labels.ts`:

````ts
import type { Delivery } from "./queries";

/** Notification categories a person can switch email off for (spec D9), in display order. */
export const CATEGORIES = [
  { key: "agreements", label: "Agreements", hint: "Approvals, documents to sign, corrections and completed agreements" },
  { key: "messages", label: "Messages", hint: "New messages about your properties and tenancies" },
] as const;

const TYPE_LABELS: Record<string, string> = {
  "agreement.approval_needed": "Agreement approval",
  "agreement.released": "Agreement ready to sign",
  "agreement.signed_received": "Signed copies to review",
  "agreement.correction_requested": "Agreement correction",
  "agreement.completed": "Agreement complete",
  "message.received": "New message",
};

export function typeLabel(type: string): string {
  return TYPE_LABELS[type] ?? "Notification";
}

const STATUS_LABELS: Record<Delivery["status"], string> = {
  sent: "Emailed",
  failed: "Email failed",
  skipped: "Not emailed",
  suppressed: "Email off",
};

export function deliveryLabel(status: Delivery["status"]): string {
  return STATUS_LABELS[status];
}
````

New file `frontend/src/pages/notifications/queries.ts`:

````ts
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import type { components } from "@/api/schema";

export type NotificationItem = components["schemas"]["NotificationOut"];
export type Delivery = components["schemas"]["DeliveryOut"];

export const NOTIFICATIONS_KEY = ["notifications"] as const;
export const SUMMARY_KEY = ["notifications", "summary"] as const;
export const PREFERENCES_KEY = ["me", "notification-preferences"] as const;
export const DELIVERIES_KEY = ["me", "notification-deliveries"] as const;

/** Unread counts for the header bell and the Messages menu badge (spec 7a, section 8). Refreshed every
 * minute while the app is open; there is no push in 7a. */
export function useNotificationSummary() {
  return useQuery({
    queryKey: SUMMARY_KEY,
    queryFn: async () => unwrap(await api.GET("/api/v1/notifications/summary")),
    refetchInterval: 60_000,
  });
}
````

Diff for `frontend/src/routes.tsx`:

````diff
diff --git a/frontend/src/routes.tsx b/frontend/src/routes.tsx
index ffcfcab..dac2d70 100644
--- a/frontend/src/routes.tsx
+++ b/frontend/src/routes.tsx
@@ -15,6 +15,7 @@ import { OperatorLayout } from "@/pages/operator/OperatorLayout";
 import { OperatorListing } from "@/pages/operator/OperatorListing";
 import { ReportsQueue } from "@/pages/operator/ReportsQueue";
 import { NotFound } from "@/pages/NotFound";
+import { NotificationsPage } from "@/pages/notifications/NotificationsPage";
 import { Profile } from "@/pages/Profile";
 import { ListingEditor } from "@/pages/listings/ListingEditor";
 import { ListingsList } from "@/pages/listings/ListingsList";
@@ -98,6 +99,7 @@ function MainRoutes() {
       <Route element={<AppLayout />}>
         <Route path="/home" element={<Home />} />
         <Route path="/profile" element={<Profile />} />
+        <Route path="/notifications" element={<NotificationsPage />} />
         <Route path="/team" element={<Team />} />
         <Route path="/properties" element={<PropertiesList />} />
         <Route path="/properties/new" element={<PropertyNew />} />
````

- [ ] **Step 4: Run the tests and the gate**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && cd frontend && npm run lint && npm run typecheck && npm test
```

Expected: clean lint and type-check; every test passes.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/layout/AppLayout.tsx frontend/src/layout/Icon.tsx frontend/src/pages/Profile.tsx frontend/src/pages/notifications/NotificationBell.tsx frontend/src/pages/notifications/NotificationSettings.tsx frontend/src/pages/notifications/NotificationsPage.tsx frontend/src/pages/notifications/labels.ts frontend/src/pages/notifications/notifications.test.tsx frontend/src/pages/notifications/queries.ts frontend/src/routes.tsx frontend/src/test/fixtures.ts frontend/src/test/handlers.ts
git commit -m "feat(frontend): notification bell, notification centre and notification settings on the profile" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task F-2: Messages list, conversation thread with attachments and delivery lines, new conversation dialog

`/messages` replaces the coming-soon page: conversations most recent first with unread badges, an unread filter and "New conversation" for whoever may start one (managing side either kind; tenants their tenancy; landlords their property; applicants only reply, plan-writer note 9). `/messages/:conversationId` reads oldest to newest with "Load earlier messages", marks the conversation read once shown, shows attachments by scan state with downloads for clean files, the "Delivery" lines for the managing side, and either the composer (with "Attach files": up to 5 PDF, JPEG or PNG files of 10 MB, checked in the browser and uploaded through presign, the existing `s3Upload` helper and confirm) or "This conversation is closed".

**Files:**

- Modify: `frontend/src/layout/nav.ts`
- Create: `frontend/src/pages/messages/Composer.tsx`
- Create: `frontend/src/pages/messages/ConversationPage.tsx`
- Create: `frontend/src/pages/messages/MessageItem.tsx`
- Create: `frontend/src/pages/messages/MessagesList.tsx`
- Create: `frontend/src/pages/messages/NewConversationDialog.tsx`
- Create: `frontend/src/pages/messages/labels.ts`
- Create: `frontend/src/pages/messages/messages.test.tsx`
- Create: `frontend/src/pages/messages/queries.ts`
- Modify: `frontend/src/routes.tsx`
- Modify: `frontend/src/test/fixtures.ts`

**Interfaces:**

- `src/pages/messages/queries.ts`: types `ConversationItem`, `Conversation`, `Message`, `Attachment`, `DeliveryLine`, `ConversationKind`; `CONVERSATIONS_KEY`, `conversationKey(id)`, `messagesKey(id)`, `useConversation(id)`, `useRefreshMessages()`.
- `src/pages/messages/labels.ts`: `ACCEPTED_TYPES`, `MAX_FILE_BYTES`, `MAX_FILES`, `MAX_SUBJECT`, `MAX_BODY`, `deliveryText(line)`, `attachmentState(a)`, `fileProblem(file)`, `sizeText(bytes)`.
- `src/pages/messages/NewConversationDialog.tsx`: `Preset`, `startableKinds(role, can)`, `canStartConversations(role, can)`, `NewConversationDialog({ onClose, preset? })`.
- `src/pages/messages/MessagesList.tsx`: `conversationLines(c)`, `UnreadBadge({ count })`, `MessagesList`. Also `ConversationPage`, `MessageItem`, `Composer`.
- `src/test/fixtures.ts`: `conversationItemFixture`, `conversationFixture`, `messageFixture`.

- [ ] **Step 1: Write the tests**

New file `frontend/src/pages/messages/messages.test.tsx`:

````tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { components } from "@/api/schema";
import { externalRedirect } from "@/auth/externalRedirect";
import { s3Upload } from "@/pages/listings/upload";
import { AppRoutes } from "@/routes";
import {
  TENANCY_LIST,
  conversationFixture,
  conversationItemFixture,
  meFixture,
  messageFixture,
  type Role,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

type Schemas = components["schemas"];
function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

function thread(c: Schemas["ConversationOut"], pages: Record<string, Schemas["MessageOut"][]>, next: Record<string, string | null> = {}) {
  const reads: string[] = [];
  server.use(
    http.get("*/api/v1/conversations/:id", () => HttpResponse.json(c)),
    http.get("*/api/v1/conversations/:id/messages", ({ request }) => {
      const before = new URL(request.url).searchParams.get("before") ?? "";
      return HttpResponse.json({ items: pages[before] ?? [], next_cursor: next[before] ?? null });
    }),
    http.post("*/api/v1/conversations/:id/read", ({ params }) => {
      reads.push(String(params.id));
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return reads;
}

test("the list shows conversations with unread counts and filters to unread", async () => {
  signIn("tenant");
  const asked: string[] = [];
  server.use(
    http.get("*/api/v1/conversations", ({ request }) => {
      asked.push(new URL(request.url).searchParams.get("unread") ?? "");
      return HttpResponse.json({
        items: [conversationItemFixture(), conversationItemFixture({ id: "c-keys", subject: "Keys", unread_count: 0, writable: false, last_sender_role: "Agent" })],
        next_cursor: null,
      });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/messages" });
  const boiler = await screen.findByRole("link", { name: /Boiler access/ });
  expect(within(boiler).getByText("2 unread")).toBeInTheDocument();
  expect(within(boiler).getByText("Tenant · 14 Jan 2027, 10:30")).toBeInTheDocument();
  expect(within(screen.getByRole("link", { name: /Keys/ })).getByText("Agent · 14 Jan 2027, 10:30 · Closed")).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("Show"), "unread");
  await vi.waitFor(() => expect(asked).toContain("true"));
});

test("a tenant starts a conversation about their tenancy", async () => {
  signIn("tenant");
  let sent: unknown = null;
  thread(conversationFixture({ id: "c-new" }), { "": [messageFixture({ id: "m-new", sender: { name: "Emma Carter", role_label: "Tenant", is_me: true } })] });
  server.use(
    http.get("*/api/v1/conversations", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.post("*/api/v1/conversations", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(conversationFixture({ id: "c-new" }), { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/messages" });
  expect(await screen.findByText("No conversations yet")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "New conversation" }));
  const dialog = await screen.findByRole("dialog", { name: "New conversation" });
  expect(within(dialog).queryByLabelText("About")).toBeNull();
  expect(await within(dialog).findByLabelText("Tenancy")).toHaveDisplayValue("24 Riverside Apartments, London E14 2AB");
  await userEvent.type(within(dialog).getByLabelText("Subject"), "Boiler access");
  await userEvent.type(within(dialog).getByLabelText("Message"), "Can someone look at the boiler?");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send" }));
  expect(await screen.findByRole("heading", { level: 1, name: "Boiler access" })).toBeInTheDocument();
  expect(sent).toEqual({
    kind: "tenancy",
    tenancy_id: "t-riverside",
    property_id: null,
    subject: "Boiler access",
    body: "Can someone look at the boiler?",
  });
});

test("the managing side chooses the kind; validation errors show on the fields", async () => {
  signIn("agency_staff");
  server.use(
    http.get("*/api/v1/conversations", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/properties", () =>
      HttpResponse.json({ items: [{ id: "p-alder", address_line1: "15 Alder Court", town: "London", postcode: "E14 9XY" }], next_cursor: null }),
    ),
    http.post("*/api/v1/conversations", () =>
      HttpResponse.json(
        { type: "validation-error", title: "Invalid request", status: 422, errors: [{ loc: ["body", "subject"], msg: "Enter a subject of up to 120 characters" }] },
        { status: 422 },
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/messages" });
  await userEvent.click(await screen.findByRole("button", { name: "New conversation" }));
  const dialog = await screen.findByRole("dialog", { name: "New conversation" });
  await userEvent.selectOptions(within(dialog).getByLabelText("About"), "property");
  expect(await within(dialog).findByLabelText("Property")).toHaveDisplayValue("15 Alder Court, London E14 9XY");
  expect(within(dialog).getByText(/landlords of this property/)).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText("Message"), "Roof");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send" }));
  expect(await within(dialog).findByText("Enter a subject of up to 120 characters")).toBeInTheDocument();
});

test("applicants have no New conversation button", async () => {
  signIn("applicant");
  server.use(http.get("*/api/v1/conversations", () => HttpResponse.json({ items: [], next_cursor: null })));
  renderWithProviders(<AppRoutes />, { route: "/messages" });
  expect(await screen.findByText("No conversations yet")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "New conversation" })).toBeNull();
});

test("the thread reads oldest to newest, loads earlier messages and is marked read", async () => {
  signIn("tenant");
  const reads = thread(
    conversationFixture(),
    {
      "": [
        messageFixture({ id: "m-3", body: "Thursday then", sender: { name: "Emma Carter", role_label: "Tenant", is_me: true }, created_at: "2027-01-14T12:00:00Z" }),
        messageFixture({ id: "m-2", body: "We can come on Thursday", sender: { name: "Priya Shah", role_label: "Agent", is_me: false }, created_at: "2027-01-14T11:00:00Z" }),
      ],
      "cur-1": [messageFixture({ id: "m-1", body: "", blanked: true, sender: { name: "Erased person", role_label: "Tenant", is_me: false } })],
    },
    { "": "cur-1" },
  );
  renderWithProviders(<AppRoutes />, { route: "/messages/c-boiler" });
  expect(await screen.findByRole("heading", { level: 1, name: "Boiler access" })).toBeInTheDocument();
  expect(screen.getByText("24 Riverside Apartments, London E14 2AB · Tenants of this tenancy and the agency")).toBeInTheDocument();
  const list = await screen.findByRole("list", { name: "Messages" });
  expect(within(list).getAllByRole("listitem").map((li) => li.getAttribute("aria-label"))).toEqual(["Priya Shah, Agent", "Emma Carter, Tenant"]);
  await vi.waitFor(() => expect(reads).toEqual(["c-boiler"]));
  await userEvent.click(screen.getByRole("button", { name: "Load earlier messages" }));
  expect(await screen.findByText("This message was removed under the retention policy.")).toBeInTheDocument();
  expect(within(list).getAllByRole("listitem")[0]).toHaveAccessibleName("Erased person, Tenant");
  expect(screen.queryByRole("button", { name: "Delivery" })).toBeNull();
});

test("attachments show their scan state and clean ones download", async () => {
  signIn("tenant");
  const go = vi.spyOn(externalRedirect, "go").mockImplementation(() => {});
  thread(conversationFixture(), {
    "": [
      messageFixture({
        attachments: [
          { id: "a-clean", display_filename: "invoice.pdf", content_type: "application/pdf", size_bytes: 52_000, scan_status: "clean" },
          { id: "a-pending", display_filename: "photo.jpg", content_type: "image/jpeg", size_bytes: 2_000_000, scan_status: "pending" },
          { id: "a-bad", display_filename: "virus.pdf", content_type: "application/pdf", size_bytes: 1000, scan_status: "infected" },
        ],
      }),
    ],
  });
  server.use(
    http.get("*/api/v1/conversations/:id/attachments/:aid/download", () =>
      HttpResponse.json({ url: "https://documents.test/get/invoice", expires_in: 300 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/messages/c-boiler" });
  expect(await screen.findByText("51 KB")).toBeInTheDocument();
  expect(screen.getByText("Checking file")).toBeInTheDocument();
  expect(screen.getByText("This file could not be accepted")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Download photo.jpg" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Download invoice.pdf" }));
  await vi.waitFor(() => expect(go).toHaveBeenCalledWith("https://documents.test/get/invoice"));
});

test("the composer uploads attachments and sends them with the message", async () => {
  signIn("tenant");
  thread(conversationFixture(), { "": [messageFixture()] });
  const post = vi.spyOn(s3Upload, "post").mockImplementation(async (_upload, _file, onProgress) => {
    onProgress(100);
  });
  let sent: unknown = null;
  server.use(
    http.post("*/api/v1/conversations/:id/attachments/presign", () =>
      HttpResponse.json({ attachment_id: "a-new", upload: { url: "https://bucket.test/", fields: { key: "incoming/x" } }, max_bytes: 10485760 }),
    ),
    http.post("*/api/v1/conversations/:id/attachments/:aid/confirm", () =>
      HttpResponse.json({ id: "a-new", display_filename: "leak.png", content_type: "image/png", size_bytes: 3, scan_status: "pending" }),
    ),
    http.post("*/api/v1/conversations/:id/messages", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(messageFixture({ id: "m-2" }), { status: 201 });
    }),
  );
  const user = userEvent.setup({ applyAccept: false });
  renderWithProviders(<AppRoutes />, { route: "/messages/c-boiler" });
  const picker = await screen.findByLabelText("Attach files");
  await user.upload(picker, [
    new File(["png"], "leak.png", { type: "image/png" }),
    new File(["doc"], "notes.docx", { type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document" }),
  ]);
  expect(screen.getByRole("alert")).toHaveTextContent("notes.docx: Attach a PDF, JPEG or PNG file");
  const attached = await screen.findByRole("list", { name: "Attached files" });
  expect(await within(attached).findByText("Checking file")).toBeInTheDocument();
  expect(post).toHaveBeenCalledTimes(1);
  await user.type(screen.getByLabelText("Your message"), "Photo attached");
  await user.click(screen.getByRole("button", { name: "Send" }));
  await vi.waitFor(() => expect(sent).toEqual({ body: "Photo attached", attachment_ids: ["a-new"] }));
  await vi.waitFor(() => expect(screen.queryByRole("list", { name: "Attached files" })).toBeNull());
});

test("a closed conversation has no composer", async () => {
  signIn("tenant");
  thread(conversationFixture({ can_send: false, writable: false, closed_reason: "This conversation is closed because the tenancy has ended" }), { "": [messageFixture()] });
  renderWithProviders(<AppRoutes />, { route: "/messages/c-boiler" });
  const note = await screen.findByRole("note");
  expect(note).toHaveTextContent("This conversation is closed");
  expect(note).toHaveTextContent("This conversation is closed because the tenancy has ended.");
  expect(screen.queryByLabelText("Your message")).toBeNull();
});

test("the managing side sees the delivery lines under a message", async () => {
  signIn("agency_staff");
  thread(conversationFixture(), { "": [messageFixture({ id: "m-1", sender: { name: "Emma Carter", role_label: "Agent", is_me: true } })] });
  server.use(
    http.get("*/api/v1/conversations/:id/messages/:mid/deliveries", () =>
      HttpResponse.json([
        { recipient_role: "Tenant", recipient_name: "Sarah Williams", channel: "email", status: "sent", at: "2027-01-14T10:31:00Z" },
        { recipient_role: "Tenant", recipient_name: "Tom Reid", channel: "email", status: "suppressed", at: "2027-01-14T10:31:00Z" },
      ]),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/messages/c-boiler" });
  await userEvent.click(await screen.findByRole("button", { name: "Delivery" }));
  const lines = await screen.findByRole("list", { name: "Delivery" });
  expect(within(lines).getByText("Tenant, Sarah Williams: emailed")).toBeInTheDocument();
  expect(within(lines).getByText("Tenant, Tom Reid: email off")).toBeInTheDocument();
});

test("a conversation the person cannot see is not found", async () => {
  signIn("landlord");
  server.use(
    http.get("*/api/v1/conversations/:id", () =>
      HttpResponse.json({ type: "not-found", title: "Not found", status: 404, detail: "conversation not found" }, { status: 404 }),
    ),
    http.get("*/api/v1/conversations/:id/messages", () =>
      HttpResponse.json({ type: "not-found", title: "Not found", status: 404, detail: "conversation not found" }, { status: 404 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/messages/c-boiler" });
  expect(await screen.findByText("Conversation not found")).toBeInTheDocument();
});
````

Diff for `frontend/src/test/fixtures.ts`:

````diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index f278bb3..66559b9 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -610,3 +610,43 @@ export function agreementListItem(overrides: Partial<Schemas["AgreementListItem"
     ...overrides,
   };
 }
+
+// ---- Messages (7a) ----
+export function conversationItemFixture(overrides: Partial<Schemas["ConversationListItem"]> = {}): Schemas["ConversationListItem"] {
+  return {
+    id: "c-boiler",
+    kind: "tenancy",
+    subject: "Boiler access",
+    property_id: "p-riverside",
+    tenancy_id: "t-riverside",
+    address: "24 Riverside Apartments, London E14 2AB",
+    last_message_at: "2027-01-14T10:30:00Z",
+    last_sender_role: "Tenant",
+    unread_count: 2,
+    writable: true,
+    ...overrides,
+  };
+}
+
+export function conversationFixture(overrides: Partial<Schemas["ConversationOut"]> = {}): Schemas["ConversationOut"] {
+  return {
+    ...conversationItemFixture(),
+    participants_summary: "Tenants of this tenancy and the agency",
+    can_send: true,
+    closed_reason: null,
+    created_at: "2027-01-10T09:00:00Z",
+    ...overrides,
+  };
+}
+
+export function messageFixture(overrides: Partial<Schemas["MessageOut"]> = {}): Schemas["MessageOut"] {
+  return {
+    id: "m-1",
+    sender: { name: "Sarah Williams", role_label: "Tenant", is_me: false },
+    body: "Can someone look at the boiler?",
+    blanked: false,
+    attachments: [],
+    created_at: "2027-01-14T10:30:00Z",
+    ...overrides,
+  };
+}
````

- [ ] **Step 2: Run them and see them fail**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && cd frontend && npx vitest run src/pages/messages
```

Expected: the messages tests fail: `/messages` still renders the coming-soon page and `/messages/:id` is not found.

- [ ] **Step 3: Implement**

Diff for `frontend/src/layout/nav.ts`:

````diff
diff --git a/frontend/src/layout/nav.ts b/frontend/src/layout/nav.ts
index 56ffa35..27ed784 100644
--- a/frontend/src/layout/nav.ts
+++ b/frontend/src/layout/nav.ts
@@ -137,7 +137,6 @@ export const COMING_SOON_ROUTES = [
   { path: "/finance", title: "Finance" },
   { path: "/inspections", title: "Inspections" },
   { path: "/issues", title: "Issues and complaints" },
-  { path: "/messages", title: "Messages" },
   { path: "/documents", title: "Documents" },
   { path: "/activity", title: "Activity" },
   { path: "/payments", title: "Payments" },
````

New file `frontend/src/pages/messages/Composer.tsx`:

````tsx
import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { api } from "@/api/client";
import { errorText, fieldErrors, unwrap } from "@/api/errors";
import { s3Upload } from "@/pages/listings/upload";
import { Button, FormError, TextArea } from "@/ui";
import { MAX_BODY, MAX_FILES, fileProblem, sizeText } from "./labels";
import type { Attachment } from "./queries";

type Pending = { key: string; name: string; size: number; progress: number; attachment?: Attachment; error?: string };

/** Message box with "Attach files" (spec 7a, section 8): up to 5 PDF, JPEG or PNG files of at most 10 MB,
 * each uploaded and checked before the message is sent. */
export function Composer({ conversationId, onSent }: { conversationId: string; onSent: () => Promise<void> }) {
  const [body, setBody] = useState("");
  const [files, setFiles] = useState<Pending[]>([]);
  const [problems, setProblems] = useState<string[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const update = (key: string, change: Partial<Pending>) =>
    setFiles((current) => current.map((f) => (f.key === key ? { ...f, ...change } : f)));

  const upload = async (file: File, key: string) => {
    try {
      const presigned = unwrap(
        await api.POST("/api/v1/conversations/{conversation_id}/attachments/presign", {
          params: { path: { conversation_id: conversationId } },
          body: { filename: file.name, size_bytes: file.size },
        }),
      );
      await s3Upload.post(presigned.upload, file, (progress) => update(key, { progress }));
      const attachment = unwrap(
        await api.POST("/api/v1/conversations/{conversation_id}/attachments/{attachment_id}/confirm", {
          params: { path: { conversation_id: conversationId, attachment_id: presigned.attachment_id } },
        }),
      );
      update(key, { attachment, progress: 100 });
    } catch (e) {
      const issues = Object.values(fieldErrors(e));
      update(key, { error: issues[0] ?? errorText(e, "The file could not be uploaded") });
    }
  };

  const choose = (list: FileList | null) => {
    const chosen = Array.from(list ?? []);
    const found: string[] = [];
    const room = MAX_FILES - files.length;
    if (chosen.length > room) found.push("You can attach up to 5 files to a message");
    const accepted = chosen.slice(0, Math.max(room, 0)).filter((f) => {
      const problem = fileProblem(f);
      if (problem) found.push(problem);
      return !problem;
    });
    setProblems(found);
    const added = accepted.map((f) => ({ key: `${f.name}-${f.size}-${Math.random()}`, name: f.name, size: f.size, progress: 0 }));
    setFiles((current) => [...current, ...added]);
    accepted.forEach((f, i) => void upload(f, added[i].key));
    if (input.current) input.current.value = "";
  };

  const send = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/conversations/{conversation_id}/messages", {
          params: { path: { conversation_id: conversationId } },
          body: { body, attachment_ids: files.flatMap((f) => (f.attachment ? [f.attachment.id] : [])) },
        }),
      ),
    onSuccess: async () => {
      setBody("");
      setFiles([]);
      setProblems([]);
      await onSent();
    },
  });
  const uploading = files.some((f) => !f.attachment && !f.error);
  const errors = fieldErrors(send.error);

  return (
    <form
      className="space-y-3 rounded-card border border-line bg-white p-4"
      onSubmit={(e) => {
        e.preventDefault();
        send.mutate();
      }}
    >
      <TextArea label="Your message" name="body" value={body} onChange={setBody} maxLength={MAX_BODY} rows={3} error={errors.body} />
      {files.length > 0 && (
        <ul aria-label="Attached files" className="space-y-1 text-sm">
          {files.map((f) => (
            <li key={f.key} className="flex items-center justify-between gap-3 rounded-xl border border-line px-3 py-2">
              <span className="min-w-0">
                <span className="block truncate font-semibold text-navy">{f.name}</span>
                <span className="block text-xs text-body">
                  {f.error ?? (f.attachment ? (f.attachment.scan_status === "pending" ? "Checking file" : f.attachment.scan_status === "clean" ? `Ready · ${sizeText(f.size)}` : "This file could not be accepted") : `Uploading ${f.progress}%`)}
                </span>
              </span>
              <button type="button" className="text-xs font-semibold text-primary" onClick={() => setFiles((c) => c.filter((x) => x.key !== f.key))} aria-label={`Remove ${f.name}`}>
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      {problems.length > 0 && (
        <ul role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">
          {problems.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      )}
      {errors.attachment_ids && <p role="alert" className="text-sm text-red-700">{errors.attachment_ids}</p>}
      <FormError error={send.error && !errors.attachment_ids && !errors.body ? send.error : null} fallback="Could not send the message" />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label className="cursor-pointer text-sm font-semibold text-primary">
          Attach files
          <input
            ref={input}
            type="file"
            multiple
            accept="application/pdf,image/jpeg,image/png"
            className="sr-only"
            disabled={files.length >= MAX_FILES}
            onChange={(e) => choose(e.target.files)}
          />
        </label>
        <Button type="submit" loading={send.isPending} disabled={uploading || body.trim() === ""}>
          Send
        </Button>
      </div>
    </form>
  );
}
````

New file `frontend/src/pages/messages/ConversationPage.tsx`:

````tsx
import { useInfiniteQuery, useMutation } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useParams } from "react-router-dom";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { Button, LoadError, PageHeader, Spinner } from "@/ui";
import { Composer } from "./Composer";
import { MessageItem } from "./MessageItem";
import { messagesKey, useConversation, useRefreshMessages } from "./queries";

/** One conversation (spec 7a, section 8): oldest to newest with "Load earlier messages", marked read
 * when shown, the composer while it is open. */
export function ConversationPage() {
  const { conversationId = "" } = useParams();
  const { can } = useAuth();
  const conversation = useConversation(conversationId);
  const refresh = useRefreshMessages();
  const messages = useInfiniteQuery({
    queryKey: messagesKey(conversationId),
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET("/api/v1/conversations/{conversation_id}/messages", {
          params: { path: { conversation_id: conversationId }, query: { before: pageParam ?? undefined, limit: 25 } },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? null,
  });
  const markRead = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/conversations/{conversation_id}/read", { params: { path: { conversation_id: conversationId } } })),
    onSuccess: () => refresh(),
  });
  const readFor = useRef<string | null>(null);
  const loaded = conversation.isSuccess && messages.isSuccess;
  useEffect(() => {
    if (loaded && readFor.current !== conversationId) {
      readFor.current = conversationId;
      markRead.mutate();
    }
  }, [loaded, conversationId, markRead]);

  if (conversation.isPending) return <Spinner />;
  if (conversation.error) return <LoadError error={conversation.error} thing="conversation" onRetry={() => void conversation.refetch()} />;
  const c = conversation.data;
  // Pages come newest first; the thread reads oldest to newest.
  const ordered = (messages.data?.pages ?? []).flatMap((p) => p.items).reverse();

  return (
    <div className="space-y-4">
      <PageHeader title={c.subject || "Conversation"} subtitle={`${c.address} · ${c.participants_summary}`} back="/messages" />
      {messages.hasNextPage && (
        <Button variant="secondary" className="w-full" loading={messages.isFetchingNextPage} onClick={() => void messages.fetchNextPage()}>
          Load earlier messages
        </Button>
      )}
      {messages.isPending ? (
        <Spinner />
      ) : messages.error ? (
        <LoadError error={messages.error} thing="conversation" onRetry={() => void messages.refetch()} />
      ) : (
        <ol aria-label="Messages" className="space-y-3">
          {ordered.map((m) => (
            <MessageItem key={m.id} conversationId={c.id} message={m} showDelivery={can("messages.manage")} />
          ))}
        </ol>
      )}
      {c.can_send ? (
        <Composer
          conversationId={c.id}
          onSent={async () => {
            await messages.refetch();
            await refresh(c.id);
          }}
        />
      ) : (
        <div role="note" className="rounded-card border border-line bg-surface p-4 text-sm text-body">
          <p className="font-semibold text-navy">This conversation is closed</p>
          {c.closed_reason && <p>{c.closed_reason}.</p>}
        </div>
      )}
    </div>
  );
}
````

New file `frontend/src/pages/messages/MessageItem.tsx`:

````tsx
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { externalRedirect } from "@/auth/externalRedirect";
import { formatDateTime } from "@/lib/format";
import { Button, useToast } from "@/ui";
import { attachmentState, deliveryText, sizeText } from "./labels";
import type { Attachment, Message } from "./queries";

function AttachmentRow({ conversationId, attachment }: { conversationId: string; attachment: Attachment }) {
  const toast = useToast();
  const state = attachmentState(attachment);
  const download = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.GET("/api/v1/conversations/{conversation_id}/attachments/{attachment_id}/download", {
          params: { path: { conversation_id: conversationId, attachment_id: attachment.id } },
        }),
      ),
    onSuccess: (out) => externalRedirect.go(out.url),
    onError: (e) => toast.show(errorText(e, "Could not download the file"), "error"),
  });
  return (
    <li className="flex items-center justify-between gap-3 rounded-xl border border-line px-3 py-2 text-sm">
      <span className="min-w-0">
        <span className="block truncate font-semibold text-navy">{attachment.display_filename || "Removed file"}</span>
        <span className="block text-xs text-body">{state ?? sizeText(attachment.size_bytes)}</span>
      </span>
      {state === null && (
        <Button variant="ghost" loading={download.isPending} onClick={() => download.mutate()} aria-label={`Download ${attachment.display_filename}`}>
          Download
        </Button>
      )}
    </li>
  );
}

function DeliveryLines({ conversationId, messageId }: { conversationId: string; messageId: string }) {
  const lines = useQuery({
    queryKey: ["conversation", conversationId, "deliveries", messageId],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/v1/conversations/{conversation_id}/messages/{message_id}/deliveries", {
          params: { path: { conversation_id: conversationId, message_id: messageId } },
        }),
      ),
  });
  if (lines.isPending) return <p className="text-xs text-body">Loading delivery…</p>;
  if (lines.error) return <p className="text-xs text-body">{errorText(lines.error, "Couldn't load the delivery details.")}</p>;
  if (lines.data.length === 0) return <p className="text-xs text-body">No one else to tell.</p>;
  return (
    <ul aria-label="Delivery" className="space-y-0.5 text-xs text-body">
      {lines.data.map((l) => (
        <li key={`${l.recipient_name}-${l.at}-${l.status}`}>{deliveryText(l)}</li>
      ))}
    </ul>
  );
}

/** One message: sender and role, time, text and attachments; the managing side can open the
 * per-recipient delivery lines (spec D11). */
export function MessageItem({ conversationId, message, showDelivery }: { conversationId: string; message: Message; showDelivery: boolean }) {
  const [delivery, setDelivery] = useState(false);
  const mine = message.sender.is_me;
  return (
    <li aria-label={`${message.sender.name}, ${message.sender.role_label}`} className={`flex ${mine ? "justify-end" : "justify-start"}`}>
      <div className={`max-w-[85%] space-y-2 rounded-card border p-3 ${mine ? "border-primary-soft bg-primary-soft" : "border-line bg-white"}`}>
        <p className="text-xs text-body">
          <span className="font-semibold text-navy">{mine ? "You" : message.sender.name}</span> · {message.sender.role_label} · {formatDateTime(message.created_at)}
        </p>
        {message.blanked ? (
          <p className="text-sm italic text-body">This message was removed under the retention policy.</p>
        ) : (
          <p className="whitespace-pre-wrap break-words text-sm text-navy">{message.body}</p>
        )}
        {message.attachments.length > 0 && (
          <ul className="space-y-1">
            {message.attachments.map((a) => (
              <AttachmentRow key={a.id} conversationId={conversationId} attachment={a} />
            ))}
          </ul>
        )}
        {showDelivery && (
          <div>
            <button type="button" className="text-xs font-semibold text-primary" aria-expanded={delivery} onClick={() => setDelivery((v) => !v)}>
              Delivery
            </button>
            {delivery && <DeliveryLines conversationId={conversationId} messageId={message.id} />}
          </div>
        )}
      </div>
    </li>
  );
}
````

New file `frontend/src/pages/messages/MessagesList.tsx`:

````tsx
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDateTime } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Badge, Button, Card, EmptyState, LinkRow, PageHeader, SelectField, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { NewConversationDialog, canStartConversations } from "./NewConversationDialog";
import { CONVERSATIONS_KEY, type ConversationItem } from "./queries";

const FILTERS = [
  { value: "", label: "All conversations" },
  { value: "unread", label: "Unread only" },
];

export function conversationLines(c: ConversationItem): string[] {
  const last = c.last_sender_role ? `${c.last_sender_role} · ` : "";
  return [c.address, `${last}${formatDateTime(c.last_message_at)}${c.writable ? "" : " · Closed"}`];
}

export function UnreadBadge({ count }: { count: number }) {
  if (count === 0) return null;
  return <Badge tone="blue">{count === 1 ? "1 unread" : `${count} unread`}</Badge>;
}

/** All conversations the person can see, most recent first (spec 7a, section 8). */
export function MessagesList() {
  const { can } = useAuth();
  if (!can("messages.use")) return <Forbidden />;
  return <MessagesListBody />;
}

function MessagesListBody() {
  const { can, role } = useAuth();
  const [params, setParams] = useSearchParams();
  const unread = params.get("filter") === "unread";
  const [starting, setStarting] = useState(false);
  const list = useCursorList<ConversationItem>([...CONVERSATIONS_KEY, { unread }], async (cursor) =>
    unwrap(await api.GET("/api/v1/conversations", { params: { query: { unread, cursor: cursor ?? undefined, limit: 25 } } })),
  );
  const canStart = canStartConversations(role, can);
  return (
    <div className="space-y-4">
      <PageHeader
        title="Messages"
        subtitle="Conversations about your properties and tenancies."
        actions={canStart && <Button onClick={() => setStarting(true)}>New conversation</Button>}
      />
      <div className="md:w-1/2">
        <SelectField
          label="Show"
          name="filter"
          value={unread ? "unread" : ""}
          onChange={(v) => setParams(v ? { filter: v } : {}, { replace: true })}
          options={FILTERS}
        />
      </div>
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <EmptyState title="Couldn't load messages" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState
          title={unread ? "Nothing unread" : "No conversations yet"}
          text="Conversations about a tenancy or a property appear here."
        />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((c) => (
              <li key={c.id}>
                <LinkRow to={`/messages/${c.id}`} icon="msg" title={c.subject || "Conversation"} lines={conversationLines(c)} badge={<UnreadBadge count={c.unread_count} />} />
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
      {starting && <NewConversationDialog onClose={() => setStarting(false)} />}
    </div>
  );
}
````

New file `frontend/src/pages/messages/NewConversationDialog.tsx`:

````tsx
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { Button, Dialog, FormError, SelectField, Spinner, TextArea, TextField } from "@/ui";
import { MAX_BODY, MAX_SUBJECT } from "./labels";
import { useRefreshMessages, type ConversationKind } from "./queries";

export type Preset = { kind: "tenancy"; tenancyId: string } | { kind: "property"; propertyId: string };

/** Which kinds the person can start (spec 6.2): the managing side either kind, tenants about their
 * tenancy, landlords about their property. Applicants reply in conversations the agency starts. */
export function startableKinds(role: string | null, can: (p: string) => boolean): ConversationKind[] {
  if (!can("messages.use")) return [];
  if (can("messages.manage")) return ["tenancy", "property"];
  const group = roleGroup(role);
  if (group === "tenant") return ["tenancy"];
  if (group === "landlord") return ["property"];
  return [];
}

export function canStartConversations(role: string | null, can: (p: string) => boolean): boolean {
  return startableKinds(role, can).length > 0;
}

const KIND_OPTIONS = [
  { value: "tenancy", label: "A tenancy (its tenants)" },
  { value: "property", label: "A property (its landlords)" },
];

function useRecordOptions(kind: ConversationKind, enabled: boolean) {
  return useQuery({
    queryKey: ["conversation-records", kind],
    enabled,
    queryFn: async () => {
      if (kind === "tenancy") {
        const page = unwrap(await api.GET("/api/v1/tenancies", { params: { query: { limit: 100 } } }));
        return page.items
          .filter((t) => t.status === "draft" || t.status === "active")
          .map((t) => ({ value: t.id, label: `${t.property_address}${t.status === "draft" ? " (draft)" : ""}` }));
      }
      const page = unwrap(await api.GET("/api/v1/properties", { params: { query: { limit: 100 } } }));
      return page.items.map((p) => ({ value: p.id, label: `${p.address_line1}, ${p.town} ${p.postcode}` }));
    },
  });
}

/** Start a conversation (spec 7a, section 8). The first message goes with it; files can be attached
 * in the thread once it exists. */
export function NewConversationDialog({ onClose, preset }: { onClose: () => void; preset?: Preset }) {
  const { role, can } = useAuth();
  const kinds = startableKinds(role, can);
  const navigate = useNavigate();
  const refresh = useRefreshMessages();
  const [kind, setKind] = useState<ConversationKind>(preset?.kind ?? kinds[0] ?? "tenancy");
  const [recordId, setRecordId] = useState(preset ? (preset.kind === "tenancy" ? preset.tenancyId : preset.propertyId) : "");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const options = useRecordOptions(kind, !preset);
  const chosen = recordId || options.data?.[0]?.value || "";

  const create = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/conversations", {
          body: {
            kind,
            tenancy_id: kind === "tenancy" ? chosen : null,
            property_id: kind === "property" ? chosen : null,
            subject,
            body,
          },
        }),
      ),
    onSuccess: async (out) => {
      await refresh(out.id);
      navigate(`/messages/${out.id}`);
    },
  });
  const errors = fieldErrors(create.error);
  const noRecords = !preset && options.data?.length === 0;

  return (
    <Dialog
      open
      title="New conversation"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={create.isPending} disabled={!chosen} onClick={() => create.mutate()}>
            Send
          </Button>
        </>
      }
    >
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
        {!preset && kinds.length > 1 && (
          <SelectField
            label="About"
            name="kind"
            value={kind}
            onChange={(v) => { setKind(v as ConversationKind); setRecordId(""); }}
            options={KIND_OPTIONS}
          />
        )}
        {!preset &&
          (options.isPending ? (
            <Spinner />
          ) : noRecords ? (
            <p>{kind === "tenancy" ? "There is no current tenancy to message about." : "There is no property to message about."}</p>
          ) : (
            <SelectField
              label={kind === "tenancy" ? "Tenancy" : "Property"}
              name="record"
              value={chosen}
              onChange={setRecordId}
              options={options.data ?? []}
              error={errors.tenancy_id ?? errors.property_id}
            />
          ))}
        <p className="text-xs text-body">
          {kind === "tenancy"
            ? "The tenants of this tenancy and the people who manage it can read this conversation."
            : "The landlords of this property and the people who manage it can read this conversation."}
        </p>
        <TextField label="Subject" name="subject" value={subject} onChange={setSubject} maxLength={MAX_SUBJECT} error={errors.subject} required />
        <TextArea label="Message" name="body" value={body} onChange={setBody} maxLength={MAX_BODY} error={errors.body} required />
        <FormError error={create.error} fallback="Could not start the conversation" />
      </form>
    </Dialog>
  );
}
````

New file `frontend/src/pages/messages/labels.ts`:

````ts
import type { Attachment, DeliveryLine } from "./queries";

export const ACCEPTED_TYPES = ["application/pdf", "image/jpeg", "image/png"];
export const MAX_FILE_BYTES = 10 * 1024 * 1024;
export const MAX_FILES = 5;
export const MAX_SUBJECT = 120;
export const MAX_BODY = 5000;

const DELIVERY: Record<DeliveryLine["status"], string> = {
  in_app_only: "in the app only",
  sent: "emailed",
  failed: "email failed",
  skipped: "not emailed",
  suppressed: "email off",
};

/** "Tenant, Sarah Williams: emailed" (spec D11): role, name and outcome, never an address. */
export function deliveryText(line: DeliveryLine): string {
  return `${line.recipient_role}, ${line.recipient_name}: ${DELIVERY[line.status]}`;
}

/** What people see instead of a download while a file is not clean (spec section 11). */
export function attachmentState(a: Attachment): string | null {
  if (a.display_filename === "") return "File removed under the retention policy";
  if (a.scan_status === "pending") return "Checking file";
  if (a.scan_status !== "clean") return "This file could not be accepted";
  return null;
}

/** Client-side checks before an upload; the server checks again from the bytes. */
export function fileProblem(file: File): string | null {
  if (!ACCEPTED_TYPES.includes(file.type)) return `${file.name}: Attach a PDF, JPEG or PNG file`;
  if (file.size > MAX_FILE_BYTES) return `${file.name}: Each file must be 10 MB or smaller`;
  return null;
}

export function sizeText(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
````

New file `frontend/src/pages/messages/queries.ts`:

````ts
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { SUMMARY_KEY } from "@/pages/notifications/queries";

export type ConversationItem = components["schemas"]["ConversationListItem"];
export type Conversation = components["schemas"]["ConversationOut"];
export type Message = components["schemas"]["MessageOut"];
export type Attachment = components["schemas"]["AttachmentOut"];
export type DeliveryLine = components["schemas"]["DeliveryLineOut"];
export type ConversationKind = Conversation["kind"];

export const CONVERSATIONS_KEY = ["conversations"] as const;

export function conversationKey(id: string) {
  return ["conversation", id] as const;
}

export function messagesKey(id: string) {
  return ["conversation", id, "messages"] as const;
}

export function useConversation(id: string) {
  return useQuery({
    queryKey: conversationKey(id),
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/conversations/{conversation_id}", { params: { path: { conversation_id: id } } })),
  });
}

/** After a send or a read: the lists, the thread and the unread counts change. */
export function useRefreshMessages() {
  const queryClient = useQueryClient();
  return async (id?: string) => {
    await queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEY });
    await queryClient.invalidateQueries({ queryKey: SUMMARY_KEY });
    if (id) await queryClient.invalidateQueries({ queryKey: conversationKey(id) });
  };
}
````

Diff for `frontend/src/routes.tsx`:

````diff
diff --git a/frontend/src/routes.tsx b/frontend/src/routes.tsx
index dac2d70..c1df02e 100644
--- a/frontend/src/routes.tsx
+++ b/frontend/src/routes.tsx
@@ -9,6 +9,8 @@ import { AppLayout } from "@/layout/AppLayout";
 import { COMING_SOON_ROUTES, homePath, roleGroup } from "@/layout/nav";
 import { ComingSoon } from "@/pages/ComingSoon";
 import { Home } from "@/pages/Home";
+import { ConversationPage } from "@/pages/messages/ConversationPage";
+import { MessagesList } from "@/pages/messages/MessagesList";
 import { MyApplications } from "@/pages/MyApplications";
 import { ListingLookup } from "@/pages/operator/ListingLookup";
 import { OperatorLayout } from "@/pages/operator/OperatorLayout";
@@ -100,6 +102,8 @@ function MainRoutes() {
         <Route path="/home" element={<Home />} />
         <Route path="/profile" element={<Profile />} />
         <Route path="/notifications" element={<NotificationsPage />} />
+        <Route path="/messages" element={<MessagesList />} />
+        <Route path="/messages/:conversationId" element={<ConversationPage />} />
         <Route path="/team" element={<Team />} />
         <Route path="/properties" element={<PropertiesList />} />
         <Route path="/properties/new" element={<PropertyNew />} />
````

- [ ] **Step 4: Run the tests and the gate**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && cd frontend && npm run lint && npm run typecheck && npm test
```

Expected: clean lint and type-check; every test passes.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/layout/nav.ts frontend/src/pages/messages/Composer.tsx frontend/src/pages/messages/ConversationPage.tsx frontend/src/pages/messages/MessageItem.tsx frontend/src/pages/messages/MessagesList.tsx frontend/src/pages/messages/NewConversationDialog.tsx frontend/src/pages/messages/labels.ts frontend/src/pages/messages/messages.test.tsx frontend/src/pages/messages/queries.ts frontend/src/routes.tsx frontend/src/test/fixtures.ts
git commit -m "feat(frontend): messages list, conversation thread with attachments and delivery lines, new conversation dialog" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task F-3: Messages cards on tenancy, property and My tenancy; menu badges; the owner Messages entry

A "Messages" card lists a record's recent conversations with "Start a conversation" preset to that record: on the property page for the managing side and the property's landlords (not when archived), on the tenancy page for the managing side only (landlords never see tenancy conversations; only draft or active tenancies start one), and on My tenancy for the tenant. The Messages menu entry shows the unread message count and needs `messages.use`; owners gain a Messages entry.

**Files:**

- Modify: `frontend/src/layout/AppLayout.tsx`
- Modify: `frontend/src/layout/nav.ts`
- Create: `frontend/src/pages/messages/MessagesBadge.tsx`
- Create: `frontend/src/pages/messages/MessagesCard.tsx`
- Create: `frontend/src/pages/messages/messages-cards.test.tsx`
- Modify: `frontend/src/pages/owner.test.tsx`
- Modify: `frontend/src/pages/properties/PropertyDetail.tsx`
- Modify: `frontend/src/pages/tenancies/MyTenancy.tsx`
- Modify: `frontend/src/pages/tenancies/TenancyDetail.tsx`
- Modify: `frontend/src/test/handlers.ts`

**Interfaces:**

- `src/pages/messages/MessagesCard.tsx`: `MessagesCard({ scope: { tenancyId } | { propertyId }, start?: Preset })`.
- `src/pages/messages/MessagesBadge.tsx`: `MessagesBadge()`; `NavItem.badge` gains `"messages"`.

- [ ] **Step 1: Write the tests**

New file `frontend/src/pages/messages/messages-cards.test.tsx`:

````tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import {
  TENANCY_LIST,
  conversationFixture,
  conversationItemFixture,
  meFixture,
  propertyFixture,
  tenancyFixture,
  type Role,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

test("the property page lists its conversations and starts one about the property", async () => {
  signIn("agency_staff");
  const asked: string[] = [];
  let sent: unknown = null;
  server.use(
    http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture())),
    http.get("*/api/v1/conversations", ({ request }) => {
      asked.push(new URL(request.url).searchParams.get("property_id") ?? "");
      return HttpResponse.json({ items: [conversationItemFixture()], next_cursor: null });
    }),
    http.post("*/api/v1/conversations", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(conversationFixture({ id: "c-roof", kind: "property", subject: "Roof" }), { status: 201 });
    }),
    http.get("*/api/v1/conversations/:id", () => HttpResponse.json(conversationFixture({ id: "c-roof", kind: "property", subject: "Roof" }))),
    http.get("*/api/v1/conversations/:id/messages", () => HttpResponse.json({ items: [], next_cursor: null })),
    http.post("*/api/v1/conversations/:id/read", () => new HttpResponse(null, { status: 204 })),
  );
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const card = await screen.findByRole("region", { name: "Messages" });
  const row = await within(card).findByRole("link", { name: /Boiler access/ });
  expect(row).toHaveAttribute("href", "/messages/c-boiler");
  expect(within(row).getByText("2 unread")).toBeInTheDocument();
  expect(asked).toContain("p-riverside");
  await userEvent.click(within(card).getByRole("button", { name: "Start a conversation" }));
  const dialog = await screen.findByRole("dialog", { name: "New conversation" });
  expect(within(dialog).queryByLabelText("About")).toBeNull();
  expect(within(dialog).queryByLabelText("Property")).toBeNull();
  await userEvent.type(within(dialog).getByLabelText("Subject"), "Roof");
  await userEvent.type(within(dialog).getByLabelText("Message"), "The roof leaks");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send" }));
  expect(await screen.findByRole("heading", { level: 1, name: "Roof" })).toBeInTheDocument();
  expect(sent).toEqual({ kind: "property", tenancy_id: null, property_id: "p-riverside", subject: "Roof", body: "The roof leaks" });
});

test("an archived property shows its conversations but starts none", async () => {
  signIn("landlord");
  server.use(http.get("*/api/v1/properties/p-riverside", () => HttpResponse.json(propertyFixture({ archived_at: "2027-01-01T00:00:00Z", can_manage: false }))));
  renderWithProviders(<AppRoutes />, { route: "/properties/p-riverside" });
  const card = await screen.findByRole("region", { name: "Messages" });
  expect(await within(card).findByText("No conversations yet.")).toBeInTheDocument();
  expect(within(card).queryByRole("button", { name: "Start a conversation" })).toBeNull();
});

test("tenancy conversations are on the tenancy page for the managing side only", async () => {
  signIn("agency_staff");
  server.use(http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture())));
  const { unmount } = renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const card = await screen.findByRole("region", { name: "Messages" });
  expect(within(card).getByRole("button", { name: "Start a conversation" })).toBeInTheDocument();
  unmount();

  signIn("landlord");
  server.use(http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ can_manage: false }))));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  expect(await screen.findByRole("region", { name: "Tenancy details" })).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Messages" })).toBeNull();
});

test("an ended tenancy keeps its history but starts no conversation", async () => {
  signIn("agency_admin");
  server.use(http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ status: "ended", ended_on: "2027-06-01", end_reason: "other" }))));
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const card = await screen.findByRole("region", { name: "Messages" });
  expect(within(card).queryByRole("button", { name: "Start a conversation" })).toBeNull();
});

test("My tenancy has a Messages card for the tenant", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/tenancies", () => HttpResponse.json({ items: TENANCY_LIST, next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside", () => HttpResponse.json(tenancyFixture({ can_manage: false }))),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancy" });
  const card = await screen.findByRole("region", { name: "Messages" });
  expect(within(card).getByRole("button", { name: "Start a conversation" })).toBeInTheDocument();
  expect(within(card).getByRole("link", { name: "View all messages" })).toHaveAttribute("href", "/messages");
});

test("the Messages menu entry shows unread message notifications", async () => {
  signIn("tenant");
  server.use(http.get("*/api/v1/notifications/summary", () => HttpResponse.json({ unread: 5, unread_messages: 3 })));
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const main = await screen.findByRole("navigation", { name: "Main" });
  const messages = within(main).getByRole("link", { name: /Messages/ });
  expect(await within(messages).findByLabelText("3 unread")).toHaveTextContent("3");
  expect(screen.getByRole("link", { name: "Notifications, 5 unread" })).toBeInTheDocument();
});
````

Diff for `frontend/src/pages/owner.test.tsx`:

````diff
diff --git a/frontend/src/pages/owner.test.tsx b/frontend/src/pages/owner.test.tsx
index 1ce484b..30cfd2d 100644
--- a/frontend/src/pages/owner.test.tsx
+++ b/frontend/src/pages/owner.test.tsx
@@ -33,7 +33,7 @@ test("owners get their own navigation, without Team", async () => {
   expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
   const main = screen.getByRole("navigation", { name: "Main" });
   expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual([
-    "Dashboard", "Properties", "Listings", "Applications", "Viewings", "Tenancies", "Agreements", "People", "Profile",
+    "Dashboard", "Properties", "Listings", "Applications", "Viewings", "Tenancies", "Agreements", "Messages", "People", "Profile",
   ]);
   const tabs = screen.getByRole("navigation", { name: "Tabs" });
   expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Home", "Properties", "Applications", "Tenancies", "Profile"]);
````

Diff for `frontend/src/test/handlers.ts`:

````diff
diff --git a/frontend/src/test/handlers.ts b/frontend/src/test/handlers.ts
index 0eb89f9..9445f61 100644
--- a/frontend/src/test/handlers.ts
+++ b/frontend/src/test/handlers.ts
@@ -38,6 +38,8 @@ export const handlers = [
     }),
   ),
   http.get("*/api/v1/me/notification-deliveries", () => HttpResponse.json({ items: [], next_cursor: null })),
+  // Messages (7a): tenancy, property and My tenancy pages show a Messages card.
+  http.get("*/api/v1/conversations", () => HttpResponse.json({ items: [], next_cursor: null })),
   // S-F3: landlords' property pages ask who can access the property; 404 means the card stays hidden.
   http.get("*/api/v1/properties/:propertyId/access", () =>
     HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }),
````

- [ ] **Step 2: Run them and see them fail**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && cd frontend && npx vitest run src/pages/messages/messages-cards.test.tsx src/pages/owner.test.tsx
```

Expected: the card tests find no "Messages" region and the owner navigation lacks Messages.

- [ ] **Step 3: Implement**

Diff for `frontend/src/layout/AppLayout.tsx`:

````diff
diff --git a/frontend/src/layout/AppLayout.tsx b/frontend/src/layout/AppLayout.tsx
index 23a926a..d3e9af0 100644
--- a/frontend/src/layout/AppLayout.tsx
+++ b/frontend/src/layout/AppLayout.tsx
@@ -1,5 +1,6 @@
 import { NavLink, Outlet } from "react-router-dom";
 import { useAuth } from "@/auth/AuthProvider";
+import { MessagesBadge } from "@/pages/messages/MessagesBadge";
 import { NotificationBell } from "@/pages/notifications/NotificationBell";
 import { ViewingsBadge } from "@/pages/viewings/ViewingsBadge";
 import { Icon } from "./Icon";
@@ -30,6 +31,7 @@ export function AppLayout() {
               <Icon name={item.icon} />
               {item.label}
               {item.badge === "viewings" && <ViewingsBadge />}
+              {item.badge === "messages" && <MessagesBadge />}
             </NavLink>
           ))}
         </nav>
````

Diff for `frontend/src/layout/nav.ts`:

````diff
diff --git a/frontend/src/layout/nav.ts b/frontend/src/layout/nav.ts
index 27ed784..341f47f 100644
--- a/frontend/src/layout/nav.ts
+++ b/frontend/src/layout/nav.ts
@@ -1,7 +1,7 @@
 import type { IconName } from "./Icon";
 
 export type RoleGroup = "agency" | "owner" | "landlord" | "tenant" | "applicant";
-export type NavItem = { label: string; to: string; icon: IconName; permission?: string; badge?: "viewings" };
+export type NavItem = { label: string; to: string; icon: IconName; permission?: string; badge?: "viewings" | "messages" };
 
 export const ROLE_LABELS: Record<string, string> = {
   agency_admin: "Agency admin",
@@ -77,7 +77,7 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "Finance", to: "/finance", icon: "wallet" },
     { label: "Inspections", to: "/inspections", icon: "clip" },
     { label: "Issues and complaints", to: "/issues", icon: "alert" },
-    { label: "Messages", to: "/messages", icon: "msg" },
+    { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
     { label: "Documents", to: "/documents", icon: "receipt" },
     { label: "Activity", to: "/activity", icon: "activity" },
     { label: "Team", to: "/team", icon: "team", permission: "staff.view" },
@@ -92,6 +92,7 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "Viewings", to: "/viewings", icon: "clip", permission: "viewings.manage", badge: "viewings" },
     { label: "Tenancies", to: "/tenancies", icon: "file" },
     { label: "Agreements", to: "/agreements", icon: "receipt" },
+    { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
     { label: "People", to: "/people", icon: "team" },
     { label: "Profile", to: "/profile", icon: "user" },
   ],
@@ -104,7 +105,7 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "Finance", to: "/finance", icon: "wallet" },
     { label: "Inspections", to: "/inspections", icon: "clip" },
     { label: "Issues", to: "/issues", icon: "alert" },
-    { label: "Messages", to: "/messages", icon: "msg" },
+    { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
     { label: "Activity", to: "/activity", icon: "activity" },
     { label: "Profile", to: "/profile", icon: "user" },
   ],
@@ -115,7 +116,7 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "Payments", to: "/payments", icon: "wallet" },
     { label: "Inspections", to: "/inspections", icon: "clip" },
     { label: "Support", to: "/support", icon: "alert" },
-    { label: "Messages", to: "/messages", icon: "msg" },
+    { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
     { label: "Profile", to: "/profile", icon: "user" },
   ],
   applicant: [
````

New file `frontend/src/pages/messages/MessagesBadge.tsx`:

````tsx
import { useNotificationSummary } from "@/pages/notifications/queries";

/** Unread message notifications, on the Messages menu entry (spec 7a, section 8). */
export function MessagesBadge() {
  const summary = useNotificationSummary();
  const count = summary.data?.unread_messages ?? 0;
  if (count === 0) return null;
  return (
    <span className="ml-auto rounded-full bg-primary px-2 py-0.5 text-xs font-bold text-white" aria-label={`${count} unread`}>
      {count}
    </span>
  );
}
````

New file `frontend/src/pages/messages/MessagesCard.tsx`:

````tsx
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { Button, Card, LinkRow } from "@/ui";
import { conversationLines, UnreadBadge } from "./MessagesList";
import { NewConversationDialog, type Preset } from "./NewConversationDialog";
import { CONVERSATIONS_KEY } from "./queries";

type Scope = { tenancyId: string } | { propertyId: string };

/** Recent conversations of a tenancy or a property, on its page (spec 7a, section 8). `start` opens the
 * new conversation dialog for this record, when the person may start one and it is still open. */
export function MessagesCard({ scope, start }: { scope: Scope; start?: Preset }) {
  const [starting, setStarting] = useState(false);
  const filter = "tenancyId" in scope ? { tenancy_id: scope.tenancyId } : { property_id: scope.propertyId };
  const query = useQuery({
    queryKey: [...CONVERSATIONS_KEY, filter],
    queryFn: async () => unwrap(await api.GET("/api/v1/conversations", { params: { query: { ...filter, limit: 5 } } })),
  });
  return (
    <Card title="Messages">
      {query.isPending ? (
        <p className="text-sm text-body">Loading messages</p>
      ) : query.isError ? (
        <p className="text-sm text-body">{errorText(query.error, "Couldn't load messages.")}</p>
      ) : query.data.items.length === 0 ? (
        <p className="text-sm text-body">No conversations yet.</p>
      ) : (
        <ul className="divide-y divide-surface">
          {query.data.items.map((c) => (
            <li key={c.id}>
              <LinkRow to={`/messages/${c.id}`} icon="msg" title={c.subject || "Conversation"} lines={conversationLines(c).slice(1)} badge={<UnreadBadge count={c.unread_count} />} />
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        {start && (
          <Button variant="secondary" onClick={() => setStarting(true)}>
            Start a conversation
          </Button>
        )}
        <Link to="/messages" className="inline-flex h-11 items-center text-sm font-semibold text-primary">View all messages</Link>
      </div>
      {starting && start && <NewConversationDialog preset={start} onClose={() => setStarting(false)} />}
    </Card>
  );
}
````

Diff for `frontend/src/pages/properties/PropertyDetail.tsx`:

````diff
diff --git a/frontend/src/pages/properties/PropertyDetail.tsx b/frontend/src/pages/properties/PropertyDetail.tsx
index 05ebffd..26f76ed 100644
--- a/frontend/src/pages/properties/PropertyDetail.tsx
+++ b/frontend/src/pages/properties/PropertyDetail.tsx
@@ -12,6 +12,7 @@ import { ListingCard } from "../listings/ListingCard";
 import { ApprovalToggle } from "./ApprovalToggle";
 import { PropertyActions } from "./PropertyActions";
 import { TenanciesCard } from "../tenancies/TenanciesCard";
+import { MessagesCard } from "../messages/MessagesCard";
 import { ViewingsCard } from "../viewings/ViewingsCard";
 import { LandlordsCard } from "./LandlordsCard";
 import { PropertyAccessCard } from "./PropertyAccessCard";
@@ -103,6 +104,9 @@ function PropertyDetailBody({ propertyId }: { propertyId: string }) {
         {can("applications.view") && <ApplicationsCard propertyId={p.id} />}
         {can("viewings.view") && <ViewingsCard propertyId={p.id} />}
         {showAccess && <PropertyAccessCard propertyId={p.id} />}
+        {can("messages.use") && (can("messages.manage") || roleGroup(role) === "landlord") && (
+          <MessagesCard scope={{ propertyId: p.id }} start={p.archived_at ? undefined : { kind: "property", propertyId: p.id }} />
+        )}
       </div>
     </div>
   );
````

Diff for `frontend/src/pages/tenancies/MyTenancy.tsx`:

````diff
diff --git a/frontend/src/pages/tenancies/MyTenancy.tsx b/frontend/src/pages/tenancies/MyTenancy.tsx
index df3739e..59fcaaa 100644
--- a/frontend/src/pages/tenancies/MyTenancy.tsx
+++ b/frontend/src/pages/tenancies/MyTenancy.tsx
@@ -8,6 +8,7 @@ import { JURISDICTION_LABELS, PROPERTY_TYPE_LABELS, label } from "@/lib/labels";
 import { Badge, Card, EmptyState, KeyValue, LoadError, PageHeader, SelectField, Spinner } from "@/ui";
 import { YourAgreement } from "../agreements/YourAgreement";
 import { Forbidden } from "../Forbidden";
+import { MessagesCard } from "../messages/MessagesCard";
 import { termText, useTenancyQuery } from "./queries";
 
 export function MyTenancy() {
@@ -17,6 +18,7 @@ export function MyTenancy() {
 }
 
 function MyTenancyBody() {
+  const { can } = useAuth();
   const [selected, setSelected] = useState("");
   const list = useQuery({
     queryKey: ["tenancies", { status: "active", mine: true }],
@@ -95,6 +97,7 @@ function MyTenancyBody() {
           <Card title="Managed by">
             <KeyValue rows={[{ label: "Name", value: t.agency_name }]} />
           </Card>
+          {can("messages.use") && <MessagesCard scope={{ tenancyId: t.id }} start={{ kind: "tenancy", tenancyId: t.id }} />}
           {t.tenants.length > 1 && (
             <Card title="Tenants">
               <ul className="divide-y divide-surface">
````

Diff for `frontend/src/pages/tenancies/TenancyDetail.tsx`:

````diff
diff --git a/frontend/src/pages/tenancies/TenancyDetail.tsx b/frontend/src/pages/tenancies/TenancyDetail.tsx
index dc254cf..c634ed0 100644
--- a/frontend/src/pages/tenancies/TenancyDetail.tsx
+++ b/frontend/src/pages/tenancies/TenancyDetail.tsx
@@ -7,6 +7,7 @@ import { END_REASON_LABELS, JURISDICTION_LABELS, label } from "@/lib/labels";
 import { Badge, Card, KeyValue, LoadError, PageHeader, Spinner, StatusBadge } from "@/ui";
 import { AgreementCard } from "../agreements/AgreementCard";
 import { Forbidden } from "../Forbidden";
+import { MessagesCard } from "../messages/MessagesCard";
 import { ActiveManagement } from "./ActiveManagement";
 import { DraftManagement } from "./DraftManagement";
 import { termText, useTenancyQuery } from "./queries";
@@ -72,6 +73,13 @@ function TenancyDetailBody({ tenancyId }: { tenancyId: string }) {
           />
         </Card>
         <TenantsCard tenancy={t} />
+        {/* Landlords never see tenancy conversations (spec 7a, D1): the managing side only. */}
+        {can("messages.manage") && (
+          <MessagesCard
+            scope={{ tenancyId: t.id }}
+            start={t.status === "draft" || t.status === "active" ? { kind: "tenancy", tenancyId: t.id } : undefined}
+          />
+        )}
       </div>
       {t.agreement_status && can("agreements.view") && <AgreementCard tenancyId={t.id} />}
       {t.can_manage && t.status === "draft" && <DraftManagement key={`${t.id}-draft`} tenancy={t} />}
````

- [ ] **Step 4: Run the tests and the gate**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && cd frontend && npm run lint && npm run typecheck && npm test && npm run build
```

Expected: clean lint and type-check; every test passes; the build succeeds.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/layout/AppLayout.tsx frontend/src/layout/nav.ts frontend/src/pages/messages/MessagesBadge.tsx frontend/src/pages/messages/MessagesCard.tsx frontend/src/pages/messages/messages-cards.test.tsx frontend/src/pages/owner.test.tsx frontend/src/pages/properties/PropertyDetail.tsx frontend/src/pages/tenancies/MyTenancy.tsx frontend/src/pages/tenancies/TenancyDetail.tsx frontend/src/test/handlers.ts
git commit -m "feat(frontend): Messages cards on tenancy, property and My tenancy, menu badges and the owner Messages entry" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```
