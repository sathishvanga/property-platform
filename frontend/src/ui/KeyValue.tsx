import type { ReactNode } from "react";

export function KeyValue({ rows }: { rows: { label: string; value: ReactNode }[] }) {
  return (
    <dl className="divide-y divide-surface">
      {rows.map((r) => (
        <div key={r.label} className="flex items-center justify-between gap-4 py-2.5 text-sm">
          <dt className="shrink-0 text-body">{r.label}</dt>
          <dd className="min-w-0 text-right font-semibold text-navy [overflow-wrap:anywhere]">{r.value}</dd>
        </div>
      ))}
    </dl>
  );
}
