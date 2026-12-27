import { useMutation } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";
import { errorText } from "@/api/errors";
import { afterSignOut } from "@/auth/afterSignOut";
import { useAuth } from "@/auth/AuthProvider";
import { externalRedirect } from "@/auth/externalRedirect";
import { Button, Card, useToast } from "@/ui";

const WORK_ROLES = new Set(["agency_admin", "agency_staff"]);

/** Agency admins, staff and platform operators apply and ask to view with a personal account
 * (spec 12, D96). The API refuses them too. */
export function useIsWorkAccount(): boolean {
  const { me, isOperator } = useAuth();
  return isOperator || (me?.memberships.some((m) => WORK_ROLES.has(m.role)) ?? false);
}

export function WorkAccountCard({ slug }: { slug: string }) {
  const { me, logout } = useAuth();
  const { hash } = useLocation();
  const toast = useToast();
  const change = useMutation({
    mutationFn: logout,
    onMutate: () => afterSignOut.remember(`/apply/${slug}${hash === "#viewing" ? hash : ""}`),
    onSuccess: (logoutUrl) => externalRedirect.go(logoutUrl),
    onError: (e) => {
      afterSignOut.forget();
      toast.show(errorText(e, "Could not sign you out. Please try again."), "error");
    },
  });
  return (
    <Card title="Use a personal account">
      <p className="text-sm text-body">
        You are signed in with a work account, <span className="break-all font-semibold text-navy">{me?.user.email}</span>. To request a viewing or apply for a home, use a personal account.
      </p>
      <Button className="mt-3 w-full md:w-auto" loading={change.isPending || change.isSuccess} onClick={() => change.mutate()}>Use a different account</Button>
    </Card>
  );
}
