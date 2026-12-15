import { useMutation } from "@tanstack/react-query";
import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { externalRedirect } from "@/auth/externalRedirect";
import { Icon } from "@/layout/Icon";
import { OPERATOR_SIDEBAR } from "@/layout/nav";
import { Button, useToast } from "@/ui";
import { NotFound } from "../NotFound";

/** The platform operator's area: reports and listings only, never agency data (spec 7.5). */
export function OperatorLayout() {
  const { me, isOperator, canOperate, logout } = useAuth();
  const toast = useToast();
  const signOut = useMutation({
    mutationFn: logout,
    onSuccess: (url) => externalRedirect.go(url),
    onError: () => toast.show("Could not log out, please try again", "error"),
  });
  if (!isOperator) return <NotFound />;
  const items = OPERATOR_SIDEBAR.filter((i) => !i.permission || canOperate(i.permission));
  return (
    <div className="min-h-screen md:flex">
      <aside className="flex shrink-0 flex-col bg-navy p-4 text-white md:w-64">
        <div className="mb-6 flex items-center gap-3 px-2">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary"><Icon name="shield" /></div>
          <p className="text-sm font-semibold">Platform operator</p>
        </div>
        <nav aria-label="Operator" className="flex flex-row gap-1 md:flex-col">
          {items.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) => `flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium ${isActive ? "bg-white/10 text-white" : "text-white/70 hover:bg-white/5"}`}
            >
              <Icon name={item.icon} />
              {item.label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <div className="flex min-h-screen flex-1 flex-col">
        <header className="flex items-center justify-between gap-3 px-5 pb-2 pt-6 md:px-8">
          <p className="truncate text-sm font-semibold text-body">{me?.user.email}</p>
          <div className="flex gap-2">
            {me?.active_membership_id && <NavLink to="/home" className="text-sm font-semibold text-primary">Back to the app</NavLink>}
            <Button variant="secondary" loading={signOut.isPending} onClick={() => signOut.mutate()}>Log out</Button>
          </div>
        </header>
        <main className="mx-auto w-full max-w-5xl flex-1 px-5 pb-10 md:px-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
