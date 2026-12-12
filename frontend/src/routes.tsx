import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { AppLayout } from "@/layout/AppLayout";
import { COMING_SOON_ROUTES } from "@/layout/nav";
import { ComingSoon } from "@/pages/ComingSoon";
import { Home } from "@/pages/Home";
import { NotFound } from "@/pages/NotFound";
import { Welcome } from "@/pages/Welcome";
import { Button, EmptyState, Spinner } from "@/ui";

export function AppRoutes() {
  const { me, loading, error, retry } = useAuth();
  if (loading) return <Spinner />;
  if (error && !me) {
    return (
      <div className="mx-auto max-w-md p-6">
        <EmptyState title="We couldn't reach the server" text="Please check your connection and try again." action={<Button onClick={retry}>Retry</Button>} />
      </div>
    );
  }
  if (!me) {
    return (
      <Routes>
        <Route path="*" element={<Welcome />} />
      </Routes>
    );
  }
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/home" replace />} />
      <Route element={<AppLayout />}>
        <Route path="/home" element={<Home />} />
        {COMING_SOON_ROUTES.map((r) => (
          <Route key={r.path} path={r.path} element={<ComingSoon title={r.title} />} />
        ))}
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
