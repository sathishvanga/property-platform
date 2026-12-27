import { useEffect, useId, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";

const FOCUSABLE = 'a[href], button, input, select, textarea, [tabindex]:not([tabindex="-1"])';

/** Where focus starts: the first control, except that a group of radio buttons is entered on the
 * choice that is made, as a keyboard enters it, never on a choice that is not. */
function firstStop(items: HTMLElement[]): HTMLElement | undefined {
  const first = items[0];
  if (!(first instanceof HTMLInputElement) || first.type !== "radio" || first.checked) return first;
  return items.find((el) => el instanceof HTMLInputElement && el.type === "radio" && el.name === first.name && el.checked) ?? first;
}

/** `form` marks a dialog that holds typed text (a reason, a name): a click outside it does not
 * close it, so a slip of the thumb never throws away what was typed. Escape and its own buttons
 * still close it.
 *
 * `panel` is for a form of several fields: it opens at the side (the whole screen on a phone), and
 * its title and buttons stay in view while the form scrolls. */
export function Dialog({
  open, title, children, onClose, actions, form = false, panel: side = false,
}: { open: boolean; title: string; children: ReactNode; onClose: () => void; actions?: ReactNode; form?: boolean; panel?: boolean }) {
  const titleId = useId();
  const panelRef = useRef<HTMLDivElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return;
    const previous = document.activeElement as HTMLElement | null;
    const pageOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const panel = panelRef.current;
    const focusables = () =>
      Array.from(panel?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? []).filter((el) => !el.hasAttribute("disabled"));
    (firstStop(focusables()) ?? panel)?.focus();

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onCloseRef.current();
        return;
      }
      if (e.key !== "Tab" || !panel) return;
      const items = focusables();
      if (items.length === 0) {
        e.preventDefault();
        panel.focus();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      if (e.shiftKey && (active === first || active === panel || !panel.contains(active))) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (active === last || !panel.contains(active))) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = pageOverflow;
      previous?.focus();
    };
  }, [open]);
  if (!open) return null;
  // On the body: inside a spaced parent the backdrop would take its top margin.
  return createPortal(
    <div className={`fixed inset-0 z-50 flex bg-navy/40 ${side ? "justify-end" : "items-end justify-center p-4 md:items-center"}`} onClick={form || side ? undefined : onClose}>
      <div ref={panelRef} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby={titleId} className={`flex w-full flex-col bg-white outline-none ${side ? "h-dvh max-w-lg p-5 pb-0 md:p-6 md:pb-0" : "max-h-[calc(100dvh-2rem)] max-w-md rounded-card p-5"}`} onClick={(e) => e.stopPropagation()}>
        <h2 id={titleId} className="shrink-0 text-lg font-bold text-navy [overflow-wrap:anywhere]">{title}</h2>
        <div className={`min-h-0 flex-1 overflow-y-auto overscroll-contain text-sm text-body ${side ? "panel-body mt-4" : "mt-2"}`}>{children}</div>
        {actions && <div className={`flex shrink-0 justify-end gap-2 ${side ? "-mx-5 border-t border-line px-5 py-4 md:-mx-6 md:px-6" : "mt-5"}`}>{actions}</div>}
      </div>
    </div>,
    document.body,
  );
}
