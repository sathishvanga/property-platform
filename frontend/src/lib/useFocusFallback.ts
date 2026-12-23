import { useEffect, useRef, type RefObject } from "react";

/** When a dialog or a menu has closed and the control that opened it is gone (its row left the
 * list, its button became another one), focus would fall to the page body and a keyboard or
 * screen reader user would be left nowhere. This puts it on `target` instead: something that
 * stays, such as the list the row was in. `target` needs `tabIndex={-1}`. */
export function useFocusFallback(open: boolean, target: RefObject<HTMLElement>): void {
  const wasOpen = useRef(false);
  useEffect(() => {
    if (!open && wasOpen.current && document.activeElement === document.body) target.current?.focus();
    wasOpen.current = open;
  }, [open, target]);
}
