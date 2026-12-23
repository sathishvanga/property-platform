import { Link } from "react-router-dom";
import { Button } from "./Button";

type Tab = { key: string; label: string; to: string };

/** The strip of tabs above a list. Each tab is a link, so a tab can be opened, kept and shared
 * by its address; the open one is marked for a screen reader, not by colour alone. */
export function TabLinks({ label, tabs, current }: { label: string; tabs: Tab[]; current: string }) {
  return (
    <nav aria-label={label} className="flex flex-wrap gap-x-2 border-b border-line">
      {tabs.map((tab) => {
        const open = tab.key === current;
        return (
          <Link
            key={tab.key}
            to={tab.to}
            aria-current={open ? "page" : undefined}
            className={`-mb-px inline-flex h-11 items-center border-b-2 px-3 text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 ${open ? "border-primary text-primary-dark" : "border-transparent text-body hover:border-line hover:text-navy"}`}
          >
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}

/** Previous and Next under a list, with "Page 2 of 3" between them. Nothing is drawn for a list
 * of one page. `onPage` is given the page to go to. */
export function Pager({ page, totalPages, onPage }: { page: number; totalPages: number; onPage: (page: number) => void }) {
  if (totalPages <= 1) return null;
  return (
    <nav aria-label="Pages" className="flex items-center justify-between gap-3">
      <Button variant="secondary" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        Previous
      </Button>
      <span className="text-sm text-body">{`Page ${page} of ${totalPages}`}</span>
      <Button variant="secondary" disabled={page >= totalPages} onClick={() => onPage(page + 1)}>
        Next
      </Button>
    </nav>
  );
}
