import { forwardRef, useImperativeHandle, useLayoutEffect, useRef, type ButtonHTMLAttributes } from "react";

const VARIANTS = {
  primary: "bg-primary text-white hover:bg-primary-dark",
  secondary: "bg-white text-navy border border-line hover:bg-surface",
  destructive: "bg-white text-red-700 border border-red-200 hover:bg-red-50",
  ghost: "bg-transparent text-primary hover:bg-primary-soft",
} as const;

type Props = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: keyof typeof VARIANTS;
  loading?: boolean;
};

/** A ref reaches the button itself: for a control that must take focus back (a menu's own button).
 *
 * A button is disabled while its request is on its way, and a browser then drops focus to the
 * page body. When the request has settled and the button is still there (the action was refused,
 * or can be done again), focus comes back to it, unless something else has taken it since. */
export const Button = forwardRef<HTMLButtonElement, Props>(function Button(
  { variant = "primary", loading, className = "", disabled, children, onClick, ...rest },
  ref,
) {
  const own = useRef<HTMLButtonElement>(null);
  useImperativeHandle(ref, () => own.current as HTMLButtonElement, []);
  const pressed = useRef(false);
  useLayoutEffect(() => {
    if (loading) {
      // Read before the browser has moved focus off the button that has just been disabled.
      pressed.current = document.activeElement === own.current;
      return;
    }
    if (pressed.current && document.activeElement === document.body) own.current?.focus();
    pressed.current = false;
  }, [loading]);
  return (
    <button
      {...rest}
      ref={own}
      disabled={disabled || loading}
      onClick={(e) => {
        // A button that sends something (it is given `loading`) counts a double click once: the
        // second click comes before the button could be drawn as disabled.
        if (loading !== undefined && e.detail > 1) {
          e.preventDefault();
          return;
        }
        onClick?.(e);
      }}
      aria-busy={loading || undefined}
      className={`inline-flex h-11 items-center justify-center gap-2 rounded-xl px-4 text-sm font-semibold transition disabled:opacity-60 ${VARIANTS[variant]} ${className}`}
    >
      {loading && <span className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" />}
      {children}
    </button>
  );
});
