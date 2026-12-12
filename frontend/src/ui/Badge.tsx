import type { ReactNode } from "react";

const TONES = {
  gray: "bg-gray-100 text-gray-700",
  purple: "bg-purple-50 text-purple-700",
  amber: "bg-amber-50 text-warning",
  blue: "bg-primary-soft text-primary-dark",
  red: "bg-red-50 text-red-700",
  green: "bg-green-50 text-success",
} as const;

export type BadgeTone = keyof typeof TONES;

export function Badge({ tone, children }: { tone: BadgeTone; children: ReactNode }) {
  return <span className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${TONES[tone]}`}>{children}</span>;
}
