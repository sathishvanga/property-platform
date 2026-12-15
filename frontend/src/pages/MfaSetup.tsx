import { useMutation } from "@tanstack/react-query";
import { QRCodeSVG } from "qrcode.react";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { externalRedirect } from "@/auth/externalRedirect";
import { loginRedirect } from "@/auth/loginRedirect";
import { Button, Card, Spinner, useToast } from "@/ui";

type SetupData = { secret: string; otpauth_uri: string };

export function MfaSetup() {
  const { refresh, logout: signOut } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const [code, setCode] = useState("");
  const [done, setDone] = useState(false);

  // The secret lives in this screen's state, not in a mutation: under StrictMode (dev) React re-mounts
  // the screen and TanStack Query detaches the mutation's observer, so its result would never arrive.
  const [secret, setSecret] = useState<SetupData | null>(null);
  const [setupError, setSetupError] = useState<unknown>(null);
  const start = useCallback(() => {
    setSetupError(null);
    api
      .POST("/api/v1/auth/mfa/setup")
      .then((res) => setSecret(unwrap(res)))
      .catch((err: unknown) => setSetupError(err));
  }, []);
  const logout = useMutation({
    mutationFn: signOut,
    onSuccess: (logoutUrl) => externalRedirect.go(logoutUrl),
    onError: () => toast.show("Could not log out, please try again", "error"),
  });
  const verify = useMutation({
    gcTime: 0,
    mutationFn: async () => unwrap(await api.POST("/api/v1/auth/mfa/verify", { body: { code } })),
    onSuccess: async (data) => {
      setSecret(null);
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
  // The secret is dropped with the component's state on unmount.
  const started = useRef(false);
  useEffect(() => {
    if (!started.current) {
      started.current = true;
      start();
    }
  }, [start]);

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
          {secret ? (
            <div className="my-4 flex flex-col items-center gap-3">
              <QRCodeSVG value={secret.otpauth_uri} size={176} />
              <code className="break-all rounded-lg bg-surface px-3 py-2 text-xs">{secret.secret}</code>
            </div>
          ) : setupError ? (
            <div className="my-4 space-y-2">
              <p role="alert" className="text-sm text-red-700">
                {setupError instanceof ApiError ? setupError.message : "Could not start two-factor setup"}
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
            <Button type="submit" className="w-full" disabled={code.length !== 6 || !secret} loading={verify.isPending}>Turn on</Button>
          </form>
        </Card>
      )}
      <Button variant="ghost" className="w-full" loading={logout.isPending} onClick={() => logout.mutate()}>
        Log out
      </Button>
    </div>
  );
}
