import type { ReactNode } from "react";

export function Card({ title, children, className = "" }: { title?: string; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-card border border-line bg-white p-4 ${className}`}>
      {title && <h2 className="mb-3 text-base font-semibold text-navy">{title}</h2>}
      {children}
    </section>
  );
}
