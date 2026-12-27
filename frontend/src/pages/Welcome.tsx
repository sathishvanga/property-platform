import { Navigate, useSearchParams } from "react-router-dom";
import { afterSignOut } from "@/auth/afterSignOut";
import { loginRedirect } from "@/auth/loginRedirect";
import { Button } from "@/ui";

const LOGIN_ERRORS: Record<string, string> = {
  cancelled: "Sign-in was cancelled.",
  expired: "Your sign-in link expired. Please try again.",
  failed: "We couldn't sign you in. Please try again.",
  no_access: "Your account doesn't have access yet. Ask your agency to invite you.",
};

export function Welcome() {
  const [params] = useSearchParams();
  const error = LOGIN_ERRORS[params.get("login_error") ?? ""];
  // Signed out to use a different account for a listing: back to it.
  const page = afterSignOut.page();
  if (page) return <Navigate to={page} replace />;
  return (
    <main className="flex min-h-screen items-stretch justify-center bg-navy text-white">
      <div className="flex w-full max-w-md flex-col justify-between px-7 py-16">
        <div>
          <div className="mb-14 flex h-14 w-14 items-center justify-center rounded-2xl bg-primary" aria-hidden>
            <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z" /></svg>
          </div>
          <h1 className="text-4xl font-extrabold leading-tight tracking-tight">
            One Property.<br />One Platform.<br />Complete Control.
          </h1>
          <p className="mt-5 text-base text-white/75">
            Properties, agreements, rent, inspections and issues in one place for agencies, landlords and tenants.
          </p>
          {error && <p role="alert" className="mt-6 rounded-xl bg-red-500/15 px-4 py-3 text-sm text-red-100">{error}</p>}
        </div>
        <Button className="mt-12 w-full" onClick={() => loginRedirect.go()}>Log in</Button>
      </div>
    </main>
  );
}
