import { QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { StrictMode, type ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "@/auth/AuthProvider";
import { createQueryClient } from "@/lib/queryClient";
import { ToastProvider } from "@/ui";

export function renderWithProviders(
  ui: ReactElement,
  { route = "/", strict = false }: { route?: string; strict?: boolean } = {},
) {
  const client = createQueryClient({ queries: { retry: false, retryDelay: 0 }, mutations: { retry: false } });
  const tree = (
    <QueryClientProvider client={client}>
      <ToastProvider>
        <AuthProvider>
          <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  );
  // strict mirrors the dev server (main.tsx), where React mounts every component twice.
  const result = render(strict ? <StrictMode>{tree}</StrictMode> : tree);
  return { ...result, queryClient: client };
}
