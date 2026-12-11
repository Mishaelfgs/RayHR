"use client";

import { Fragment, useState } from "react";
import { ChevronDown, Eye } from "lucide-react";

import { EmptyState, ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn } from "@/lib/utils";
import { useAgentRuns, useAgentSummary } from "@/services/queries";
import type { OversightRun } from "@/types/api";
import { AGENT_LABEL, LEVEL_LABEL, RUN_STATUS, agentPath, toolLabel } from "./parts";

function when(v: string) {
  return new Date(v).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function OversightPanel() {
  const summary = useAgentSummary();
  const [status, setStatus] = useState("all");
  const [page, setPage] = useState(1);
  const runs = useAgentRuns({ status: status === "all" ? undefined : status, page });
  const [open, setOpen] = useState<string | null>(null);
  const s = summary.data;

  return (
    <div className="space-y-4">
      <Card className="flex-row items-start gap-3 p-4">
        <Eye className="text-muted-foreground mt-0.5 size-5 shrink-0" />
        <p className="text-muted-foreground text-sm">
          Every assistant request: who asked, which specialists and tools were used, what was prepared or changed, and how it ended.
          Questions and answers stay private to the person who asked. Changes also appear in the audit trail.
        </p>
      </Card>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        {[
          { label: "Requests in the last 7 days", value: s?.runs_7d, hint: s ? `from ${s.people_7d} ${s.people_7d === 1 ? "person" : "people"}` : undefined },
          { label: "Failed or blocked", value: s?.failed_7d, warn: !!s?.failed_7d },
          { label: "Changes prepared", value: s?.actions_proposed_7d },
          { label: "Changes made", value: s?.actions_executed_7d },
          { label: "Screening summaries", value: s?.screenings_7d, hint: s?.screenings_incomplete_7d ? `${s.screenings_incomplete_7d} failed or withheld` : undefined },
        ].map((t) => (
          <Card key={t.label} className="p-4">
            <p className="text-muted-foreground text-xs">{t.label}</p>
            {summary.isLoading ? <Skeleton className="mt-2 h-7 w-12" /> : (
              <p className={cn("mt-1 text-2xl font-semibold tabular-nums", t.warn && "text-destructive")}>{t.value ?? "—"}</p>
            )}
            {t.hint && <p className="text-muted-foreground text-xs">{t.hint}</p>}
          </Card>
        ))}
      </div>

      <Card className="gap-0 p-0">
        <CardHeader className="flex flex-wrap items-center gap-3 border-b px-5 py-4">
          <div className="mr-auto">
            <CardTitle>Requests</CardTitle>
            <CardDescription>Newest first.</CardDescription>
          </div>
          <Select value={status} onValueChange={(v) => { setStatus(v); setPage(1); }}>
            <SelectTrigger className="w-40" aria-label="Filter by outcome"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">Any outcome</SelectItem>
              {Object.entries(RUN_STATUS).map(([k, v]) => <SelectItem key={k} value={k}>{v.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </CardHeader>
        {runs.isError && <ErrorState message={runs.error.message} onRetry={() => runs.refetch()} />}
        {runs.isLoading && <Skeleton className="m-5 h-32" />}
        {runs.data?.items.length === 0 && <EmptyState icon={Eye} title="No requests yet" />}
        {!!runs.data?.items.length && (
          <div className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-8" />
                  <TableHead>When</TableHead>
                  <TableHead>Person</TableHead>
                  <TableHead>Outcome</TableHead>
                  <TableHead>Specialists</TableHead>
                  <TableHead>Tools</TableHead>
                  <TableHead>Changes</TableHead>
                  <TableHead className="text-right">Tokens</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {runs.data.items.map((r) => (
                  <Fragment key={r.id}>
                    <TableRow className="cursor-pointer" onClick={() => setOpen(open === r.id ? null : r.id)}>
                      <TableCell><ChevronDown className={cn("text-muted-foreground size-4 transition-transform", open === r.id && "rotate-180")} /></TableCell>
                      <TableCell className="whitespace-nowrap">{when(r.started_at)}</TableCell>
                      <TableCell>{r.user_name ?? "Removed user"}</TableCell>
                      <TableCell><Badge variant={RUN_STATUS[r.status].variant}>{RUN_STATUS[r.status].label}</Badge></TableCell>
                      <TableCell className="text-muted-foreground">{r.agents.filter((a) => a !== "assistant").map((a) => AGENT_LABEL[a] ?? a).join(", ") || "—"}</TableCell>
                      <TableCell>
                        {r.steps.filter((x) => x.kind === "tool").length}
                        {r.steps.some((x) => x.status !== "ok") && <span className="text-destructive"> · {r.steps.filter((x) => x.status !== "ok").length} not allowed</span>}
                      </TableCell>
                      <TableCell>{r.actions.length || "—"}</TableCell>
                      <TableCell className="text-muted-foreground text-right tabular-nums">{(r.input_tokens + r.output_tokens).toLocaleString()}</TableCell>
                    </TableRow>
                    {open === r.id && (
                      <TableRow className="hover:bg-transparent">
                        <TableCell />
                        <TableCell colSpan={7}><RunDetail run={r} /></TableCell>
                      </TableRow>
                    )}
                  </Fragment>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
        {runs.data && runs.data.total > runs.data.page_size && (
          <div className="flex items-center justify-end gap-2 border-t px-5 py-3 text-sm">
            <Button size="sm" variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button>
            <Button size="sm" variant="outline" disabled={page * runs.data.page_size >= runs.data.total} onClick={() => setPage(page + 1)}>Next</Button>
          </div>
        )}
      </Card>
    </div>
  );
}

function RunDetail({ run }: { run: OversightRun }) {
  return (
    <div className="grid gap-4 py-2 text-sm md:grid-cols-2">
      <div className="space-y-1">
        <p className="text-muted-foreground text-xs font-medium">Steps</p>
        {run.steps.length === 0 && <p className="text-muted-foreground">No tools used.</p>}
        <ol className="space-y-0.5">
          {run.steps.map((s, i) => (
            <li key={i} className={cn(s.status !== "ok" && "text-destructive")}>
              {s.kind === "handoff" ? `Handed over: ${agentPath(s.name)}` : `${toolLabel(s.name)} · ${AGENT_LABEL[s.agent] ?? s.agent}`}
              {s.status !== "ok" && ` (${s.status === "denied" ? "no access" : "not allowed by RayHR's rules"})`}
            </li>
          ))}
        </ol>
      </div>
      <div className="space-y-1">
        <p className="text-muted-foreground text-xs font-medium">Changes · {LEVEL_LABEL[run.autonomy_level]}</p>
        {run.actions.length === 0 && <p className="text-muted-foreground">None prepared.</p>}
        {run.actions.map((a, i) => (
          <p key={i}>{a.title} <Badge variant="muted" className="ml-1">{a.status}</Badge></p>
        ))}
        {run.error && <p className="text-destructive">{run.error}</p>}
        {run.model && <p className="text-muted-foreground text-xs">Model: {run.model}</p>}
      </div>
    </div>
  );
}
