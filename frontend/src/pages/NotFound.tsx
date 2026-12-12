import { Link } from "react-router-dom";

export function NotFound() {
  return (
    <div className="space-y-3 py-10 text-center">
      <h1 className="text-2xl font-bold text-navy">Page not found</h1>
      <p className="text-sm text-body">The page you were looking for doesn't exist.</p>
      <Link className="text-sm font-semibold text-primary" to="/home">Go to home</Link>
    </div>
  );
}
