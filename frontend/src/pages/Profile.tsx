import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, type Membership } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { ME_KEY, useAuth } from "@/auth/AuthProvider";
import { externalRedirect } from "@/auth/externalRedirect";
import { isOwnWorkspace, ownWorkspaceMembership, useSelfManaged } from "@/auth/workspace";
import { ROLE_LABELS } from "@/layout/nav";
import { useFocusFallback } from "@/lib/useFocusFallback";
import { useSendOnce } from "@/lib/useSendOnce";
import { AskForName, NameDialog } from "@/pages/NameForm";
import { PendingInvites } from "@/pages/agency/PendingInvites";
import { NotificationSettings } from "@/pages/notifications/NotificationSettings";
import { Badge, Button, Card, Dialog, FormError, KeyValue, ListRow, PageHeader, useToast } from "@/ui";

const TEAM_ROLES = new Set(["agency_admin", "agency_staff"]);
/** A person's own workspace is "Your properties" everywhere in the app; any other goes by its name. */
const workspaceName = (m: Membership) => (isOwnWorkspace(m) ? "Your properties" : m.agency_name);

/** Spec 9.7: every workspace the person can open, which one is open, and the way out of it. */
function YourWorkspaces() {
  const { me, switchMembership, refresh } = useAuth();
  const queryClient = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const sendOnce = useSendOnce();
  const id = useId();
  const [leaving, setLeaving] = useState<Membership | null>(null);
  // After a refused Leave the workspaces are read again and the row's Leave button may be gone.
  const list = useRef<HTMLUListElement>(null);
  useFocusFallback(leaving !== null, list);

  const switchTo = useMutation({
    networkMode: "always",
    mutationFn: switchMembership,
    onSuccess: (_done, membershipId) => {
      const target = me?.memberships.find((m) => m.id === membershipId);
      const role = target?.role ?? "";
      toast.show(target && isOwnWorkspace(target) ? "Now viewing your properties" : `Now viewing as ${ROLE_LABELS[role] ?? role}`);
      navigate("/home");
    },
    onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not switch. Please try again.", "error"),
  });

  const leave = useMutation({
    networkMode: "always",
    // The request names the workspace this row is for (spec D61). When another tab has opened a
    // different workspace since, the API refuses and its sentence is shown in the dialog; this
    // tab then reads again which workspace is open.
    mutationFn: async (left: Membership) => {
      unwrap(await api.POST("/api/v1/members/leave", { body: { workspace_id: left.agency_id } }));
      return left;
    },
    onError: () => void refresh(),
    onSuccess: async (left) => {
      // Nothing read in the workspace that was left may show again.
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== ME_KEY[0] });
      await refresh();
      setLeaving(null);
      toast.show(`You have left ${left.agency_name}`);
      navigate("/");
    },
  });

  if (!me) return null;
  const closeLeave = () => setLeaving(null);
  return (
    <Card title="Your workspaces">
      <ul ref={list} tabIndex={-1} aria-label="Your workspaces" className="divide-y divide-surface outline-none">
        {me.memberships.map((m) => {
          const current = m.id === me.active_membership_id;
          const suspended = m.agency_status === "suspended";
          const nameId = `${id}-${m.id}`;
          return (
            <li key={m.id} className="flex flex-wrap items-center gap-x-3 gap-y-2 py-3 first:pt-0 last:pb-0">
              <div className="min-w-0 flex-1 basis-48">
                <p id={nameId} className="text-sm font-semibold text-navy [overflow-wrap:anywhere]">{workspaceName(m)}</p>
                <p className="text-xs text-body [overflow-wrap:anywhere]">
                  {ROLE_LABELS[m.role] ?? m.role}
                  {isOwnWorkspace(m) && ` · ${m.agency_name}`}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {suspended && <Badge tone="red">Suspended</Badge>}
                {current ? (
                  <Badge tone="blue">Current</Badge>
                ) : (
                  <Button
                    variant="secondary"
                    aria-describedby={nameId}
                    loading={switchTo.isPending && switchTo.variables === m.id}
                    disabled={switchTo.isPending}
                    onClick={() => sendOnce(switchTo, m.id)}
                  >
                    Switch
                  </Button>
                )}
                {/* Leaving acts on the workspace that is open, so it is offered on that row: to a
                    team member, and not while the workspace is suspended (nothing can be changed then). */}
                {current && TEAM_ROLES.has(m.role) && !suspended && (
                  <Button
                    variant="destructive"
                    aria-describedby={nameId}
                    onClick={() => {
                      leave.reset();
                      setLeaving(m);
                    }}
                  >
                    Leave
                  </Button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {leaving && (
        <Dialog
          open
          title={`Leave ${leaving.agency_name}?`}
          onClose={leave.isPending ? () => {} : closeLeave}
          actions={
            <>
              <Button variant="secondary" disabled={leave.isPending} onClick={closeLeave}>
                Stay
              </Button>
              <Button variant="destructive" loading={leave.isPending} onClick={() => sendOnce(leave, leaving)}>
                Leave
              </Button>
            </>
          }
        >
          <div className="space-y-3">
            <p>You will lose access at once. An admin can invite you again.</p>
            <FormError error={leave.error} fallback="Could not leave. Please try again." />
          </div>
        </Dialog>
      )}
    </Card>
  );
}

export function Profile() {
  const { me, activeMembership, logout: signOut, can, isOperator } = useAuth();
  const selfManaged = useSelfManaged();
  const toast = useToast();
  const navigate = useNavigate();
  const [naming, setNaming] = useState(false);

  const logout = useMutation({
    mutationFn: signOut,
    onSuccess: (logoutUrl) => externalRedirect.go(logoutUrl),
    onError: () => toast.show("Could not log out, please try again", "error"),
  });

  if (!me) return null;
  const manages = can("workspace.manage");
  const settings = selfManaged ? "Workspace settings" : "Agency settings";

  return (
    <div className="space-y-4">
      <PageHeader title="Profile" />
      <AskForName />
      <Card>
        <KeyValue
          rows={[
            { label: "Name", value: me.user.full_name || "-" },
            { label: "Email", value: me.user.email },
            { label: "Role", value: ROLE_LABELS[activeMembership?.role ?? ""] ?? "-" },
            { label: "Organisation", value: activeMembership?.agency_name ?? "-" },
          ]}
        />
        {me.user.full_name.trim() && <Button variant="secondary" className="mt-3" onClick={() => setNaming(true)}>Change name</Button>}
        {naming && <NameDialog onClose={() => setNaming(false)} />}
      </Card>
      <NotificationSettings />
      <PendingInvites />
      <YourWorkspaces />
      {isOperator && (
        <Card title="Platform">
          <ListRow title="Operator console" subtitle="Agencies, reports and listings on the platform" onClick={() => navigate("/operator")} />
        </Card>
      )}
      {(can("people.view") || manages || !ownWorkspaceMembership(me)) && (
        <Card title="Settings">
          {can("people.view") && <ListRow title="People" subtitle="Invite and manage people" onClick={() => navigate("/people")} />}
          {manages && (
            <ListRow
              title={settings}
              subtitle={selfManaged ? "The names your workspace and listings go by" : "Your agency's details and what your listings show"}
              onClick={() => navigate("/settings/agency")}
            />
          )}
          {manages && <ListRow title="Get started" subtitle="The steps to set up your workspace" onClick={() => navigate("/get-started")} />}
          {!ownWorkspaceMembership(me) && (
            <ListRow title="Manage my own properties" subtitle="Let and manage your own properties" onClick={() => navigate("/start-workspace")} />
          )}
        </Card>
      )}
      <Button variant="secondary" className="w-full" loading={logout.isPending} onClick={() => logout.mutate()}>
        Log out
      </Button>
    </div>
  );
}
