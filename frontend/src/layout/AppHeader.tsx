import { useEffect, useRef, type ReactNode } from "react";

/** The header that stays on the screen. The page draws its title, tabs and filters in it (see
 * HeaderSlot), so its height differs by page: it is kept in a CSS variable for what sits right
 * under it (a list's headings) and for where a focused field stops. */
export function AppHeader({ onSlot, end }: { onSlot: (el: HTMLElement | null) => void; end: ReactNode }) {
  const header = useRef<HTMLElement>(null);
  useEffect(() => {
    const el = header.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const root = document.documentElement;
    const watch = new ResizeObserver(() => root.style.setProperty("--header-height", `${el.offsetHeight}px`));
    watch.observe(el);
    return () => {
      watch.disconnect();
      root.style.removeProperty("--header-height");
    };
  }, []);
  return (
    <header ref={header} className="app-header sticky top-0 z-30 border-b border-line bg-white">
      <div className="mx-auto flex w-full max-w-7xl items-start gap-3 px-5 py-3 md:px-8">
        <div ref={onSlot} className="min-w-0 flex-1" />
        <div className="flex shrink-0 items-center gap-2 print:hidden">{end}</div>
      </div>
    </header>
  );
}
