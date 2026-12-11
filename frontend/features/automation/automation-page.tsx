"use client";

import { useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { AlertTriangle, History, Pencil, Play, Plus, Power, PowerOff, Trash2, Workflow as WorkflowIcon } from "lucide-react";

import { EmptyState, ErrorState, PageHeader, RestrictedState } from "@/components/common/states";
import { FormError } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { can } from "@/lib/permissions";
import { cn, timeAgo } from "@/lib/utils";
import {
  useAutomationCatalogue, useAutomationSummary, useDeleteWorkflow, useMe, useWorkflowActive, useWorkflowRuns, useWorkflows,
} from "@/services/queries";
import type { AutomationCatalogue, Workflow } from "@/types/api";
import { WorkflowBuilder } from "./builder";
import { EmailLog } from "./email-log";
import { JobsPanel } from "./jobs-panel";
import { RUN_STATUS, RUN_STATUSES, RunStatusBadge, TRIGGER_ICON, describeStep, describeTrigger, formatDateTime, relative } from "./labels";
import { RunDrawer, RunNowDialog } from "./run-drawer";

type Tab = "workflows" | "runs" | "jobs" | "email";
const TABS: { key: Tab; label: string }[] = [
  { key: "workflows", label: "Workflows" }, { key: "runs", label: "Run history" }, { key: "jobs", label: "Scheduled jobs" }, { key: "email", label: "Email" },
];

export function AutomationPage() {
  const { data: me, isLoading } = useMe();
  const manage = can(me, "workflows.manage");
  const allowed = manage || can(me, "workflows.read");
  const summary = useAutomationSummary(allowed);
  const catalogue = useAutomationCatalogue(allowed);
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const [editing, setEditing] = useState<Workflow | "new" | null>(null);
  const [running, setRunning] = useState<Workflow | null>(null);
  const [runId, setRunId] = useState<string | null>(params.get("run"));

  if (isLoading || !me) return <Skeleton className="h-96 rounded-xl" />;
  if (!allowed) return <Card><RestrictedState permission="workflows.read" /></Card>;
  const tab: Tab = TABS.find((t) => t.key === params.get("tab"))?.key ?? "workflows";
  const go = (t: Tab, extra: Record<string, string> = {}) =>
    router.replace(`${pathname}?${new URLSearchParams({ tab: t, ...extra })}`, { scroll: false });
  const s = summary.data;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Automation Studio"
        description="Workflows that notify people, ask for approval and wait, started by HR events, a schedule or by hand."
        actions={manage && <Button onClick={() => setEditing("new")}><Plus /> New workflow</Button>}
      />
      {!!s?.stalled && (
        <Card className="border-warning/60 bg-warning/8 flex-row items-start gap-3 p-4">
          <AlertTriangle className="text-warning mt-0.5 size-5 shrink-0" />
          <div className="space-y-1 text-sm">
            <p className="font-medium">{s.stalled} run{s.stalled === 1 ? " is" : "s are"} due but no worker has picked {s.stalled === 1 ? "it" : "them"} up.</p>
            <p className="text-muted-foreground">
              {s.worker_last_seen_at ? `The worker was last seen ${timeAgo(s.worker_last_seen_at)}. ` : "No worker has run yet. "}
              Runs only move while the automation worker is running. Start it on the server with <code className="bg-muted rounded px-1">python -m app.automation.worker</code>.
            </p>
          </div>
        </Card>
      )}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[
          { label: "Workflows switched on", value: s?.active_workflows },
          { label: "Runs in the last 7 days", value: s?.runs_7d, hint: s ? `${s.completed_7d} completed` : undefined },
          { label: "Waiting", value: s?.waiting, hint: "For a person or a timer" },
          { label: "Failed in the last 7 days", value: s?.failed_7d, warn: !!s?.failed_7d, onClick: () => go("runs", { status: "failed" }) },
        ].map((t) => (
          <Card key={t.label} className={cn("p-4", t.onClick && "hover:bg-accent/50 cursor-pointer")} onClick={t.onClick}>
            <p className="text-muted-foreground text-xs">{t.label}</p>
            {summary.isLoading ? <Skeleton className="mt-2 h-7 w-12" /> : (
              <p className={cn("mt-1 text-2xl font-semibold tabular-nums", t.warn && "text-destructive")}>{t.value ?? "—"}</p>
            )}
            {t.hint && <p className="text-muted-foreground mt-0.5 text-xs">{t.hint}</p>}
          </Card>
        ))}
      </div>
      <div className="border-b" role="tablist">
        <div className="-mb-px flex gap-1 overflow-x-auto">
          {TABS.map(({ key: t, label }) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => go(t)}
                    className={cn("border-b-2 px-3 py-2 text-sm whitespace-nowrap transition-colors",
                      tab === t ? "border-primary text-foreground font-medium" : "text-muted-foreground hover:text-foreground border-transparent")}>
              {label}
              {t === "email" && !!s?.emails_failed_7d && <Badge variant="destructive" className="ml-1.5">{s.emails_failed_7d}</Badge>}
              {t === "jobs" && !!s?.jobs_failed && <Badge variant="destructive" className="ml-1.5">{s.jobs_failed}</Badge>}
            </button>
          ))}
        </div>
      </div>
      {tab === "workflows" ? (
        <Workflows manage={manage} catalogue={catalogue.data} onEdit={setEditing} onRun={setRunning}
                   onHistory={(w) => go("runs", { workflow: w.id })} />
      ) : tab === "jobs" ? (
        <JobsPanel manage={manage} />
      ) : tab === "email" ? (
        <EmailLog manage={manage} />
      ) : (
        <Runs workflowId={params.get("workflow")} status={params.get("status")}
              onFilter={(f) => go("runs", Object.fromEntries(Object.entries(f).filter(([, v]) => v)) as Record<string, string>)}
              onOpen={setRunId} />
      )}
      <WorkflowBuilder open={!!editing} workflow={editing === "new" ? null : editing} catalogue={catalogue.data} onClose={() => setEditing(null)}
                       onSaved={() => { setEditing(null); if (tab !== "workflows") go("workflows"); }} />
      <RunNowDialog workflow={running} onClose={() => setRunning(null)} onStarted={setRunId} />
      <RunDrawer runId={runId} manage={manage} catalogue={catalogue.data} onClose={() => setRunId(null)} />
    </div>
  );
}

