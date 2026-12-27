import { useContext, useEffect, useRef, useState } from "react";
import { UNSAFE_NavigationContext, useLocation } from "react-router-dom";

const TRAP = "leaveGuard";
const onTrap = () => (window.history.state as Record<string, unknown> | null)?.[TRAP] === true;

/** Asks "Leave without saving?" before the person leaves unsaved changes.
 * The app uses BrowserRouter, so there is no `useBlocker`. Instead:
 * - links and `navigate()` anywhere in the app go through the router's navigator, which is wrapped
 *   while the page is open;
 * - browser back and swipe are caught by a copy of the current history entry pushed while there
 *   are unsaved changes: going back lands on the same page, where the question is asked, and
 *   going forward again onto that copy counts as "Stay";
 * - closing or reloading the tab gets the browser's own warning.
 * `free()` lets the next navigation through without asking (after saving). */
export function useLeaveGuard(unsaved: boolean): { leaving: boolean; stay: () => void; leave: () => void; free: () => void } {
  const { navigator } = useContext(UNSAFE_NavigationContext);
  const location = useLocation();
  const [pending, setPending] = useState<(() => void) | null>(null);
  const unsavedRef = useRef(unsaved);
  const freed = useRef(false);
  // Only when the router drives the address bar (not MemoryRouter).
  const here = `${location.pathname}${location.search}`;
  const browser = typeof window !== "undefined" && `${window.location.pathname}${window.location.search}` === here;
  const hereRef = useRef(here);
  useEffect(() => {
    unsavedRef.current = unsaved;
    hereRef.current = here;
  }, [unsaved, here]);
  const arm = () => {
    if (browser && !onTrap()) window.history.pushState({ ...((window.history.state as object | null) ?? {}), [TRAP]: true }, "", window.location.href);
  };
  useEffect(() => {
    if (unsaved) arm();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [unsaved, browser]);
  useEffect(() => {
    type Nav = { push: (...a: unknown[]) => void; replace: (...a: unknown[]) => void; go: (delta: number) => void };
    const nav = navigator as unknown as Nav;
    const { push, replace, go } = nav;
    const ask = (move: () => void) => {
      if (freed.current || !unsavedRef.current) move();
      else setPending(() => move);
    };
    // Leaving from the guard entry replaces it, so it does not stay in the history.
    nav.push = (...a) => ask(() => (onTrap() ? replace : push)(...a));
    nav.replace = (...a) => ask(() => replace(...a));
    nav.go = (delta) => ask(() => go(onTrap() && delta < 0 ? delta - 1 : delta));
    const onPop = () => {
      if (freed.current) return;
      if (onTrap()) {
        // Forward again onto the guard entry while the question is open: the person stayed.
        setPending(null);
        return;
      }
      // Back from the guard entry lands on this same page; a jump further back cannot be stopped.
      if (`${window.location.pathname}${window.location.search}` !== hereRef.current) return;
      // Leave from wherever the person is by then (on the guard entry, it is two steps back).
      const back = () => window.history.go(onTrap() ? -2 : -1);
      if (!unsavedRef.current) {
        freed.current = true;
        back();
      } else setPending(() => back);
    };
    const onUnload = (e: BeforeUnloadEvent) => {
      if (!freed.current && unsavedRef.current) e.preventDefault();
    };
    window.addEventListener("popstate", onPop);
    window.addEventListener("beforeunload", onUnload);
    return () => {
      nav.push = push;
      nav.replace = replace;
      nav.go = go;
      window.removeEventListener("popstate", onPop);
      window.removeEventListener("beforeunload", onUnload);
    };
  }, [navigator]);
  return {
    leaving: pending !== null,
    stay: () => {
      setPending(null);
      if (unsavedRef.current) arm();
    },
    leave: () => {
      const move = pending;
      setPending(null);
      freed.current = true;
      move?.();
    },
    free: () => {
      freed.current = true;
    },
  };
}
