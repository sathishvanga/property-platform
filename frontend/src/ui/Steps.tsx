export type Step = { title: string; note?: string; state: "done" | "now" | "later" };

const WORDS = { done: "Done", now: "Now", later: "Later" };
const LINE = { done: "border-success", now: "border-primary", later: "border-line" };

/** Where something is, who has it and what comes next: across on a wide screen, down on a phone. */
export function Steps({ label, steps }: { label: string; steps: Step[] }) {
  return (
    <ol aria-label={label} className="md:flex md:gap-1">
      {steps.map((s) => (
        <li
          key={s.title}
          aria-current={s.state === "now" ? "step" : undefined}
          className={`border-l-4 px-3 pb-3 text-sm md:flex-1 md:border-l-0 md:border-t-4 md:px-0 md:pb-0 md:pr-3 md:pt-2 ${LINE[s.state]}`}
        >
          <span className={s.state === "now" ? "font-semibold text-navy" : s.state === "done" ? "text-navy" : "text-body"}>{s.title}</span>
          <span className="sr-only">{` (${WORDS[s.state]})`}</span>
          {s.note && <span className="block text-[13px] text-body">{s.note}</span>}
        </li>
      ))}
    </ol>
  );
}
