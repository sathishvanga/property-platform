import { useEffect, useRef } from "react";
import { Link, Navigate } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { PendingInvites, useAcceptInvite } from "./PendingInvites";

const HOME = "inline-flex h-11 items-center justify-center rounded-xl border border-line bg-white px-4 text-sm font-semibold text-navy hover:bg-surface";

/** The link in the platform's invite email (spec 9.9, D64). Opening the link accepts nothing:
 * the page shows who has invited the person, and joining is their own press of Accept. With
 * nothing waiting, a person who has a workspace open goes Home (the invite was accepted already,
 * here or by signing in); a person with none is told there is nothing to accept. The page sits
 * above the sign-in branches of the routes, so it stays mounted while `/auth/me` changes under it. */
export function Join() {
  const { me } = useAuth();
  const accept = useAcceptInvite();
  const heading = useRef<HTMLHeadingElement>(null);
  const waiting = (me?.pending_invites ?? []).length > 0;
  useEffect(() => heading.current?.focus(), [waiting]);

  // A refusal about the last invite is read here first, not lost by going Home.
  if (!waiting && !accept.isError && me?.active_membership_id) return <Navigate to="/home" replace />;
  return (
    <div className="mx-auto max-w-md space-y-4 p-6">
      <h1 ref={heading} tabIndex={-1} className="text-2xl font-bold text-navy outline-none">{waiting ? "Your invites" : "Nothing to accept"}</h1>
      <PendingInvites accept={accept} />
      {!waiting && !accept.isError && (
        <p className="text-sm text-body">
          This invite has already been used, has expired or was cancelled. Ask the person who invited you to send it again.
        </p>
      )}
      <Link to="/" className={HOME}>Go to Home</Link>
    </div>
  );
}
