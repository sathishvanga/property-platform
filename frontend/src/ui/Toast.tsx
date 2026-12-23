import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";

type Tone = "info" | "error";
type ToastApi = { show: (message: string, tone?: Tone) => void };
const ToastContext = createContext<ToastApi | null>(null);
const INFO_MS = 3500;
const ERROR_MS = 8000;

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<{ message: string; tone: Tone } | null>(null);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const show = useCallback((message: string, tone: Tone = "info") => {
    window.clearTimeout(timer.current);
    setToast({ message, tone });
    // A refusal is a sentence to read, often the API's own, so it stays longer than good news.
    timer.current = window.setTimeout(() => setToast(null), tone === "error" ? ERROR_MS : INFO_MS);
  }, []);
  return (
    <ToastContext.Provider value={{ show }}>
      {children}
      {toast && (
        <div role={toast.tone === "error" ? "alert" : "status"} className={`fixed left-1/2 top-4 z-50 -translate-x-1/2 rounded-xl px-4 py-3 text-sm font-semibold text-white shadow-lg ${toast.tone === "error" ? "bg-red-700" : "bg-navy"}`}>
          {toast.message}
        </div>
      )}
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error("useToast must be used inside ToastProvider");
  return ctx;
}
