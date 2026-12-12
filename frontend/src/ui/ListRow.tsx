import type { ReactNode } from "react";

export function ListRow({ title, subtitle, right, onClick }: { title: string; subtitle?: string; right?: ReactNode; onClick?: () => void }) {
  const body = (
    <>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-semibold text-navy">{title}</span>
        {subtitle && <span className="block truncate text-xs text-body">{subtitle}</span>}
      </span>
      {right}
    </>
  );
  const cls = "flex w-full items-center gap-3 border-b border-surface px-1 py-3 text-left last:border-0";
  return onClick ? <button type="button" className={`${cls} hover:bg-surface`} onClick={onClick}>{body}</button> : <div className={cls}>{body}</div>;
}
