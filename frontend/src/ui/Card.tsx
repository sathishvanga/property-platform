import { useId, type ReactNode } from "react";

export function Card({ title, children, className = "" }: { title?: string; children: ReactNode; className?: string }) {
  const headingId = useId();
  return (
    <section aria-labelledby={title ? headingId : undefined} className={`min-w-0 [overflow-wrap:anywhere] rounded-card border border-line bg-white p-4 ${className}`}>
      {title && <h2 id={headingId} className="mb-3 text-base font-semibold text-navy">{title}</h2>}
      {children}
    </section>
  );
}
