import { useEffect, useRef, type RefObject } from "react";

// Looked at more than once: new data can take a control away a moment after the dialog closed or
// the answer came, once the list or `/auth/me` has been read again.
const SETTLE_MS = [50, 400, 1500];

/** After an action whose button may go with what it was about (a notice, an invite card): if
 * focus has fallen to the page body, it goes to the page's main area. */
export function rescueFocus(): void {
  const rescue = () => {
    if (document.activeElement !== document.body) return;
    const main = document.querySelector("main");
    if (!main) return;
    if (!main.hasAttribute("tabindex")) main.tabIndex = -1;
    main.style.outline = "none";
    main.focus({ preventScroll: true });
  };
  SETTLE_MS.forEach((ms) => window.setTimeout(rescue, ms));
}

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
    const later = SETTLE_MS.map((ms) => window.setTimeout(rescue, ms));
    return () => later.forEach((id) => window.clearTimeout(id));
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
