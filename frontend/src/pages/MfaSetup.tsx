import { useMutation } from "@tanstack/react-query";
import { QRCodeSVG } from "qrcode.react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { externalRedirect } from "@/auth/externalRedirect";
import { loginRedirect } from "@/auth/loginRedirect";
import { Button, Card, Spinner, useToast } from "@/ui";

export function MfaSetup() {
  const { refresh } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const [code, setCode] = useState("");
  const [done, setDone] = useState(false);

  const setup = useMutation({ gcTime: 0, mutationFn: async () => unwrap(await api.POST("/api/v1/auth/mfa/setup")) });
  const logout = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/auth/logout")),
    onSuccess: (data) => externalRedirect.go(data.logout_url),
    onError: () => toast.show("Could not log out, please try again", "error"),
  });
  const verify = useMutation({
    gcTime: 0,
    mutationFn: async () => unwrap(await api.POST("/api/v1/auth/mfa/verify", { body: { code } })),
    onSuccess: async (data) => {
      setup.reset();
      if (data.relogin_required) {
        setDone(true);
        return;
      }
      await refresh();
      toast.show("Two-factor sign-in is on");
      navigate("/profile");
    },
  });

  // Start once: each call creates a new secret in Cognito, and StrictMode runs effects twice in development.
  const started = useRef(false);
  const { mutate: start, reset: resetSetup } = setup;
  const resetTimer = useRef<number | undefined>(undefined);
  useEffect(() => {
    // Drop the secret from the mutation cache on unmount. The reset is deferred so a StrictMode
    // re-mount (which runs cleanup immediately) cancels it instead of discarding the in-flight result.
    window.clearTimeout(resetTimer.current);
    if (!started.current) {
      started.current = true;
      start();
    }
    return () => {
      resetTimer.current = window.setTimeout(() => resetSetup(), 0);
    };
  }, [start, resetSetup]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    verify.mutate();
  };

  return (
    <div className="mx-auto max-w-md space-y-4 p-5">
      <h1 className="text-2xl font-bold text-navy">Set up two-factor sign-in</h1>
      {done ? (
        <Card>
          <p className="text-sm text-body">Two-factor sign-in is on. Please log in again to continue.</p>
          <Button className="mt-4 w-full" onClick={() => loginRedirect.go()}>Log in again</Button>
        </Card>
      ) : (
        <Card>
          <p className="text-sm text-body">Scan this code with an authenticator app (such as Google Authenticator or 1Password), then enter the 6-digit code it shows.</p>
          {setup.data ? (
            <div className="my-4 flex flex-col items-center gap-3">
              <QRCodeSVG value={setup.data.otpauth_uri} size={176} />
              <code className="break-all rounded-lg bg-surface px-3 py-2 text-xs">{setup.data.secret}</code>
            </div>
          ) : setup.error ? (
            <div className="my-4 space-y-2">
              <p role="alert" className="text-sm text-red-700">
                {setup.error instanceof ApiError ? setup.error.message : "Could not start two-factor setup"}
              </p>
              <Button variant="secondary" onClick={() => start()}>Try again</Button>
            </div>
          ) : (
            <Spinner label="Preparing" />
          )}
          <form onSubmit={submit} className="space-y-3">
            <label className="block text-sm font-semibold text-navy" htmlFor="mfa-code">6-digit code</label>
            <input
              id="mfa-code"
              inputMode="numeric"
              autoComplete="one-time-code"
              pattern="\d{6}"
              maxLength={6}
              value={code}
              aria-invalid={verify.error ? true : undefined}
              aria-describedby={verify.error ? "mfa-code-error" : undefined}
              onChange={(e) => {
                if (verify.error) verify.reset();
                setCode(e.target.value.replace(/\D/g, ""));
              }}
              className="h-11 w-full rounded-xl border border-line px-3 text-lg tracking-widest"
            />
            {verify.error && (
              <p id="mfa-code-error" role="alert" className="text-sm text-red-700">
                {verify.error instanceof ApiError ? verify.error.message : "Something went wrong"}
              </p>
            )}
            <Button type="submit" className="w-full" disabled={code.length !== 6 || !setup.data} loading={verify.isPending}>Turn on</Button>
          </form>
        </Card>
      )}
      <Button variant="ghost" className="w-full" loading={logout.isPending} onClick={() => logout.mutate()}>
        Log out
      </Button>
    </div>
  );
}
