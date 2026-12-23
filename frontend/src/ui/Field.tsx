import { useEffect, useId, type ReactNode, type RefObject } from "react";
import { ApiError, bodyErrors, errorText, fieldErrors } from "@/api/errors";

const LABEL = "block text-sm font-semibold text-navy";
const CONTROL = "mt-1 w-full rounded-xl border bg-white px-3 text-sm text-navy focus:outline-none focus:ring-2 focus:ring-primary/40";
const border = (error?: string) => (error ? "border-red-600" : "border-line");

function describe(base: string, hint?: string, error?: string) {
  const hintId = hint ? `${base}-hint` : undefined;
  const errorId = error ? `${base}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(" ") || undefined;
  return { hintId, errorId, describedBy };
}

function Messages({ hint, hintId, error, errorId }: { hint?: string; hintId?: string; error?: string; errorId?: string }) {
  return (
    <>
      {hint && <p id={hintId} className="mt-1 text-xs text-body">{hint}</p>}
      {error && <p id={errorId} className="mt-1 text-xs font-semibold text-red-700">{error}</p>}
    </>
  );
}

type Common = { label: string; name: string; error?: string; hint?: string; required?: boolean };

export function TextField({
  label, name, value, onChange, error, hint, required, type = "text", maxLength, inputMode, autoComplete,
}: Common & { value: string; onChange: (v: string) => void; type?: string; maxLength?: number; inputMode?: "text" | "decimal" | "numeric" | "email"; autoComplete?: string }) {
  const id = useId();
  const { hintId, errorId, describedBy } = describe(id, hint, error);
  return (
    <div>
      <label htmlFor={id} className={LABEL}>{label}</label>
      <input
        id={id}
        name={name}
        type={type}
        value={value}
        required={required}
        maxLength={maxLength}
        inputMode={inputMode}
        autoComplete={autoComplete}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        onChange={(e) => onChange(e.target.value)}
        className={`${CONTROL} h-11 ${border(error)}`}
      />
      <Messages hint={hint} hintId={hintId} error={error} errorId={errorId} />
    </div>
  );
}

export function TextArea({
  label, name, value, onChange, error, hint, required, maxLength, rows = 4, inputRef,
}: Common & { value: string; onChange: (v: string) => void; maxLength?: number; rows?: number; inputRef?: RefObject<HTMLTextAreaElement> }) {
  const id = useId();
  const shownHint = hint ?? (maxLength ? `${value.length} of ${maxLength} characters` : undefined);
  const { hintId, errorId, describedBy } = describe(id, shownHint, error);
  return (
    <div>
      <label htmlFor={id} className={LABEL}>{label}</label>
      <textarea
        ref={inputRef}
        id={id}
        name={name}
        value={value}
        rows={rows}
        required={required}
        maxLength={maxLength}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        onChange={(e) => onChange(e.target.value)}
        className={`${CONTROL} py-2 ${border(error)}`}
      />
      <Messages hint={shownHint} hintId={hintId} error={error} errorId={errorId} />
    </div>
  );
}

/** A choice from a list. The value keeps the type of the list's values: what `onChange` gives
 * is always one of `options`, found by its value, so callers need no cast. */
export function SelectField<T extends string = string>({
  label, name, value, onChange, options, error, hint, required,
}: Common & { value: T; onChange: (v: T) => void; options: { value: T; label: string }[] }) {
  const id = useId();
  const { hintId, errorId, describedBy } = describe(id, hint, error);
  return (
    <div>
      <label htmlFor={id} className={LABEL}>{label}</label>
      <select
        id={id}
        name={name}
        value={value}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        onChange={(e) => {
          const chosen = options.find((o) => o.value === e.target.value);
          if (chosen) onChange(chosen.value);
        }}
        className={`${CONTROL} h-11 ${border(error)}`}
      >
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      <Messages hint={hint} hintId={hintId} error={error} errorId={errorId} />
    </div>
  );
}

export function DateField({
  label, name, value, onChange, error, hint, required, min, max,
}: Common & { value: string; onChange: (v: string) => void; min?: string; max?: string }) {
  const id = useId();
  const { hintId, errorId, describedBy } = describe(id, hint, error);
  return (
    <div>
      <label htmlFor={id} className={LABEL}>{label}</label>
      <input
        id={id}
        name={name}
        type="date"
        value={value}
        min={min}
        max={max}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        onChange={(e) => onChange(e.target.value)}
        className={`${CONTROL} h-11 ${border(error)}`}
      />
      <Messages hint={hint} hintId={hintId} error={error} errorId={errorId} />
    </div>
  );
}

/** `label` may hold a link (the terms box); `error` is for a box that must be ticked. The label
 * wraps the box and fills the row, so the whole row of at least 44 pixels ticks it. */
export function CheckboxField({
  label, name, checked, onChange, hint, error, required,
}: { label: ReactNode; name: string; checked: boolean; onChange: (v: boolean) => void; hint?: string; error?: string; required?: boolean }) {
  const id = useId();
  const { hintId, errorId, describedBy } = describe(id, hint, error);
  return (
    <div>
      <label htmlFor={id} className="flex min-h-11 cursor-pointer items-start gap-3 py-3 text-sm font-semibold text-navy">
        <input
          id={id}
          name={name}
          type="checkbox"
          checked={checked}
          required={required}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          onChange={(e) => onChange(e.target.checked)}
          className="h-5 w-5 shrink-0 rounded border-line text-primary focus:ring-2 focus:ring-primary/40"
        />
        <span className="min-w-0">{label}</span>
      </label>
      {/* Pulled up under the label's words, and in line with them. */}
      {hint && <p id={hintId} className="-mt-2 pl-8 text-xs text-body">{hint}</p>}
      {error && <p id={errorId} className={`pl-8 text-xs font-semibold text-red-700 ${hint ? "mt-1" : "-mt-2"}`}>{error}</p>}
    </div>
  );
}

export function useFocusFirstError(container: RefObject<HTMLElement>, attempt: number): void {
  useEffect(() => {
    if (attempt === 0) return;
    container.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  }, [attempt, container]);
}

export function FormError({ error, fallback }: { error: unknown; fallback: string }) {
  if (!error) return null;
  const hasFieldErrors = error instanceof ApiError && Object.keys(fieldErrors(error)).length > 0;
  const general = bodyErrors(error);
  return (
    <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">
      {general.length > 0 ? general.join(" ") : hasFieldErrors ? "Check the highlighted fields and try again." : errorText(error, fallback)}
    </p>
  );
}
