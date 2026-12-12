import { Link } from "react-router-dom";

export function Forbidden() {
  return (
    <div className="space-y-3 py-10 text-center">
      <h1 className="text-2xl font-bold text-navy">You don't have access to this page</h1>
      <p className="text-sm text-body">If you think you should, ask your agency admin.</p>
      <Link className="text-sm font-semibold text-primary" to="/home">Go to home</Link>
    </div>
  );
}
