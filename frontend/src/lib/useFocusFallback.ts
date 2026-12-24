import { useEffect, useRef, type RefObject } from "react";

const SETTLE_MS = 50;

/** When a dialog or a menu has closed and the control that opened it is gone (its row left the
 * list, its button became another one), focus would fall to the page body and a keyboard or
 * screen reader user would be left nowhere. This puts it on `target` instead: something that
 * stays, such as the list the row was in. `target` needs `tabIndex={-1}`. */
export function useFocusFallback(open: boolean, target: RefObject<HTMLElement>): void {
  const wasOpen = useRef(false);
  useEffect(() => {
    const closed = !open && wasOpen.current;
    wasOpen.current = open;
    if (!closed) return;
    const rescue = () => {
      if (document.activeElement === document.body) target.current?.focus();
    };
    rescue();
    // Looked at once more: the query cache tells the page about new data a moment later, so the
    // button can still be there when the dialog closes, take the focus, and only then go.
    const later = window.setTimeout(rescue, SETTLE_MS);
    return () => window.clearTimeout(later);
  }, [open, target]);
}

/** The same for a message that has just appeared (`shown` is what it is about, or nothing): when
 * the button that was pressed has gone with its row, focus goes to the message, not the body.
 * `target` is the message and needs `tabIndex={-1}`. */
export function useFocusMessage(shown: unknown, target: RefObject<HTMLElement>): void {
  useEffect(() => {
    if (shown && document.activeElement === document.body) target.current?.focus();
  }, [shown, target]);
}
