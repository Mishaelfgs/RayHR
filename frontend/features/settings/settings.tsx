"use client";

import { useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { BellRing, FlaskConical, KeyRound, Send, ShieldCheck } from "lucide-react";

import { PageHeader } from "@/components/common/states";
import { FormError, FormField } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { can } from "@/lib/permissions";
import { cn } from "@/lib/utils";
import { useChangePassword, useEmailStatus, useMe, useSendTestEmail, useUpdatePreferences } from "@/services/queries";
import type { CurrentUser } from "@/types/api";
import { RolesAdmin } from "./roles-admin";
import { SsoAdmin } from "./sso-admin";
import { UsersAdmin } from "./users-admin";

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-1 py-3 sm:grid-cols-3">
      <dt className="text-muted-foreground text-sm">{label}</dt>
      <dd className="text-sm sm:col-span-2">{children}</dd>
    </div>
  );
}

const TABS = [
  { key: "general", label: "General" },
  { key: "users", label: "Users" },
  { key: "roles", label: "Roles" },
  { key: "sso", label: "Single sign-on" },
] as const;
type Tab = (typeof TABS)[number]["key"];

export function SettingsView() {
  const { data: me } = useMe();
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  if (!me) return <Skeleton className="h-96 rounded-xl" />;
  const userAdmin = can(me, "users.read") || can(me, "users.manage");
  const orgAdmin = can(me, "organisation.manage");
  const tabs = TABS.filter((t) => t.key === "general" || (t.key === "sso" ? orgAdmin : userAdmin));
  const admin = tabs.length > 1;
  const requested = params.get("tab") as Tab | null;
  const tab: Tab = requested && tabs.some((t) => t.key === requested) ? requested : "general";
  const go = (t: Tab) => router.replace(t === "general" ? pathname : `${pathname}?tab=${t}`, { scroll: false });

  return (
    <div className="space-y-5">
      <PageHeader title="Settings" description="Organisation profile, your account, notifications and access." />
      {admin && (
        <div className="border-b" role="tablist">
          <div className="-mb-px flex gap-1 overflow-x-auto">
            {tabs.map(({ key, label }) => (
              <button key={key} role="tab" aria-selected={tab === key} onClick={() => go(key)}
                      className={cn("border-b-2 px-3 py-2 text-sm whitespace-nowrap transition-colors",
                        tab === key ? "border-primary text-foreground font-medium" : "text-muted-foreground hover:text-foreground border-transparent")}>
                {label}
              </button>
            ))}
          </div>
        </div>
      )}
      {tab === "users" ? <UsersAdmin manage={can(me, "users.manage")} />
        : tab === "roles" ? <RolesAdmin manage={can(me, "users.manage")} held={me.permissions} />
        : tab === "sso" ? <SsoAdmin />
        : <GeneralSettings me={me} />}
    </div>
  );
}

