import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { Home } from "@/pages/Home";
import { Welcome } from "@/pages/Welcome";
import { Spinner } from "@/ui";

export function AppRoutes() {
  const { me, loading } = useAuth();
  if (loading) return <Spinner />;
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
      <Route path="/home" element={<Home />} />
      <Route path="*" element={<Navigate to="/home" replace />} />
    </Routes>
  );
}
