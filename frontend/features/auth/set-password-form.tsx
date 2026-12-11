"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AlertCircle, Loader2 } from "lucide-react";

import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { api, ApiError } from "@/lib/api";
import { formatDate } from "@/lib/utils";
import type { PasswordLinkInfo } from "@/types/api";

type State = { kind: "loading" } | { kind: "invalid"; message: string } | { kind: "ready"; token: string; info: PasswordLinkInfo };

function readToken(): string | null {
  // The token travels in the URL fragment, which the browser never sends to a server.
  const hash = new URLSearchParams(window.location.hash.replace(/^#/, ""));
  return hash.get("token");
}

export function SetPasswordForm() {
  const router = useRouter();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const token = readToken();
    // Keep the token out of the address bar and history once it has been read.
    window.history.replaceState(null, "", window.location.pathname);
    const check = token
      ? api.post<PasswordLinkInfo>("/auth/password-link/inspect", { token })
          .then((info): State => ({ kind: "ready", token, info }))
          .catch((e): State => ({ kind: "invalid", message: e instanceof ApiError ? e.message : "Unable to reach RayHR. Please try again." }))
      : Promise.resolve<State>({ kind: "invalid", message: "This page needs the link from your invitation or reset email." });
    check.then(setState);
  }, []);

  if (state.kind === "loading") return <Skeleton className="h-64 rounded-xl" />;
  if (state.kind === "invalid") {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-semibold tracking-tight">Link not valid</h1>
        <p role="alert" className="text-muted-foreground text-sm">{state.message}</p>
        <Link href="/login" className={buttonVariants({ variant: "outline" })}>Go to sign in</Link>
      </div>
    );
  }
  const { info, token } = state;
  const invite = info.purpose === "invite";
  const mismatch = !!confirm && password !== confirm;

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setPending(true);
    try {
      await api.post("/auth/password-link/use", { token, password });
      router.replace("/command-centre");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to reach RayHR. Please try again.");
      setPending(false);
    }
  }

  return (
    <>
      <h1 className="text-2xl font-semibold tracking-tight">{invite ? `Welcome to RayHR, ${info.full_name}` : "Set a new password"}</h1>
      <p className="text-muted-foreground mt-1.5 text-sm">
        {invite ? `Choose a password for your ${info.organisation_name} account.` : `For your ${info.organisation_name} account.`}{" "}
        This link works once and expires {formatDate(info.expires_at)}.
      </p>
      <form onSubmit={onSubmit} className="mt-8 space-y-4" noValidate>
        <div className="space-y-2">
          <Label htmlFor="email">Email</Label>
          <Input id="email" type="email" autoComplete="username" value={info.email} readOnly />
        </div>
        <div className="space-y-2">
          <Label htmlFor="password">New password</Label>
          <Input id="password" type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
          <p className="text-muted-foreground text-xs">At least 12 characters. A phrase of a few unrelated words works well.</p>
        </div>
        <div className="space-y-2">
          <Label htmlFor="confirm">Repeat password</Label>
          <Input id="confirm" type="password" autoComplete="new-password" value={confirm} aria-invalid={mismatch}
                 onChange={(e) => setConfirm(e.target.value)} />
          {mismatch && <p className="text-destructive text-xs">The passwords don&apos;t match.</p>}
        </div>
        {error && (
          <p role="alert" className="text-destructive bg-destructive/8 flex items-start gap-2 rounded-md px-3 py-2 text-sm">
            <AlertCircle className="mt-0.5 size-4 shrink-0" /> {error}
          </p>
        )}
        <Button type="submit" className="w-full" disabled={pending || password.length < 12 || password !== confirm}>
          {pending && <Loader2 className="animate-spin" />} {invite ? "Set password and sign in" : "Save password and sign in"}
        </Button>
      </form>
    </>
  );
}
