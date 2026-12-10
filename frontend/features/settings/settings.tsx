"use client";

import { FlaskConical, KeyRound, ShieldCheck } from "lucide-react";

import { PageHeader } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useMe } from "@/services/queries";

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-1 py-3 sm:grid-cols-3">
      <dt className="text-muted-foreground text-sm">{label}</dt>
      <dd className="text-sm sm:col-span-2">{children}</dd>
    </div>
  );
}

export function SettingsView() {
  const { data: me } = useMe();
  if (!me) return <Skeleton className="h-96 rounded-xl" />;
  const groups = me.permissions.reduce<Record<string, string[]>>((acc, p) => {
    const [area, action] = p.split(".");
    (acc[area] ??= []).push(action);
    return acc;
  }, {});

  return (
    <div>
      <PageHeader title="Settings" description="Organisation profile, your account and access." />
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
          </CardContent>
        </Card>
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
            <p className="text-muted-foreground mt-4 text-xs">Role and user administration screens arrive with the Phase 7 security hardening work.</p>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
