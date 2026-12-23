import type { ReactNode } from "react";
import { Icon, type IconName } from "@/layout/Icon";

const TONES = {
  info: { box: "border-primary/30 bg-primary-soft", icon: "text-primary-dark" },
  attention: { box: "border-amber-200 bg-amber-50", icon: "text-warning" },
  serious: { box: "border-red-200 bg-red-50", icon: "text-red-700" },
} as const;

export type NoticeTone = keyof typeof TONES;

/** A notice in the flow of a page: something the person should know before they carry on.
 * It is a labelled region, never a pop-up. The tone only supports the words. */
export function Notice({
  tone = "info", label, title, icon, children, actions, className = "",
}: { tone?: NoticeTone; label: string; title?: string; icon?: IconName; children?: ReactNode; actions?: ReactNode; className?: string }) {
  return (
    <section aria-label={label} className={`flex gap-3 rounded-card border p-4 ${TONES[tone].box} ${className}`}>
      {icon && <Icon name={icon} className={`mt-0.5 h-5 w-5 shrink-0 ${TONES[tone].icon}`} />}
      <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
        {title && <h2 className="text-base font-semibold text-navy">{title}</h2>}
        {children && <div className={`space-y-1 text-sm text-body ${title ? "mt-1" : ""}`}>{children}</div>}
        {actions && <div className="mt-3 flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
    </section>
  );
}
