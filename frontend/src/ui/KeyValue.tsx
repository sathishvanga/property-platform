import type { ReactNode } from "react";

/** Label and value rows. `nowrap` keeps a short value such as an amount on one line (the label
 * wraps instead), so "£8,500" never breaks in the middle on a narrow screen. */
export function KeyValue({ rows }: { rows: { label: string; value: ReactNode; nowrap?: boolean }[] }) {
  return (
    <dl className="divide-y divide-surface">
      {rows.map((r) => (
        <div key={r.label} className="flex items-center justify-between gap-4 py-2.5 text-sm">
          <dt className={r.nowrap ? "min-w-0 text-body" : "shrink-0 text-body"}>{r.label}</dt>
          <dd className={r.nowrap ? "shrink-0 whitespace-nowrap text-right font-semibold text-navy" : "min-w-0 text-right font-semibold text-navy [overflow-wrap:anywhere]"}>
            {r.value}
          </dd>
        </div>
      ))}
    </dl>
  );
}
