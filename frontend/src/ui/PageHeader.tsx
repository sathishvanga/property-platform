import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { useWide } from "@/lib/useWide";
import { useHeaderSlot } from "@/layout/HeaderSlot";
import { Icon } from "@/layout/Icon";

type Props = {
  title: string;
  subtitle?: string;
  back?: string;
  /** Next to the title, for example the status. */
  badge?: ReactNode;
  actions?: ReactNode;
  /** Tabs and filters: they stay in view with the title while the page scrolls. */
  children?: ReactNode;
};

/** The page's title, its actions and its tabs or filters. Inside the app it is drawn in the fixed
 * header. On a phone the actions stay in the page, so the fixed part never covers half the screen. */
export function PageHeader({ title, subtitle, back, badge, actions, children }: Props) {
  const slot = useHeaderSlot();
  const wide = useWide();
  const inShell = slot !== undefined;
  const actionsInPage = inShell && !wide;
  const header = (
    <>
      <div className={`flex min-w-0 flex-wrap items-center gap-3 ${inShell ? "pr-[var(--header-end,7rem)] print:pr-0" : ""}`}>
        {back && (
          <Link to={back} aria-label="Back" className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-line bg-white text-navy hover:bg-surface print:hidden">
            <Icon name="chevronLeft" />
          </Link>
        )}
        <div className="min-w-0 flex-1 md:basis-56">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h1 className="text-xl font-bold leading-7 text-navy [overflow-wrap:anywhere] md:text-2xl md:leading-8">{title}</h1>
            {badge}
          </div>
          {subtitle && <p className="text-sm text-body [overflow-wrap:anywhere]">{subtitle}</p>}
        </div>
        {actions && !actionsInPage && <div className="flex flex-wrap gap-2">{actions}</div>}
      </div>
      {children && <div className="mt-3 space-y-3 print:hidden">{children}</div>}
    </>
  );
  if (!inShell) return <div>{header}</div>;
  return (
    <>
      {slot && createPortal(header, slot)}
      {actions && actionsInPage && <div className="flex flex-wrap gap-2 print:hidden">{actions}</div>}
    </>
  );
}
