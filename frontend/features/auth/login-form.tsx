"use client";

import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { AlertCircle, FlaskConical, Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, ApiError } from "@/lib/api";

function safeNext(next: string | null): string {
  // Only allow same-site relative paths to avoid open redirects.
  return next && next.startsWith("/") && !next.startsWith("//") ? next : "/command-centre";
}

export function LoginForm({ showDevHint }: { showDevHint: boolean }) {
  const params = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setPending(true);
    try {
      await api.post("/auth/login", { email, password });
      window.location.assign(safeNext(params.get("next")));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to reach RayHR. Please try again.");
      setPending(false);
    }
  }

  return (
    <>
      <form onSubmit={onSubmit} className="mt-8 space-y-4" noValidate>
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
        {error && (
          <p role="alert" className="text-destructive bg-destructive/8 flex items-start gap-2 rounded-md px-3 py-2 text-sm">
            <AlertCircle className="mt-0.5 size-4 shrink-0" /> {error}
          </p>
        )}
        <Button type="submit" className="w-full" disabled={pending || !email || !password}>
          {pending && <Loader2 className="animate-spin" />} Sign in
        </Button>
      </form>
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
