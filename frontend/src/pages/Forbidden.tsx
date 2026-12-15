import { Link } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";

/** Who to ask depends on the role, not only the workspace: a private landlord's tenant has no agency. */
function whoToAsk(selfManaged: boolean, role: string | null): string {
  if (!selfManaged) return "If you think you should, ask your agency admin.";
  if (role === "owner_landlord") return "This page is not part of managing your own properties.";
  if (role === "landlord") return "If you think you should, ask the owner of these properties.";
  return "If you think you should, ask your landlord.";
}

export function Forbidden() {
  const selfManaged = useSelfManaged();
  const { role } = useAuth();
  return (
    <div className="space-y-3 py-10 text-center">
      <h1 className="text-2xl font-bold text-navy">You don't have access to this page</h1>
      <p className="text-sm text-body">{whoToAsk(selfManaged, role)}</p>
      <Link className="text-sm font-semibold text-primary" to="/home">Go to home</Link>
    </div>
  );
}
