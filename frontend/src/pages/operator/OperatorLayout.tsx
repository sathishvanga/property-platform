import { useMutation } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { externalRedirect } from "@/auth/externalRedirect";
import { AppHeader } from "@/layout/AppHeader";
import { HeaderSlotProvider } from "@/layout/HeaderSlot";
import { Icon } from "@/layout/Icon";
import { OPERATOR_SIDEBAR } from "@/layout/nav";
import { Button, useToast } from "@/ui";
import { NotFound } from "../NotFound";

/** The platform operator's console: agencies, reports, listings, accounts and its own record;
 * never a workspace's records (spec 12, D30). On a small screen the menu sits behind one
 * button, so seven items do not push the page down or scroll sideways. */
export function OperatorLayout() {
  const { me, isOperator, canOperate, logout } = useAuth();
  const toast = useToast();
  const menuId = useId();
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const main = useRef<HTMLElement>(null);
  const wasOpen = useRef(false);
  wasOpen.current = open;
  // Choosing a page closes the menu. On a phone that hides the link that was pressed, so focus
  // would be lost: it goes to the page that was opened.
  useEffect(() => {
    if (wasOpen.current) main.current?.focus();
    setOpen(false);
  }, [pathname]);
  const signOut = useMutation({
    mutationFn: logout,
    onSuccess: (url) => externalRedirect.go(url),
    onError: () => toast.show("Could not log out, please try again", "error"),
  });
  if (!isOperator) return <NotFound />;
  const items = OPERATOR_SIDEBAR.filter((i) => !i.permission || canOperate(i.permission));
  return (
    <div className="min-h-screen md:flex">
      <aside className="top-bar sticky top-0 z-40 flex max-h-dvh shrink-0 flex-col overflow-y-auto bg-navy px-4 py-2 text-white md:z-auto md:h-dvh md:w-60 md:py-4 print:hidden">
        <div className="flex items-center gap-3 px-2 md:mb-6">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary"><Icon name="shield" /></div>
          <p className="min-w-0 flex-1 text-sm font-semibold">Platform operator</p>
          <button
            type="button"
            aria-expanded={open}
            aria-controls={menuId}
            onClick={() => setOpen((o) => !o)}
            className="inline-flex h-11 items-center rounded-xl border border-white/20 px-4 text-sm font-semibold text-white hover:bg-white/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-white/60 md:hidden"
          >
            Menu
          </button>
        </div>
        <nav id={menuId} aria-label="Operator" className={`${open ? "mt-3 flex" : "hidden"} flex-col gap-1 md:mt-0 md:flex`}>
          {items.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) => `flex min-h-11 items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium ${isActive ? "bg-white/10 text-white" : "text-white/70 hover:bg-white/5"}`}
            >
              <Icon name={item.icon} />
              {item.label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <div className="flex min-h-screen min-w-0 flex-1 flex-col">
        <AppHeader
          onSlot={setSlot}
          end={
            <>
              {me?.active_membership_id && <NavLink to="/home" className="inline-flex min-h-11 items-center text-sm font-semibold text-primary">Back to the app</NavLink>}
              <Button variant="secondary" loading={signOut.isPending} onClick={() => signOut.mutate()}>Log out</Button>
            </>
          }
        />
        <main ref={main} tabIndex={-1} className="mx-auto w-full max-w-7xl flex-1 px-5 pb-10 pt-5 outline-none md:px-8">
          <p className="mb-3 truncate text-sm text-body print:hidden">Signed in as {me?.user.email}</p>
          <HeaderSlotProvider value={slot}>
            <Outlet />
          </HeaderSlotProvider>
        </main>
      </div>
    </div>
  );
}