function Workflows({ manage, catalogue, onEdit, onRun, onHistory }: {
  manage: boolean; catalogue: AutomationCatalogue | undefined; onEdit: (w: Workflow | "new") => void;
  onRun: (w: Workflow) => void; onHistory: (w: Workflow) => void;
}) {
  const q = useWorkflows();
  const active = useWorkflowActive();
  const [deleting, setDeleting] = useState<Workflow | null>(null);
  if (q.isLoading) return <div className="space-y-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-28 rounded-xl" />)}</div>;
  if (q.isError) return <Card><ErrorState message={q.error.message} onRetry={() => q.refetch()} /></Card>;
  if (!q.data!.length) {
    return (
      <Card>
        <EmptyState icon={WorkflowIcon} title="No workflows yet"
                    description={manage ? "Start from a template such as welcoming new starters or confirming approved leave." : "HR hasn't set any up."} />
        {manage && <div className="flex justify-center pb-6"><Button onClick={() => onEdit("new")}><Plus /> New workflow</Button></div>}
      </Card>
    );
  }
  return (
    <>
      <FormError message={active.error?.message} />
      <div className="grid gap-3 lg:grid-cols-2">
        {q.data!.map((w) => {
          const Icon = TRIGGER_ICON[w.trigger_type];
          return (
            <Card key={w.id} className={cn("gap-3 p-5", !w.is_active && "bg-muted/30")}>
              <div className="flex items-start gap-3">
                <div className={cn("grid size-9 shrink-0 place-items-center rounded-lg", w.is_active ? "bg-primary/10 text-primary" : "bg-muted text-muted-foreground")}>
                  <Icon className="size-4.5" />
                </div>
                <div className="min-w-0 flex-1 space-y-1">
                  <p className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{w.name}</span>
                    {w.is_active ? <Badge variant="success">On</Badge> : <Badge variant="muted">Off</Badge>}
                  </p>
                  <p className="text-muted-foreground text-xs">{describeTrigger(w, catalogue)}{w.conditions.length ? ` · ${w.conditions.length} start condition${w.conditions.length === 1 ? "" : "s"}` : ""}</p>
                </div>
              </div>
              {w.description && <p className="text-muted-foreground text-sm">{w.description}</p>}
              <ol className="flex flex-wrap gap-1.5">
                {w.steps.map((st, i) => <li key={i}><Badge variant="outline">{i + 1}. {describeStep(st)}</Badge></li>)}
              </ol>
              <p className="text-muted-foreground text-xs">
                {w.runs_total ? <>Last run {timeAgo(w.last_run_at!)} ({RUN_STATUS[w.last_run_status!].label.toLowerCase()}) · {w.runs_total} run{w.runs_total === 1 ? "" : "s"}</> : "Never run"}
                {w.next_run_at && <> · next {formatDateTime(w.next_run_at)} ({relative(w.next_run_at)})</>}
                {` · version ${w.version}`}{w.updated_by_name ? `, last changed by ${w.updated_by_name}` : ""}
              </p>
              <div className="flex flex-wrap gap-2 border-t pt-3">
                {manage && (
                  <Button size="sm" variant={w.is_active ? "outline" : "default"} disabled={active.isPending}
                          onClick={() => active.mutate({ id: w.id, active: !w.is_active })}>
                    {w.is_active ? <><PowerOff /> Switch off</> : <><Power /> Switch on</>}
                  </Button>
                )}
                {manage && w.trigger_type === "manual" && w.is_active && <Button size="sm" variant="outline" onClick={() => onRun(w)}><Play /> Run now</Button>}
                {manage && <Button size="sm" variant="ghost" onClick={() => onEdit(w)}><Pencil /> Edit</Button>}
                <Button size="sm" variant="ghost" onClick={() => onHistory(w)}><History /> Runs</Button>
                {manage && w.can_delete && (
                  <Button size="icon-sm" variant="ghost" className="ml-auto" aria-label={`Delete ${w.name}`} onClick={() => setDeleting(w)}><Trash2 /></Button>
                )}
              </div>
            </Card>
          );
        })}
      </div>
      <DeleteWorkflowDialog workflow={deleting} onClose={() => setDeleting(null)} />
    </>
  );
}

