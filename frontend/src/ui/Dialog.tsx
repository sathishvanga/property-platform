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
 * still close it. */
export function Dialog({
  open, title, children, onClose, actions, form = false,
}: { open: boolean; title: string; children: ReactNode; onClose: () => void; actions?: ReactNode; form?: boolean }) {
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
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-navy/40 p-4 md:items-center" onClick={form ? undefined : onClose}>
      <div ref={panelRef} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby={titleId} className="flex max-h-[calc(100dvh-2rem)] w-full max-w-md flex-col rounded-card bg-white p-5 outline-none" onClick={(e) => e.stopPropagation()}>
        <h2 id={titleId} className="shrink-0 text-lg font-bold text-navy [overflow-wrap:anywhere]">{title}</h2>
        <div className="mt-2 min-h-0 flex-1 overflow-y-auto overscroll-contain text-sm text-body">{children}</div>
        {actions && <div className="mt-5 flex shrink-0 justify-end gap-2">{actions}</div>}
      </div>
    </div>,
    document.body,
  );
}
