import { useId, useState, type ReactNode } from "react";
import { useWide, XL } from "@/lib/useWide";
import { Icon } from "@/layout/Icon";
import { Button } from "./Button";

/** A list's search box and filters, in the fixed header. Where a row of filters
 * does not fit (phones, tablets) they are behind one button that says how many are on, so they do not cover the list. */
export function FilterBar({ search, active = 0, children }: { search?: ReactNode; active?: number; children?: ReactNode }) {
  const wide = useWide(XL);
  const id = useId();
  const [open, setOpen] = useState(false);
  if (wide) {
    return (
      <div className="flex flex-wrap items-end gap-3">
        {search && <div className="min-w-64 flex-1">{search}</div>}
        {children && <div className="flex flex-wrap items-end gap-3 [&>*]:min-w-44">{children}</div>}
      </div>
    );
  }
  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        {search && <div className="min-w-0 flex-1">{search}</div>}
        {children && (
          <Button variant="secondary" aria-expanded={open} aria-controls={id} onClick={() => setOpen((o) => !o)}>
            <Icon name="sliders" className="h-4 w-4" />
            {active > 0 ? `Filters (${active})` : "Filters"}
          </Button>
        )}
      </div>
      {children && open && <div id={id} className="grid max-h-[45dvh] gap-3 overflow-y-auto md:grid-cols-3 md:items-end">{children}</div>}
    </div>
  );
}

export function SearchBox({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  return (
    <div className="relative">
      <Icon name="search" className="pointer-events-none absolute left-3 top-3 h-5 w-5 text-body" />
      <input
        type="search"
        aria-label={label}
        placeholder={label}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-11 w-full rounded-xl border border-line bg-white pl-10 pr-3 text-sm text-navy focus:outline-none focus:ring-2 focus:ring-primary/40"
      />
    </div>
  );
}
