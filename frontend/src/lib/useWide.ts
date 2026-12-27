import { useEffect, useState } from "react";

const MD = "(min-width: 768px)"; // Tailwind's `md`
export const XL = "(min-width: 1280px)"; // Tailwind's `xl`: a row of filters fits beside the menu

/** True from the `md` breakpoint up, or from another one given. For the few places where a small screen needs different
 * controls, not only a different layout; where the browser cannot say, the wide layout is used. */
export function useWide(from: string = MD): boolean {
  const [wide, setWide] = useState(() => (typeof window.matchMedia === "function" ? window.matchMedia(from).matches : true));
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const query = window.matchMedia(from);
    const onChange = () => setWide(query.matches);
    onChange();
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, [from]);
  return wide;
}
