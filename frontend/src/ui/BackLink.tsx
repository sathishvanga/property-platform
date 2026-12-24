import { Link } from "react-router-dom";
import { Icon } from "@/layout/Icon";

/** The way out of a page that has no menu around it. */
export function BackLink({ to }: { to: string }) {
  return (
    <Link to={to} aria-label="Back" className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-line bg-white text-navy hover:bg-surface">
      <Icon name="chevronLeft" />
    </Link>
  );
}
