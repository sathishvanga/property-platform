import { useEffect, useRef, type ReactNode } from "react";

/** The header that stays on the screen. The page draws its title, tabs and filters in it (see
 * HeaderSlot), so its height differs by page: it is kept in a CSS variable for what sits right
 * under it (a list's headings) and for where a focused field stops. */
export function AppHeader({ onSlot, end }: { onSlot: (el: HTMLElement | null) => void; end: ReactNode }) {
  const header = useRef<HTMLElement>(null);
  const corner = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = header.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const root = document.documentElement;
    const watch = new ResizeObserver(() => {
      root.style.setProperty("--header-height", `${el.offsetHeight}px`);
      root.style.setProperty("--header-end", `${(corner.current?.offsetWidth ?? 0) + 12}px`);
    });
    watch.observe(el);
    if (corner.current) watch.observe(corner.current);
    return () => {
      watch.disconnect();
      root.style.removeProperty("--header-height");
      root.style.removeProperty("--header-end");
    };
  }, []);
  return (
    <header ref={header} className="app-header sticky top-[var(--top-bar)] z-30 border-b border-line bg-white">
      <div className="relative mx-auto min-h-[68px] w-full max-w-7xl px-5 py-3 md:px-8">
        <div ref={onSlot} />
        {/* Beside the title, which leaves room for it (--header-end); tabs and filters below use the whole width. */}
        <div ref={corner} className="absolute right-5 top-3 flex items-center gap-2 md:right-8 print:hidden">{end}</div>
      </div>
    </header>
  );
}
