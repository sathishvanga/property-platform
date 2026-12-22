import { QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter } from "react-router-dom";
import { AuthProvider } from "@/auth/AuthProvider";
import { SessionExpiredNotice } from "@/auth/SessionExpiredNotice";
import { createQueryClient } from "@/lib/queryClient";
import { AppRoutes } from "@/routes";
import { ToastProvider } from "@/ui";

const queryClient = createQueryClient({ queries: { retry: 1, refetchOnWindowFocus: false } });

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <AuthProvider>
          <BrowserRouter>
            <SessionExpiredNotice />
            <AppRoutes />
          </BrowserRouter>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  );
}
