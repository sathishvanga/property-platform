import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { ApiError } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { externalRedirect } from "@/auth/externalRedirect";
import { isOwnWorkspace, membershipTitle, ownWorkspaceMembership } from "@/auth/workspace";
import { ROLE_LABELS } from "@/layout/nav";
import { NotificationSettings } from "@/pages/notifications/NotificationSettings";
import { Button, Card, KeyValue, ListRow, useToast } from "@/ui";

export function Profile() {
  const { me, activeMembership, switchMembership, logout: signOut, can, isOperator } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();

  const switchTo = useMutation({
    mutationFn: switchMembership,
    onSuccess: async (_d, membershipId) => {
      const target = me?.memberships.find((m) => m.id === membershipId);
      const role = target?.role ?? "";
      toast.show(target && isOwnWorkspace(target) ? "Now viewing your properties" : `Now viewing as ${ROLE_LABELS[role] ?? role}`);
      navigate("/home");
    },
    onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not switch role", "error"),
  });

  const logout = useMutation({
    mutationFn: signOut,
    onSuccess: (logoutUrl) => externalRedirect.go(logoutUrl),
    onError: () => toast.show("Could not log out, please try again", "error"),
  });

  if (!me) return null;
  const others = me.memberships.filter((m) => m.id !== me.active_membership_id);

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold text-navy">Profile</h1>
      <Card>
        <KeyValue
          rows={[
            { label: "Name", value: me.user.full_name || "-" },
            { label: "Email", value: me.user.email },
            { label: "Role", value: ROLE_LABELS[activeMembership?.role ?? ""] ?? "-" },
            { label: "Organisation", value: activeMembership?.agency_name ?? "-" },
          ]}
        />
      </Card>
      <NotificationSettings />
      {others.length > 0 && (
        <Card title="Switch role">
          {others.map((m) => (
            <ListRow
              key={m.id}
              title={membershipTitle(m)}
              subtitle={isOwnWorkspace(m) ? m.agency_name : undefined}
              onClick={() => switchTo.mutate(m.id)}
            />
          ))}
        </Card>
      )}
      {isOperator && (
        <Card title="Platform">
          <ListRow title="Operator area" subtitle="Reports and listings on the marketplace" onClick={() => navigate("/operator/reports")} />
        </Card>
      )}
      {(can("people.view") || !ownWorkspaceMembership(me)) && (
        <Card title="Settings">
          {can("people.view") && <ListRow title="People" subtitle="Invite and manage people" onClick={() => navigate("/people")} />}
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
