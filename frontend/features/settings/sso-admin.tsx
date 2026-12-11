"use client";

import { useState } from "react";
import { AlertTriangle, Check, CheckCircle2, Copy, KeyRound, Loader2, PlugZap, Trash2 } from "lucide-react";

import { ErrorState } from "@/components/common/states";
import { Checkbox, FormError, FormField, fromSelect, NONE, toSelect } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api";
import { formatDate } from "@/lib/utils";
import { useCheckSso, useDeleteSso, useSaveSso, useSso } from "@/services/queries";
import type { SsoOverview } from "@/types/api";

export function SsoAdmin() {
  const { data, isLoading, error, refetch } = useSso();
  if (isLoading) return <Skeleton className="h-96 rounded-xl" />;
  if (error || !data) return <ErrorState message={error?.message ?? "Please try again."} onRetry={() => refetch()} />;
  // Start the form afresh when the configuration is created or removed.
  return <SsoForm key={data.config ? "saved" : "new"} overview={data} />;
}

function SsoForm({ overview }: { overview: SsoOverview }) {
  const cfg = overview.config;
  const save = useSaveSso();
  const check = useCheckSso();
  const remove = useDeleteSso();
  const [issuer, setIssuer] = useState(cfg?.issuer ?? "");
  const [clientId, setClientId] = useState(cfg?.client_id ?? "");
  const [secret, setSecret] = useState("");
  const [clearSecret, setClearSecret] = useState(false);
  const [domains, setDomains] = useState((cfg?.allowed_domains ?? []).join(", "));
  const [enabled, setEnabled] = useState(cfg?.enabled ?? false);
  const [required, setRequired] = useState(cfg?.required ?? false);
  const [roleId, setRoleId] = useState<string | null>(cfg?.provision_role_id ?? null);
  const [copied, setCopied] = useState(false);
  const [saved, setSaved] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);

  const domainList = domains.split(/[\s,;]+/).map((d) => d.trim()).filter(Boolean);
  const canSave = issuer.trim() && clientId.trim() && domainList.length > 0 && !save.isPending;

  function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSaved(false);
    save.mutate(
      {
        issuer: issuer.trim(),
        client_id: clientId.trim(),
        ...(clearSecret ? { client_secret: "" } : secret ? { client_secret: secret } : {}),
        allowed_domains: domainList,
        enabled,
        required: enabled && required,
        provision_role_id: roleId,
      },
      {
        onSuccess: () => {
          setSaved(true);
          setSecret("");
          setClearSecret(false);
        },
      },
    );
  }

  const status = !cfg ? { label: "Not set up", tone: "muted" as const }
    : !cfg.enabled ? { label: "Off", tone: "muted" as const }
    : cfg.required ? { label: "On · required", tone: "success" as const }
    : { label: "On", tone: "success" as const };

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
      <Card>
        <CardHeader>
          <div>
            <CardTitle className="flex items-center gap-2">
              Single sign-on
              <Badge variant={status.tone === "success" ? "success" : "secondary"}>{status.label}</Badge>
            </CardTitle>
            <CardDescription>
              Let people sign in with your organisation&apos;s identity provider (OpenID Connect), such as Microsoft Entra ID,
              Google Workspace, Okta or Keycloak.
            </CardDescription>
          </div>
        </CardHeader>
        <CardContent>
          <form onSubmit={onSubmit} className="space-y-5" noValidate>
            <FormField label="Redirect URI" htmlFor="sso-redirect"
                       hint="Register this exact address with your identity provider as the app's redirect (callback) URI.">
              <div className="bg-muted flex min-w-0 items-center gap-2 rounded-md p-2">
                <code id="sso-redirect" className="min-w-0 flex-1 truncate text-xs" title={overview.redirect_uri}>
                  {overview.redirect_uri}
                </code>
                <Button type="button" size="sm" variant="outline"
                        onClick={() => navigator.clipboard.writeText(overview.redirect_uri).then(() => setCopied(true))}>
                  {copied ? <><Check /> Copied</> : <><Copy /> Copy</>}
                </Button>
              </div>
            </FormField>

            <FormField label="Issuer URL" htmlFor="sso-issuer" required
                       hint="The provider's issuer; RayHR reads /.well-known/openid-configuration from it.">
              <Input id="sso-issuer" value={issuer} onChange={(e) => setIssuer(e.target.value)}
                     placeholder="https://login.microsoftonline.com/<tenant-id>/v2.0" inputMode="url" />
            </FormField>

            <div className="grid gap-4 sm:grid-cols-2">
              <FormField label="Client ID" htmlFor="sso-client" required>
                <Input id="sso-client" value={clientId} onChange={(e) => setClientId(e.target.value)} autoComplete="off" />
              </FormField>
              <FormField label="Client secret" htmlFor="sso-secret"
                         hint={cfg?.has_client_secret && !clearSecret ? "A secret is stored. Leave blank to keep it." : "Leave blank for a public client."}>
                <Input id="sso-secret" type="password" value={secret} autoComplete="new-password"
                       disabled={clearSecret || !overview.secrets_key_configured}
                       placeholder={cfg?.has_client_secret && !clearSecret ? "••••••••••••" : ""}
                       onChange={(e) => setSecret(e.target.value)} />
              </FormField>
            </div>
            {!overview.secrets_key_configured && (
              <p className="text-muted-foreground flex items-start gap-2 text-xs">
                <AlertTriangle className="text-warning mt-0.5 size-3.5 shrink-0" />
                The server has no RAYHR_SECRETS_KEY, so a client secret can&apos;t be stored. Public clients (PKCE only) still work.
              </p>
            )}
            {cfg?.has_client_secret && (
              <Checkbox id="sso-clear-secret" checked={clearSecret} onChange={(v) => { setClearSecret(v); setSecret(""); }}
                        label="Remove the stored client secret" />
            )}

            <FormField label="Email domains" htmlFor="sso-domains" required
                       hint="Who can use single sign-on, for example example.com, example.co.uk. Only addresses your provider has verified are accepted.">
              <Input id="sso-domains" value={domains} onChange={(e) => setDomains(e.target.value)} placeholder="example.com" />
            </FormField>

            <FormField label="Accounts for new people" htmlFor="sso-role"
                       hint="Without a role, only people who already have a RayHR account can sign in. Roles with administrative permissions can't be used.">
              <Select value={toSelect(roleId)} onValueChange={(v) => setRoleId(fromSelect(v))}>
                <SelectTrigger id="sso-role"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value={NONE}>Don&apos;t create accounts; invite people first</SelectItem>
                  {overview.provisioning_roles.map((r) => (
                    <SelectItem key={r.id} value={r.id}>Create an account with the {r.name} role</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </FormField>

            <div className="space-y-3 rounded-lg border p-4">
              <Checkbox id="sso-enabled" checked={enabled} onChange={(v) => { setEnabled(v); if (!v) setRequired(false); }}
                        label="Turn on single sign-on"
                        description="RayHR checks the provider when you save. People can still use passwords unless you require single sign-on." />
              <Checkbox id="sso-required" checked={required} disabled={!enabled} onChange={setRequired}
                        label="Require single sign-on"
                        description={`Password sign-in stops for everyone except people who can manage users, so you can still get in if the provider fails (${overview.break_glass_accounts} such account${overview.break_glass_accounts === 1 ? "" : "s"} with a password now).`} />
            </div>

            <FormError message={save.error instanceof ApiError ? save.error.message : save.error ? "Couldn't save." : null} />
            {saved && !save.isPending && !save.error && (
              <p role="status" className="text-success flex items-center gap-1.5 text-sm"><CheckCircle2 className="size-4" /> Saved.</p>
            )}
            <div className="flex flex-wrap gap-2">
              <Button type="submit" disabled={!canSave}>
                {save.isPending ? <Loader2 className="animate-spin" /> : <KeyRound />} Save
              </Button>
              {cfg && (
                <Button type="button" variant="outline" disabled={check.isPending} onClick={() => check.mutate()}>
                  {check.isPending ? <Loader2 className="animate-spin" /> : <PlugZap />} Test connection
                </Button>
              )}
              {cfg && (
                <Button type="button" variant="ghost" className="text-destructive ml-auto" onClick={() => setConfirmRemove(true)}>
                  <Trash2 /> Remove
                </Button>
              )}
            </div>
            {check.data && (
              <p role="status" className={check.data.ok ? "text-success text-sm" : "text-destructive text-sm"}>{check.data.message}</p>
            )}
            {check.error && <FormError message={check.error.message} />}
          </form>
        </CardContent>
      </Card>

      <Card className="h-fit">
        <CardHeader><div><CardTitle>Status</CardTitle><CardDescription>From recent sign-ins</CardDescription></div></CardHeader>
        <CardContent className="space-y-3 text-sm">
          {!cfg ? (
            <p className="text-muted-foreground">Not set up yet. Register RayHR with your identity provider, then fill in the form.</p>
          ) : (
            <>
              <p>
                <span className="text-muted-foreground">Last successful sign-in: </span>
                {cfg.last_success_at ? formatDate(cfg.last_success_at, true) : "none yet"}
              </p>
              {cfg.last_error && (
                <div className="bg-destructive/8 rounded-md p-3">
                  <p className="text-destructive font-medium">Last refused sign-in</p>
                  <p className="mt-1 break-words">{cfg.last_error}</p>
                  {cfg.last_error_at && <p className="text-muted-foreground mt-1 text-xs">{formatDate(cfg.last_error_at, true)}</p>}
                </div>
              )}
              <p className="text-muted-foreground text-xs">
                People choose &ldquo;Sign in with single sign-on&rdquo; on the sign-in page and enter their work email.
                Each person&apos;s account is linked to their identity at the provider the first time they sign in.
              </p>
            </>
          )}
        </CardContent>
      </Card>

      <Dialog open={confirmRemove} onOpenChange={setConfirmRemove}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Remove single sign-on?</DialogTitle>
            <DialogDescription>
              People sign in with passwords again. Anyone without a password (for example, accounts created at their first
              single sign-on) will need a reset link from the Users tab.
            </DialogDescription>
          </DialogHeader>
          <FormError message={remove.error?.message} />
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirmRemove(false)}>Cancel</Button>
            <Button variant="destructive" disabled={remove.isPending}
                    onClick={() => remove.mutate(undefined, { onSuccess: () => setConfirmRemove(false) })}>
              {remove.isPending && <Loader2 className="animate-spin" />} Remove
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
