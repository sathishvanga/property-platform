import type { ReactNode } from "react";

export function EmptyState({ title, text, action }: { title: string; text?: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-card border border-dashed border-line bg-white p-8 text-center">
      <p className="font-semibold text-navy">{title}</p>
      {text && <p className="max-w-sm text-sm text-body">{text}</p>}
      {action}
    </div>
  );
}
