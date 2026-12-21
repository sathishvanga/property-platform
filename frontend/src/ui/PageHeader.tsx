import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Icon } from "@/layout/Icon";

export function PageHeader({ title, subtitle, back, actions }: { title: string; subtitle?: string; back?: string; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-start gap-3">
      {back && (
        <Link to={back} aria-label="Back" className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-line bg-white text-navy hover:bg-surface print:hidden">
          <Icon name="chevronLeft" />
        </Link>
      )}
      <div className="min-w-0 flex-1">
        <h1 className="text-2xl font-bold text-navy [overflow-wrap:anywhere]">{title}</h1>
        {subtitle && <p className="text-sm text-body [overflow-wrap:anywhere]">{subtitle}</p>}
      </div>
      {actions && <div className="flex w-full flex-wrap gap-2 md:w-auto">{actions}</div>}
    </div>
  );
}
