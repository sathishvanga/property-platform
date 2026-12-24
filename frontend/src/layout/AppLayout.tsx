import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { MessagesBadge } from "@/pages/messages/MessagesBadge";
import { NotificationBell } from "@/pages/notifications/NotificationBell";
import { ViewingsBadge } from "@/pages/viewings/ViewingsBadge";
import { Icon } from "./Icon";
import { MOBILE_TABS, ROLE_LABELS, SIDEBAR, initials, roleGroup } from "./nav";
import { WorkspaceBanner } from "./WorkspaceBanner";

export function AppLayout() {
  const { me, role, activeMembership, can } = useAuth();
  const group = roleGroup(role);
  const sidebar = SIDEBAR[group].filter((i) => !i.permission || can(i.permission));
  const tabs = MOBILE_TABS[group].filter((i) => !i.permission || can(i.permission));
  return (
    <div className="min-h-screen md:flex">
      <aside className="hidden w-64 shrink-0 flex-col bg-navy p-4 text-white md:flex print:hidden">
        <div className="mb-6 flex items-center gap-3 px-2">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary"><Icon name="home" /></div>
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold">{activeMembership?.agency_name}</p>
            <p className="text-xs text-white/60">{ROLE_LABELS[role ?? ""] ?? ""}</p>
          </div>
        </div>
        <nav aria-label="Main" className="flex flex-col gap-1">
          {sidebar.map((item) => (
            <NavLink
              key={item.to + item.label}
              to={item.to}
              className={({ isActive }) => `flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium ${isActive ? "bg-white/10 text-white" : "text-white/70 hover:bg-white/5"}`}
            >
              <Icon name={item.icon} />
              {item.label}
              {item.badge === "viewings" && <ViewingsBadge />}
              {item.badge === "messages" && <MessagesBadge />}
            </NavLink>
          ))}
        </nav>
      </aside>

      <div className="flex min-h-screen min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between px-5 pb-2 pt-6 md:px-8 print:hidden">
          <p className="truncate text-sm font-semibold text-body">{activeMembership?.agency_name}</p>
          <div className="flex shrink-0 items-center gap-2">
            <NotificationBell />
            <NavLink to="/profile" aria-label="Profile" className="flex h-10 w-10 items-center justify-center rounded-full bg-primary text-sm font-bold text-white">
              {initials(me?.user.full_name ?? "")}
            </NavLink>
          </div>
        </header>
        <WorkspaceBanner />
        <main className="mx-auto w-full max-w-5xl flex-1 px-5 pb-28 md:px-8 md:pb-10">
          <Outlet />
        </main>
      </div>

      <nav aria-label="Tabs" className="fixed inset-x-0 bottom-0 z-40 flex border-t border-line bg-white pb-[env(safe-area-inset-bottom)] md:hidden print:hidden">
        {tabs.map((item) => (
          <NavLink
            key={item.to + item.label}
            to={item.to}
            className={({ isActive }) => `flex flex-1 flex-col items-center gap-1 py-2 text-[11px] font-semibold ${isActive ? "text-primary" : "text-body"}`}
          >
            <Icon name={item.icon} />
            {item.label}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
