import type { BadgeTone } from "@/ui";

export const MAX_REFERENCE = 100;
export const MAX_NOTE = 500;
export const MAX_AMOUNT_PENCE = 100_000_000;
export const AMOUNT_MESSAGE = "Enter an amount between £0.01 and £1,000,000";

export const KIND_LABELS: Record<string, string> = {
  charge: "Rent due",
  opening_owed: "Owed before tracking",
  opening_credit: "Paid ahead before tracking",
  payment: "Payment",
  debit: "Extra charge",
  credit: "Credit",
};

export const METHOD_LABELS: Record<string, string> = {
  bank_transfer: "Bank transfer",
  standing_order: "Standing order",
  cash: "Cash",
  cheque: "Cheque",
  card: "Card",
  other: "Other",
};

export const METHOD_OPTIONS = [
  { value: "", label: "Choose how it was paid" },
  ...Object.entries(METHOD_LABELS).map(([value, label]) => ({ value, label })),
];

export const STATUS: Record<string, { label: string; tone: BadgeTone }> = {
  paid: { label: "Paid", tone: "green" },
  part_paid: { label: "Part paid", tone: "amber" },
  due: { label: "Due", tone: "blue" },
  overdue: { label: "Overdue", tone: "red" },
};

/** Credits (payments, credits, paid ahead) reduce the balance; everything else adds to it. */
export function isCredit(kind: string): boolean {
  return kind === "payment" || kind === "credit" || kind === "opening_credit";
}
