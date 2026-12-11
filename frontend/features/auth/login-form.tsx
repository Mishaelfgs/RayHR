"use client";

import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { AlertCircle, ArrowLeft, FlaskConical, KeyRound, Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, ApiError } from "@/lib/api";

function safeNext(next: string | null): string {
  // Only allow same-site relative paths to avoid open redirects.
  return next && next.startsWith("/") && !next.startsWith("//") ? next : "/command-centre";
}

/** Why a single sign-on attempt came back to this page (`?sso_error=`). */
const SSO_ERRORS: Record<string, string> = {
  state: "The sign-in took too long or was started in another browser. Please try again.",
  not_set_up: "Single sign-on isn't set up, or has been switched off, for your organisation.",
  provider: "Your identity provider didn't complete the sign-in. Try again, or ask your administrator.",
  token: "RayHR couldn't verify the answer from your identity provider. Ask your administrator to check the single sign-on settings.",
  no_email: "Your identity provider didn't share your email address with RayHR.",
  unverified: "Your identity provider hasn't verified your email address.",
  domain: "That email address isn't one your organisation allows for single sign-on.",
  no_account: "There's no RayHR account for you yet. Ask your administrator to invite you.",
  linked_elsewhere: "Your RayHR account is linked to a different identity at your provider. Ask your administrator.",
  deactivated: "Your RayHR account is deactivated. Ask your administrator if this is a mistake.",
  config: "Single sign-on isn't configured correctly. Ask your administrator.",
};

export function LoginForm({ showDevHint }: { showDevHint: boolean }) {
  const params = useSearchParams();
  const ssoError = params.get("sso_error");
  const [mode, setMode] = useState<"password" | "sso">(params.get("sso") === "1" || ssoError ? "sso" : "password");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(
    ssoError ? (SSO_ERRORS[ssoError] ?? "Single sign-on didn't complete. Please try again.") : null,
  );
  const [notice, setNotice] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  function fail(err: unknown) {
    setError(err instanceof ApiError ? err.message : "Unable to reach RayHR. Please try again.");
    setPending(false);
  }

  async function onPassword(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    setPending(true);
    try {
      await api.post("/auth/login", { email, password });
      window.location.assign(safeNext(params.get("next")));
    } catch (err) {
      if (err instanceof ApiError && err.code === "sso_required") {
        setMode("sso");
        setPassword("");
        setNotice(err.message);
        setPending(false);
        return;
      }
      fail(err);
    }
  }

  async function onSso(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setPending(true);
    try {
      const { start_url } = await api.post<{ start_url: string }>("/auth/sso/discover", {
        email,
        next: safeNext(params.get("next")),
      });
      // A full navigation: the identity provider's page isn't part of this app.
      window.location.assign(start_url);
    } catch (err) {
      fail(err);
    }
  }

  const switchTo = (m: "password" | "sso") => {
    setMode(m);
    setError(null);
    setNotice(null);
  };

  const alert = error && (
    <p role="alert" className="text-destructive bg-destructive/8 flex items-start gap-2 rounded-md px-3 py-2 text-sm">
      <AlertCircle className="mt-0.5 size-4 shrink-0" /> {error}
    </p>
  );

  return (
    <>
      {mode === "password" ? (
        <form onSubmit={onPassword} className="mt-8 space-y-4" noValidate>
          <div className="space-y-2">
            <Label htmlFor="email">Work email</Label>
            <Input id="email" type="email" autoComplete="username" required value={email}
                   onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" />
          </div>
          <div className="space-y-2">
            <Label htmlFor="password">Password</Label>
            <Input id="password" type="password" autoComplete="current-password" required value={password}
                   onChange={(e) => setPassword(e.target.value)} />
          </div>
          {alert}
          <Button type="submit" className="w-full" disabled={pending || !email || !password}>
            {pending && <Loader2 className="animate-spin" />} Sign in
          </Button>
          <div className="text-muted-foreground flex items-center gap-3 text-xs">
            <span className="bg-border h-px flex-1" /> or <span className="bg-border h-px flex-1" />
          </div>
          <Button type="button" variant="outline" className="w-full" onClick={() => switchTo("sso")}>
            <KeyRound /> Sign in with single sign-on
          </Button>
        </form>
      ) : (
        <form onSubmit={onSso} className="mt-8 space-y-4" noValidate>
          {notice && (
            <p role="status" className="bg-muted rounded-md px-3 py-2 text-sm">{notice}</p>
          )}
          <div className="space-y-2">
            <Label htmlFor="sso-email">Work email</Label>
            <Input id="sso-email" type="email" autoComplete="username" required value={email}
                   onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" />
            <p className="text-muted-foreground text-xs">
              You&apos;ll continue to your organisation&apos;s sign-in page and come back here.
            </p>
          </div>
          {alert}
          <Button type="submit" className="w-full" disabled={pending || !email.includes("@")}>
            {pending ? <Loader2 className="animate-spin" /> : <KeyRound />} Continue with single sign-on
          </Button>
          <Button type="button" variant="ghost" className="w-full" onClick={() => switchTo("password")}>
            <ArrowLeft /> Sign in with a password
          </Button>
        </form>
      )}
      {showDevHint && (
        <div className="bg-warning/10 mt-8 rounded-lg border border-[oklch(0.7_0.15_70/0.3)] p-4 text-xs">
          <p className="flex items-center gap-1.5 font-medium">
            <FlaskConical className="size-3.5" /> Development fixture accounts
          </p>
          <p className="text-muted-foreground mt-1.5 leading-relaxed">
            After running the fixture loader: <code>admin@northwind.test</code>, <code>hr.manager@…</code>,{" "}
            <code>hr.officer@…</code>, <code>manager@…</code>, <code>employee@…</code> — password{" "}
            <code>RayHR-dev-2026!</code> (or <code>$RAYHR_SEED_PASSWORD</code>). Shown in development builds only.
          </p>
        </div>
      )}
    </>
  );
}
