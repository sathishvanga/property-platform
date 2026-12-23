import { Link } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";

/** My viewings and My applications show one advertiser at a time (the active role): someone who
 * has applied to others is told whose these are and how to see the rest. */
export function OtherAdvertisers({ what }: { what: "viewings" | "applications" }) {
  const { me, activeMembership } = useAuth();
  const others = (me?.memberships ?? []).filter((m) => m.role === "applicant" && m.id !== activeMembership?.id);
  if (!activeMembership || others.length === 0) return null;
  const names = others.map((m) => m.agency_name).join(" or ");
  return (
    <p role="note" className="rounded-xl bg-primary-soft px-3 py-2 text-sm text-navy">
      These are your {what} with {activeMembership.agency_name} only. To see your {what} with {names}, open{" "}
      <Link to="/profile" className="font-semibold text-primary underline">Profile</Link> and switch under Your workspaces.
    </p>
  );
}
