import { useEffect, useState } from "react";

const WIDE = "(min-width: 768px)"; // Tailwind's `md`

/** True from the `md` breakpoint up. For the few places where a small screen needs different
 * controls, not only a different layout; where the browser cannot say, the wide layout is used. */
export function useWide(): boolean {
  const [wide, setWide] = useState(() => (typeof window.matchMedia === "function" ? window.matchMedia(WIDE).matches : true));
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const query = window.matchMedia(WIDE);
    const onChange = () => setWide(query.matches);
    onChange();
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, []);
  return wide;
}
