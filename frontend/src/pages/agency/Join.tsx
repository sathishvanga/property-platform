import { useEffect, useRef } from "react";
import { Link, Navigate } from "react-router-dom";
import { errorText } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { Button, Spinner } from "@/ui";
import { useAcceptInvites } from "./PendingInvites";

const HOME = "inline-flex h-11 items-center justify-center rounded-xl border border-line bg-white px-4 text-sm font-semibold text-navy hover:bg-surface";

/** The link in the platform's invite email (spec 9.9, D21): accept what is waiting and go Home,
 * where the notice about the new access shows. The page sits above the sign-in branches of the
 * routes, so it stays mounted while `/auth/me` changes under it. */
export function Join() {
  const { me } = useAuth();
  const accept = useAcceptInvites();
  const started = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const waiting = (me?.pending_invites ?? []).length > 0;
  const { mutate } = accept;
  useEffect(() => {
    if (!waiting || started.current) return;
    // Sent a moment after the page has settled, and once. In development React mounts every
    // page twice; a request sent from the first mount would lose the screen that waits for it.
    const timer = window.setTimeout(() => {
      started.current = true;
      mutate();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [waiting, mutate]);
  const settled = accept.isError || accept.isSuccess || !waiting;
  useEffect(() => {
    if (settled) heading.current?.focus();
  }, [settled]);

  if (accept.isSuccess && accept.data > 0) return <Navigate to="/home" replace />;
  if (!settled) return <Spinner label="Accepting your invite" />;
  return (
    <div className="mx-auto max-w-md space-y-4 p-6">
      {accept.isError ? (
        <>
          <h1 ref={heading} tabIndex={-1} className="text-2xl font-bold text-navy outline-none">This invite could not be accepted</h1>
          {/* The API says why (an invite into a suspended workspace waits, D45): its words, as they are. */}
          <p role="alert" className="text-sm text-body">{errorText(accept.error, "Something went wrong. Please try again.")}</p>
          <div className="flex flex-wrap gap-2">
            <Button loading={accept.isPending} onClick={() => mutate()}>Try again</Button>
            <Link to="/" className={HOME}>Go to Home</Link>
          </div>
        </>
      ) : (
        <>
          <h1 ref={heading} tabIndex={-1} className="text-2xl font-bold text-navy outline-none">Nothing to accept</h1>
          <p className="text-sm text-body">
            This invite has already been used, has expired or was cancelled. Ask the person who invited you to send it again.
          </p>
          <Link to="/" className={HOME}>Go to Home</Link>
        </>
      )}
    </div>
  );
}
