"use client";

import { useState } from "react";
import { Check, Cpu, Save, ShieldAlert } from "lucide-react";

import { ErrorState } from "@/components/common/states";
import { FormError, FormField } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { useAgentCatalogue, useAgentPolicy, useAgentStatus, useUpdateAgentPolicy } from "@/services/queries";
import type { AgentCatalogue, AgentPolicy, AutonomyLevel } from "@/types/api";

export function AgentSettings() {
  const policy = useAgentPolicy();
  const catalogue = useAgentCatalogue();
  if (policy.isError) return <ErrorState message={policy.error.message} onRetry={() => policy.refetch()} />;
  if (!policy.data || !catalogue.data) return <Skeleton className="h-96 rounded-xl" />;
  // Keyed so the form restarts from the saved policy after each save.
  return <SettingsForm key={policy.data.updated_at ?? "default"} policy={policy.data} catalogue={catalogue.data} />;
}

function SettingsForm({ policy, catalogue }: { policy: AgentPolicy; catalogue: AgentCatalogue }) {
  const save = useUpdateAgentPolicy();
  const [enabled, setEnabled] = useState(policy.enabled);
  const [level, setLevel] = useState<AutonomyLevel>(policy.default_level);
  const [roles, setRoles] = useState<Record<string, AutonomyLevel>>(policy.role_levels);
  const [limit, setLimit] = useState(String(policy.daily_run_limit));
  const limitNum = Number(limit);
  const limitOk = Number.isInteger(limitNum) && limitNum >= 1 && limitNum <= 1000;
  const label = Object.fromEntries(catalogue.levels.map((l) => [l.key, l.label]));

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (limitOk) save.mutate({ enabled, default_level: level, role_levels: roles, daily_run_limit: limitNum });
      }}
    >
      <Card>
        <CardHeader>
          <div>
            <CardTitle>Assistant</CardTitle>
            <CardDescription>Switching it off stops new requests for everyone. Past requests stay in Oversight.</CardDescription>
          </div>
        </CardHeader>
        <label className="flex items-center gap-3 px-6 text-sm">
          <input type="checkbox" className="accent-primary size-4" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
          Let people use the AI assistant
        </label>
        <ProviderNote />
      </Card>

      <Card>
        <CardHeader>
          <div>
            <CardTitle>Autonomy</CardTitle>
            <CardDescription>
              How far the assistant may go. Whatever the level, it acts only as the person asking, with their permissions, and has no way to
              approve requests, hire or reject candidates, rate performance, end employment or change pay.
          </CardDescription>
          </div>
        </CardHeader>
        <div className="grid gap-2 px-6 sm:grid-cols-2" role="radiogroup" aria-label="Default autonomy level">
          {catalogue.levels.map((l) => (
            <button
              key={l.key}
              type="button"
              role="radio"
              aria-checked={level === l.key}
              onClick={() => setLevel(l.key)}
              className={cn(
                "hover:border-ring/50 rounded-lg border p-3 text-left transition-colors",
                level === l.key && "border-primary bg-primary/5 ring-primary/20 ring-2",
              )}
            >
              <span className="flex items-center gap-2 text-sm font-medium">
                {l.label}
                {level === l.key && <Check className="text-primary size-4" />}
              </span>
              <span className="text-muted-foreground mt-1 block text-xs leading-relaxed">{l.description}</span>
            </button>
          ))}
        </div>
        <div className="space-y-2 px-6">
          <p className="text-sm font-medium">By role</p>
          <p className="text-muted-foreground text-xs">A person gets the highest level among their roles. Roles left on the default use the level above.</p>
          <div className="divide-y rounded-lg border">
            {catalogue.roles.map((r) => (
              <div key={r.key} className="flex flex-wrap items-center gap-3 px-3 py-2">
                <span className="mr-auto text-sm">{r.label}</span>
                <Select
                  value={roles[r.key] ?? "default"}
                  onValueChange={(v) => setRoles((prev) => {
                    const next = { ...prev };
                    if (v === "default") delete next[r.key];
                    else next[r.key] = v as AutonomyLevel;
                    return next;
                  })}
                >
                  <SelectTrigger className="w-56" aria-label={`Autonomy for ${r.label}`}><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="default">Default ({label[level]})</SelectItem>
                    {catalogue.levels.map((l) => <SelectItem key={l.key} value={l.key}>{l.label}</SelectItem>)}
                  </SelectContent>
                </Select>
              </div>
            ))}
          </div>
        </div>
        <div className="space-y-2 px-6 pb-2">
          <p className="text-sm font-medium">What it can prepare</p>
          <ul className="space-y-1 text-sm">
            {catalogue.actions.map((a) => (
              <li key={a.key} className="flex items-center gap-2">
                {a.label}
                <Badge variant={a.risk === "low" ? "secondary" : "warning"}>{a.risk} risk</Badge>
              </li>
            ))}
          </ul>
          <p className="text-muted-foreground text-xs">Each only for the person&apos;s own records, through the same checks as the usual screens.</p>
        </div>
      </Card>

      <Card>
        <CardHeader>
          <div>
            <CardTitle>Limits</CardTitle>
          </div>
        </CardHeader>
        <div className="max-w-xs px-6">
          <FormField label="AI requests per person in 24 hours" htmlFor="agent-limit" hint="Between 1 and 1000. Assistant requests and screening summaries both count.">
            <Input id="agent-limit" type="number" min={1} max={1000} value={limit} onChange={(e) => setLimit(e.target.value)} />
          </FormField>
        </div>
      </Card>

      <FormError message={save.error?.message} />
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" disabled={save.isPending || !limitOk}><Save /> Save settings</Button>
        {save.isSuccess && <span className="text-success text-sm">Saved.</span>}
        {policy.updated_by && policy.updated_at && (
          <span className="text-muted-foreground text-xs">
            Last changed by {policy.updated_by}, {new Date(policy.updated_at).toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" })}
          </span>
        )}
      </div>
    </form>
  );
}

/** Which AI service answers, set on the server. Free tiers often keep what they're sent. */
function ProviderNote() {
  const status = useAgentStatus().data;
  if (!status?.configured || !status.provider) return null;
  return (
    <div className="space-y-2 px-6 text-sm">
      <p className="text-muted-foreground flex items-center gap-2">
        <Cpu className="size-4 shrink-0" /> Runs on {status.provider}
        {status.model && <> · <code className="bg-muted rounded px-1 text-xs">{status.model}</code></>}
        <span className="text-xs">(set on the server)</span>
      </p>
      {status.provider !== "OpenAI" && (
        <p className="border-warning/40 bg-warning/10 flex gap-2 rounded-md border px-3 py-2">
          <ShieldAlert className="text-warning mt-0.5 size-4 shrink-0" />
          <span>
            Check this provider&apos;s data terms before using real employee or candidate records. Free tiers often allow the
            provider to keep and use what they&apos;re sent; use test data until you&apos;re on terms that don&apos;t.
          </span>
        </p>
      )}
    </div>
  );
}
