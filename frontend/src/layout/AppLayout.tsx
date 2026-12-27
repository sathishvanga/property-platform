import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { MessagesBadge } from "@/pages/messages/MessagesBadge";
import { NotificationBell } from "@/pages/notifications/NotificationBell";
import { ViewingsBadge } from "@/pages/viewings/ViewingsBadge";
import { Dialog } from "@/ui/Dialog";
import { AppHeader } from "./AppHeader";
import { HeaderSlotProvider } from "./HeaderSlot";
import { Icon } from "./Icon";
import { MOBILE_TABS, ROLE_LABELS, SIDEBAR, initials, roleGroup, type NavItem } from "./nav";
import { TenancyStarted } from "./TenancyStarted";
import { WorkspaceBanner } from "./WorkspaceBanner";

function ItemBadge({ item }: { item: NavItem }) {
  if (item.badge === "viewings") return <ViewingsBadge />;
  if (item.badge === "messages") return <MessagesBadge />;
  return null;
}

export function AppLayout() {
  const { me, role, activeMembership, can } = useAuth();
  const { pathname } = useLocation();
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const [more, setMore] = useState(false);
  useEffect(() => setMore(false), [pathname]);
  const group = roleGroup(role);
  const allowed = (i: NavItem) => !i.permission || can(i.permission);
  const groups = SIDEBAR[group].map((g) => ({ ...g, items: g.items.filter(allowed) })).filter((g) => g.items.length > 0);
  const tabs = MOBILE_TABS[group].filter(allowed);
  const inTabs = tabs.some((t) => pathname === t.to || pathname.startsWith(`${t.to}/`));
  // An applicant's four pages are all on the bar already.
  const hasMore = groups.reduce((n, g) => n + g.items.length, 0) > tabs.length;
  return (
    <div className="min-h-screen md:flex">
      <aside className="sticky top-0 hidden h-dvh w-60 shrink-0 flex-col bg-navy px-3 py-4 text-white md:flex print:hidden">
        <div className="mb-3 flex items-center gap-3 px-2">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary"><Icon name="home" /></div>
          <div className="min-w-0">
            <p className="line-clamp-3 text-sm font-semibold leading-snug [overflow-wrap:anywhere]" title={activeMembership?.agency_name}>{activeMembership?.agency_name}</p>
            <p className="text-xs text-white/70">{ROLE_LABELS[role ?? ""] ?? ""}</p>
          </div>
        </div>
        <nav aria-label="Main" className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
          {groups.map((g) => (
            <div key={g.heading ?? ""} className="mb-2">
              {g.heading && <p className="px-3 pb-1 pt-2 text-xs font-semibold text-white/60">{g.heading}</p>}
              {g.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) => `flex min-h-9 items-center gap-3 rounded-lg px-3 py-1.5 text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-white/70 ${isActive ? "bg-white/15 text-white" : "text-white/80 hover:bg-white/5"}`}
                >
                  <Icon name={item.icon} />
                  {item.label}
                  <ItemBadge item={item} />
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
      </aside>

      <div className="flex min-h-screen min-w-0 flex-1 flex-col">
        <AppHeader
          onSlot={setSlot}
          end={
            <>
              <NotificationBell />
              <NavLink to="/profile" aria-label="Profile" className="flex h-11 w-11 items-center justify-center rounded-full bg-primary text-sm font-bold text-white">
                {initials(me?.user.full_name ?? "") || <Icon name="user" />}
              </NavLink>
            </>
          }
        />
        <HeaderSlotProvider value={slot}>
          <WorkspaceBanner />
          <main className="mx-auto w-full max-w-7xl flex-1 px-5 pb-28 pt-5 md:px-8 md:pb-10">
            <TenancyStarted />
            <Outlet />
          </main>
        </HeaderSlotProvider>
      </div>

      <nav aria-label="Tabs" className="fixed inset-x-0 bottom-0 z-40 flex border-t border-line bg-white pb-[env(safe-area-inset-bottom)] md:hidden print:hidden">
        {tabs.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            className={({ isActive }) => `relative flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 text-[11px] font-semibold ${isActive ? "text-primary-dark" : "text-body"}`}
          >
            <Icon name={item.icon} />
            {item.label}
            {item.badge && <span className="absolute right-2 top-1"><ItemBadge item={item} /></span>}
          </NavLink>
        ))}
        {hasMore && (
          <button
            type="button"
            aria-haspopup="dialog"
            onClick={() => setMore(true)}
            className={`flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 text-[11px] font-semibold ${inTabs ? "text-body" : "text-primary-dark"}`}
          >
            <Icon name="menu" />
            More
          </button>
        )}
      </nav>
      <Dialog open={more} panel title="All pages" onClose={() => setMore(false)} actions={<button type="button" className="h-11 rounded-xl border border-line px-4 text-sm font-semibold text-navy" onClick={() => setMore(false)}>Close</button>}>
        <nav aria-label="All pages">
          {groups.map((g) => (
            <div key={g.heading ?? ""} className="mb-3">
              {g.heading && <p className="pb-1 text-xs font-semibold text-body">{g.heading}</p>}
              {g.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  onClick={() => setMore(false)}
                  className={({ isActive }) => `flex min-h-11 items-center gap-3 rounded-lg px-2 text-sm font-semibold ${isActive ? "bg-primary-soft text-primary-dark" : "text-navy"}`}
                >
                  <Icon name={item.icon} />
                  {item.label}
                  <ItemBadge item={item} />
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
      </Dialog>
    </div>
  );
}
