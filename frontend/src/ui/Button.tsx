import { forwardRef, type ButtonHTMLAttributes } from "react";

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

/** A ref reaches the button itself: for a control that must take focus back (a menu's own button). */
export const Button = forwardRef<HTMLButtonElement, Props>(function Button(
  { variant = "primary", loading = false, className = "", disabled, children, ...rest },
  ref,
) {
  return (
    <button
      {...rest}
      ref={ref}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={`inline-flex h-11 items-center justify-center gap-2 rounded-xl px-4 text-sm font-semibold transition disabled:opacity-60 ${VARIANTS[variant]} ${className}`}
    >
      {loading && <span className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" />}
      {children}
    </button>
  );
});
