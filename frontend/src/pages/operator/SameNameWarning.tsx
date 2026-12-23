import { Icon } from "@/layout/Icon";

/** Another workspace advertising under the same name is the thing to check before approving. */
export function SameNameWarning({ count, className = "" }: { count: number; className?: string }) {
  if (count <= 0) return null;
  return (
    <p role="note" className={`flex gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-body ${className}`}>
      <Icon name="alert" className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
      <span>
        <strong className="font-semibold text-navy">{`${count} other ${count === 1 ? "workspace uses" : "workspaces use"} this name on listings.`}</strong> Check before approving.
      </span>
    </p>
  );
}
