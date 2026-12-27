import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Icon, type IconName } from "@/layout/Icon";

export function LinkRow({ to, icon, title, lines, badge }: { to: string; icon: IconName; title: string; lines: string[]; badge?: ReactNode }) {
  return (
    <Link to={to} className="flex items-center gap-3 px-1 py-3 hover:bg-surface focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/40">
      <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-xl bg-primary-soft text-primary-dark" aria-hidden>
        <Icon name={icon} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-semibold text-navy [overflow-wrap:anywhere]">{title}</span>
        {lines.map((line, i) => (
          <span key={`${i}-${line}`} className="block text-xs text-body [overflow-wrap:anywhere]">{line}</span>
        ))}
        {badge && <span className="mt-1 block">{badge}</span>}
      </span>
      <Icon name="chevronRight" className="h-4 w-4 shrink-0 text-body" />
    </Link>
  );
}