function GeneralSettings({ me }: { me: CurrentUser }) {
  const groups = me.permissions.reduce<Record<string, string[]>>((acc, p) => {
    const [area, action] = p.split(".");
    (acc[area] ??= []).push(action);
    return acc;
  }, {});

  return (
    <div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader><div><CardTitle>Organisation</CardTitle><CardDescription>Tenant this session belongs to</CardDescription></div></CardHeader>
          <CardContent>
            <dl className="divide-y">
              <Row label="Name">{me.organisation.name}</Row>
              <Row label="Identifier"><code className="text-xs">{me.organisation.slug}</code></Row>
              <Row label="Time zone">{me.organisation.timezone}</Row>
              <Row label="Country">{me.organisation.country_code ?? "—"}</Row>
              <Row label="Data">
                {me.organisation.is_dev_fixture ? (
                  <Badge variant="warning"><FlaskConical /> Development fixture data</Badge>
                ) : (
                  <Badge variant="success">Production organisation</Badge>
                )}
              </Row>
            </dl>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><div><CardTitle>Your account</CardTitle><CardDescription>Signed in with a secure, httpOnly session</CardDescription></div><KeyRound className="text-muted-foreground size-4" /></CardHeader>
          <CardContent>
            <dl className="divide-y">
              <Row label="Name">{me.full_name}</Row>
              <Row label="Email">{me.email}</Row>
              <Row label="Roles"><div className="flex flex-wrap gap-1.5">{me.roles.map((r) => <Badge key={r.key} variant="secondary">{r.name}</Badge>)}</div></Row>
            </dl>
            <ChangePassword />
          </CardContent>
        </Card>
        <NotificationsCard me={me} />
        <Card className="lg:col-span-2">
          <CardHeader>
            <div><CardTitle>Effective permissions</CardTitle><CardDescription>Enforced by the RayHR backend on every request</CardDescription></div>
            <ShieldCheck className="text-muted-foreground size-4" />
          </CardHeader>
          <CardContent>
            <dl className="grid gap-x-8 sm:grid-cols-2 lg:grid-cols-3">
              {Object.entries(groups).map(([area, actions]) => (
                <Row key={area} label={area.charAt(0).toUpperCase() + area.slice(1)}>
                  <div className="flex flex-wrap gap-1">{actions.map((a) => <Badge key={a} variant="outline">{a.replace(/_/g, " ")}</Badge>)}</div>
                </Row>
              ))}
            </dl>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

const MODE_BADGE = {
  smtp: <Badge variant="success">Email is set up</Badge>,
  log: <Badge variant="warning">Development: logged, not sent</Badge>,
  not_configured: <Badge variant="muted">Email isn&apos;t set up</Badge>,
};

function NotificationsCard({ me }: { me: CurrentUser }) {
  const status = useEmailStatus();
  const prefs = useUpdatePreferences();
  const test = useSendTestEmail();
  const [testSentTo, setTestSentTo] = useState<string | null>(null);
  const canTest = can(me, "workflows.manage") || can(me, "organisation.manage");
  const mode = status.data?.mode;

  return (
    <Card className="lg:col-span-2">
      <CardHeader>
        <div><CardTitle>Notifications</CardTitle><CardDescription>RayHR always notifies you in the app. Email copies are optional.</CardDescription></div>
        <BellRing className="text-muted-foreground size-4" />
      </CardHeader>
      <CardContent className="space-y-4">
        <dl className="divide-y">
          <Row label="Email delivery">
            {status.isLoading ? <Skeleton className="h-5 w-40" /> : status.data && (
              <div className="space-y-1">
                {MODE_BADGE[status.data.mode]}
                <p className="text-muted-foreground text-xs">{status.data.description}</p>
              </div>
            )}
          </Row>
          <Row label="Email me">
            <label htmlFor="pref-email" className="flex items-start gap-2">
              <input id="pref-email" type="checkbox" className="accent-primary mt-0.5 size-4" checked={me.email_notifications}
                     disabled={prefs.isPending} onChange={(e) => prefs.mutate({ email_notifications: e.target.checked })} />
              <span>
                Send a copy of my approval requests, decisions and workflow notifications to <span className="font-medium">{me.email}</span>
                <span className="text-muted-foreground block text-xs">
                  {mode === "not_configured" ? "Takes effect once your organisation sets up email delivery." : "Workflows choose which of their notifications are emailed."}
                </span>
              </span>
            </label>
          </Row>
        </dl>
        <FormError message={prefs.error?.message ?? test.error?.message} />
        {canTest && (
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="outline" disabled={test.isPending || mode === "not_configured"}
                    onClick={() => test.mutate(undefined, { onSuccess: (m) => setTestSentTo(m.to_address) })}>
              <Send /> Send me a test email
            </Button>
            {testSentTo ? (
              <p className="text-muted-foreground text-xs" role="status">Queued for {testSentTo}. The worker sends it within a few seconds; check Automation Studio › Email for the result.</p>
            ) : mode === "not_configured" && (
              <p className="text-muted-foreground text-xs">Available once email delivery is set up.</p>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function ChangePassword() {
  const change = useChangePassword();
  const [open, setOpen] = useState(false);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [done, setDone] = useState(false);
  const mismatch = !!confirm && next !== confirm;

  if (!open) {
    return (
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Button variant="outline" size="sm" onClick={() => { setOpen(true); setDone(false); }}>Change password</Button>
        {done && <p className="text-success text-xs" role="status">Password changed. Your other sessions were signed out.</p>}
      </div>
    );
  }
  return (
    <form className="mt-3 space-y-3 border-t pt-4" onSubmit={(e) => {
      e.preventDefault();
      change.mutate({ current_password: current, new_password: next }, {
        onSuccess: () => { setOpen(false); setDone(true); setCurrent(""); setNext(""); setConfirm(""); },
      });
    }}>
      <FormField label="Current password" htmlFor="pw-current">
        <Input id="pw-current" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
      </FormField>
      <FormField label="New password" htmlFor="pw-new" hint="At least 12 characters. A phrase of a few unrelated words works well.">
        <Input id="pw-new" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
      </FormField>
      <FormField label="Repeat new password" htmlFor="pw-confirm" hint={mismatch ? "The passwords don't match." : undefined}>
        <Input id="pw-confirm" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)}
               aria-invalid={mismatch} />
      </FormField>
      <FormError message={change.error?.message} />
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={change.isPending || !current || next.length < 12 || next !== confirm}>Change password</Button>
        <Button type="button" size="sm" variant="ghost" onClick={() => { setOpen(false); change.reset(); }}>Cancel</Button>
      </div>
      <p className="text-muted-foreground text-xs">Changing your password signs you out of RayHR everywhere else.</p>
    </form>
  );
}
