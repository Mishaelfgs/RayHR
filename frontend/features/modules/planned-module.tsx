"use client";

import { CheckCircle2, Construction } from "lucide-react";

import { PageHeader } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ALL_NAV_ITEMS } from "@/lib/navigation";
import { useCapabilities } from "@/services/queries";

/**
 * Honest placeholder for a module that is not built yet: states its delivery phase
 * (from the backend capability registry) and its planned scope. It shows no sample data.
 */
export function PlannedModule({ href, scope, guardrails }: { href: string; scope: string[]; guardrails?: string[] }) {
  const nav = ALL_NAV_ITEMS.find((i) => i.href === href)!;
  const { data } = useCapabilities();
  const cap = data?.modules.find((m) => m.key === nav.capability);

  return (
    <div>
      <PageHeader title={nav.title} description={nav.description}
                  actions={cap && <Badge variant="muted"><Construction /> Planned · Phase {cap.phase}</Badge>} />
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <div>
              <CardTitle>This module isn&apos;t available yet</CardTitle>
              <CardDescription>
                {cap?.detail ?? "Loading module status…"} Nothing on this page is simulated — when the module ships, it
                will show your organisation&apos;s real records.
              </CardDescription>
            </div>
            <span className="bg-muted text-muted-foreground flex size-9 shrink-0 items-center justify-center rounded-lg">
              <nav.icon className="size-[18px]" />
            </span>
          </CardHeader>
          <CardContent>
            <p className="mb-3 text-xs font-medium tracking-wide uppercase text-muted-foreground">Planned scope</p>
            <ul className="grid gap-2 sm:grid-cols-2">
              {scope.map((s) => (
                <li key={s} className="flex items-start gap-2 text-sm">
                  <CheckCircle2 className="text-muted-foreground/60 mt-0.5 size-4 shrink-0" /> {s}
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
        {guardrails && (
          <Card>
            <CardHeader>
              <div>
                <CardTitle>Governance by design</CardTitle>
                <CardDescription>Rules this module will enforce</CardDescription>
              </div>
            </CardHeader>
            <CardContent>
              <ul className="space-y-2.5 text-sm">
                {guardrails.map((g) => (
                  <li key={g} className="border-l-ray border-l-2 pl-3">{g}</li>
                ))}
              </ul>
            </CardContent>
          </Card>
        )}
      </div>
    </div>
  );
}