function DeleteWorkflowDialog({ workflow, onClose }: { workflow: Workflow | null; onClose: () => void }) {
  const del = useDeleteWorkflow();
  return (
    <Dialog open={!!workflow} onOpenChange={(v) => { if (!v) { del.reset(); onClose(); } }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete {workflow?.name}?</DialogTitle>
          <DialogDescription>It has never run, so nothing else refers to it. The deletion is recorded in the audit trail.</DialogDescription>
        </DialogHeader>
        <FormError message={del.error?.message} />
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Keep it</Button>
          <Button variant="destructive" disabled={del.isPending} onClick={() => workflow && del.mutate(workflow.id, { onSuccess: onClose })}>Delete</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function Runs({ workflowId, status, onFilter, onOpen }: {
  workflowId: string | null; status: string | null;
  onFilter: (f: { workflow?: string | null; status?: string | null }) => void; onOpen: (id: string) => void;
}) {
  const [page, setPage] = useState(1);
  const workflows = useWorkflows();
  const q = useWorkflowRuns({ workflow_id: workflowId ?? undefined, status: status ?? undefined, page });
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div className="min-w-64 flex-1">
          <CardTitle>Run history</CardTitle>
          <CardDescription>Every run, newest first. Open one to see each step, retries and errors.</CardDescription>
        </div>
        <div className="flex flex-wrap gap-2">
          <Select value={workflowId ?? "all"} onValueChange={(v) => { setPage(1); onFilter({ workflow: v === "all" ? null : v, status }); }}>
            <SelectTrigger className="w-56" aria-label="Workflow"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All workflows</SelectItem>
              {workflows.data?.map((w) => <SelectItem key={w.id} value={w.id}>{w.name}</SelectItem>)}
            </SelectContent>
          </Select>
          <Select value={status ?? "all"} onValueChange={(v) => { setPage(1); onFilter({ workflow: workflowId, status: v === "all" ? null : v }); }}>
            <SelectTrigger className="w-40" aria-label="Status"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">Any status</SelectItem>
              {RUN_STATUSES.map((st) => <SelectItem key={st} value={st}>{RUN_STATUS[st].label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
      </CardHeader>
      {q.isLoading ? <div className="space-y-2 px-6 pb-6">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-10" />)}</div>
        : q.isError ? <ErrorState message={q.error.message} onRetry={() => q.refetch()} />
        : !q.data!.items.length ? <EmptyState icon={History} title="No runs" description={workflowId || status ? "Nothing matches these filters." : "Runs appear here when a workflow that's switched on starts."} />
        : (
          <>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="pl-6">Workflow</TableHead>
                  <TableHead>About</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Progress</TableHead>
                  <TableHead className="pr-6">Started</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {q.data!.items.map((r) => (
                  <TableRow key={r.id} className="cursor-pointer" onClick={() => onOpen(r.id)}>
                    <TableCell className="pl-6">
                      <button className="text-left font-medium hover:underline" onClick={(e) => { e.stopPropagation(); onOpen(r.id); }}>{r.workflow_name}</button>
                      <p className="text-muted-foreground text-xs">{r.trigger === "manual" ? `By hand${r.started_by_name ? `, ${r.started_by_name}` : ""}` : r.trigger === "schedule" ? "Scheduled" : "Event"}</p>
                    </TableCell>
                    <TableCell className="text-sm">{r.subject ?? <span className="text-muted-foreground">—</span>}</TableCell>
                    <TableCell><RunStatusBadge status={r.status} /></TableCell>
                    <TableCell className="max-w-72 text-xs">
                      {r.status === "completed" ? `${r.step_count} of ${r.step_count} steps`
                        : r.status === "queued" && r.attempts && r.next_attempt_at ? `Retrying step ${r.current_step + 1} ${relative(r.next_attempt_at)}`
                        : ["failed", "stopped", "cancelled"].includes(r.status) ? <span className="line-clamp-2">{r.outcome ?? r.last_error}</span>
                        : `Step ${Math.min(r.current_step + 1, r.step_count)} of ${r.step_count}`}
                    </TableCell>
                    <TableCell className="text-muted-foreground pr-6 text-xs whitespace-nowrap">{formatDateTime(r.created_at)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {q.data!.total > q.data!.page_size && (
              <div className="flex items-center justify-between border-t px-6 py-3 text-xs">
                <span className="text-muted-foreground">Page {page} of {Math.ceil(q.data!.total / q.data!.page_size)} · {q.data!.total} runs</span>
                <div className="flex gap-2">
                  <Button size="sm" variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button>
                  <Button size="sm" variant="outline" disabled={page * q.data!.page_size >= q.data!.total} onClick={() => setPage(page + 1)}>Next</Button>
                </div>
              </div>
            )}
          </>
        )}
    </Card>
  );
}
