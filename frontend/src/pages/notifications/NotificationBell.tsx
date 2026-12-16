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
