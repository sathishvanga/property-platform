import { useEffect, useState } from "react";
import { Navigate, useSearchParams } from "react-router-dom";
import { afterSignOut } from "@/auth/afterSignOut";
import { loginRedirect } from "@/auth/loginRedirect";
import { Button, Spinner } from "@/ui";

const LOGIN_ERRORS: Record<string, string> = {
  cancelled: "Sign-in was cancelled.",
  expired: "Your sign-in link expired. Please try again.",
  failed: "We couldn't sign you in. Please try again.",
  no_access: "Your account doesn't have access yet. Ask your agency to invite you.",
};

/** Signed out: straight to the sign-in page. This page itself shows only when sign-in did not
 * work, to say why and to let the person try again. */
export function Welcome() {
  const [params] = useSearchParams();
  const code = params.get("login_error");
  const [justSent] = useState(() => loginRedirect.justSent());
  // Signed out to use a different account for a listing: back to it.
  const page = afterSignOut.page();
  const send = !page && code === null && !justSent;
  useEffect(() => {
    if (send) loginRedirect.auto();
  }, [send]);
  if (page) return <Navigate to={page} replace />;
  if (send) return <Spinner />;
  const error = code === null ? undefined : (LOGIN_ERRORS[code] ?? LOGIN_ERRORS.failed);
  return (
    <main className="flex min-h-screen items-center justify-center bg-navy text-white">
      <div className="w-full max-w-md px-7 py-16">
        <div className="mb-10 flex h-14 w-14 items-center justify-center rounded-2xl bg-primary" aria-hidden>
          <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z" /></svg>
        </div>
        <h1 className="text-4xl font-extrabold leading-tight tracking-tight">
          One Property.<br />One Platform.<br />Complete Control.
        </h1>
        <p className="mt-5 text-base text-white/75">
          Properties, agreements, rent, inspections and issues in one place for agencies, landlords and tenants.
        </p>
        {error && <p role="alert" className="mt-6 rounded-xl bg-red-500/15 px-4 py-3 text-sm text-red-100">{error}</p>}
        <Button className="mt-8 w-full" onClick={() => loginRedirect.go()}>Log in</Button>
      </div>
    </main>
  );
}
