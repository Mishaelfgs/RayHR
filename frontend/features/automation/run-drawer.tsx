"use client";

import { useState } from "react";
import Link from "next/link";
import { ExternalLink, RotateCcw, X } from "lucide-react";

import { ErrorState } from "@/components/common/states";
import { EmployeePicker, type PickedEmployee } from "@/components/forms/employee-picker";
import { FormError, FormField } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { useCancelRun, useRetryRun, useRunWorkflow, useWorkflowRun } from "@/services/queries";
import type { AutomationCatalogue, RunDetail, StepRun, Workflow } from "@/types/api";
import { RunStatusBadge, STEP_STATUS, describeStep, formatDateTime, relative } from "./labels";

const TRIGGER_TEXT = { event: "Started by an event", schedule: "Started on schedule", manual: "Started by hand" } as const;

export function RunDrawer({ runId, manage, catalogue, onClose }: {
  runId: string | null; manage: boolean; catalogue: AutomationCatalogue | undefined; onClose: () => void;
}) {
  const q = useWorkflowRun(runId);
  return (
    <Sheet open={!!runId} onOpenChange={(v) => !v && onClose()}>
      <SheetContent side="right" className="bg-card w-full overflow-y-auto sm:w-[34rem]" aria-describedby={undefined}>
        <div className="flex items-center justify-between gap-2 border-b px-5 py-4">
          <SheetTitle className="truncate text-base font-semibold">{q.data?.workflow_name ?? "Run"}</SheetTitle>
          <Button size="icon-sm" variant="ghost" aria-label="Close" onClick={onClose}><X /></Button>
        </div>
        {q.isLoading ? <div className="space-y-3 p-5"><Skeleton className="h-20" /><Skeleton className="h-40" /></div>
          : q.isError ? <ErrorState message={q.error.message} onRetry={() => q.refetch()} />
          : q.data && <RunBody key={q.data.id} run={q.data} manage={manage} catalogue={catalogue} />}
      </SheetContent>
    </Sheet>
  );
}

function RunBody({ run, manage, catalogue }: { run: RunDetail; manage: boolean; catalogue: AutomationCatalogue | undefined }) {
  const retry = useRetryRun();
  const cancel = useCancelRun();
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const finished = ["completed", "stopped", "failed", "cancelled"].includes(run.status);
  const labels = new Map([...(catalogue?.events.flatMap((e) => e.fields) ?? []), ...(catalogue?.manual_fields ?? [])].map((f) => [f.key, f.label]));
  const context = Object.entries(run.context).filter(([, v]) => v);
  const byStep = new Map<number, StepRun[]>();
  for (const s of run.steps) byStep.set(s.step_index, [...(byStep.get(s.step_index) ?? []), s]);

  return (
    <div className="space-y-5 p-5">
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <RunStatusBadge status={run.status} />
          <span className="text-muted-foreground text-xs">
            {TRIGGER_TEXT[run.trigger]}{run.started_by_name ? ` (${run.started_by_name})` : ""} · {formatDateTime(run.created_at)} · version {run.workflow_version}
          </span>
        </div>
        {run.subject && <p className="text-sm">About <span className="font-medium">{run.subject}</span></p>}
        {run.outcome && <p className="text-sm">{run.outcome}</p>}
        {run.status === "queued" && run.attempts > 0 && run.next_attempt_at && (
          <p className="bg-warning/12 rounded-md px-3 py-2 text-xs">Attempt {run.attempts} failed. Trying again {relative(run.next_attempt_at)}.</p>
        )}
        {run.last_error && <p className="bg-destructive/10 text-destructive rounded-md px-3 py-2 font-mono text-xs break-words">{run.last_error}</p>}
        {run.waiting_approval_id && (
          <p className="text-sm">
            Waiting for a decision.{" "}
            <Link href="/command-centre#approvals" className="text-primary inline-flex items-center gap-1 hover:underline">Open the Approval Centre <ExternalLink className="size-3" /></Link>
          </p>
        )}
        {run.status === "waiting" && !run.waiting_approval_id && run.next_attempt_at && (
          <p className="text-muted-foreground text-xs">Resumes {relative(run.next_attempt_at)} ({formatDateTime(run.next_attempt_at)}).</p>
        )}
      </div>

      <section className="space-y-2">
        <h3 className="text-sm font-semibold">Steps</h3>
        <ol className="space-y-3">
          {run.definition.steps.map((step, i) => {
            const records = byStep.get(i) ?? [];
            const pending = !records.length;
            return (
              <li key={i} className="flex gap-3">
                <span className={cn("mt-1.5 size-2.5 shrink-0 rounded-full", pending ? "bg-border" : STEP_STATUS[records[records.length - 1].status].tone)} />
                <div className="min-w-0 flex-1 space-y-1">
                  <p className={cn("text-sm font-medium", pending && "text-muted-foreground")}>{i + 1}. {describeStep(step)}</p>
                  {pending && <p className="text-muted-foreground text-xs">{finished ? "Not run" : "Not reached yet"}</p>}
                  {records.map((r) => (
                    <div key={r.id} className="text-xs">
                      <p><Badge variant="outline" className="mr-1.5">{STEP_STATUS[r.status].label}</Badge>{r.summary}</p>
                      <p className="text-muted-foreground mt-0.5">
                        {r.attempt > 1 || r.status === "failed" ? `Attempt ${r.attempt} · ` : ""}{formatDateTime(r.started_at)}
                      </p>
                      {r.error && <p className="text-destructive mt-0.5 font-mono break-words">{r.error}</p>}
                    </div>
                  ))}
                </div>
              </li>
            );
          })}
        </ol>
      </section>

      {!!context.length && (
        <section className="space-y-2">
          <h3 className="text-sm font-semibold">Details the run used</h3>
          <p className="text-muted-foreground text-xs">Captured when the run started, so later changes to records don&apos;t alter it.</p>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            {context.map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="text-muted-foreground">{labels.get(k) ?? k}</dt>
                <dd className="min-w-0 break-words">{v}</dd>
              </div>
            ))}
          </dl>
        </section>
      )}

      {manage && (run.status === "failed" || !finished) && (
        <section className="space-y-3 border-t pt-4">
          <FormError message={retry.error?.message ?? cancel.error?.message} />
          {run.status === "failed" && (
            <Button size="sm" disabled={retry.isPending} onClick={() => retry.mutate(run.id)}>
              <RotateCcw /> Retry from step {run.current_step + 1}
            </Button>
          )}
          {!finished && !cancelling && <Button size="sm" variant="outline" onClick={() => setCancelling(true)}>Cancel run</Button>}
          {!finished && cancelling && (
            <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); cancel.mutate({ id: run.id, reason: reason.trim() }); }}>
              <FormField label="Why cancel it?" htmlFor="run-cancel-reason" required hint={run.waiting_approval_id ? "The pending approval is withdrawn too." : undefined}>
                <Input id="run-cancel-reason" autoFocus maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
              </FormField>
              <div className="flex gap-2">
                <Button type="submit" size="sm" variant="destructive" disabled={cancel.isPending || reason.trim().length < 3}>Cancel run</Button>
                <Button type="button" size="sm" variant="ghost" onClick={() => setCancelling(false)}>Keep it</Button>
              </div>
            </form>
          )}
        </section>
      )}
    </div>
  );
}

export function RunNowDialog({ workflow, onClose, onStarted }: {
  workflow: Workflow | null; onClose: () => void; onStarted: (runId: string) => void;
}) {
  const run = useRunWorkflow();
  const [person, setPerson] = useState<PickedEmployee | null>(null);
  const close = () => { setPerson(null); run.reset(); onClose(); };
  return (
    <Dialog open={!!workflow} onOpenChange={(v) => !v && close()}>
      <DialogContent>
        {workflow && (
          <form className="space-y-4" onSubmit={(e) => {
            e.preventDefault();
            run.mutate({ id: workflow.id, employee_id: person?.id }, { onSuccess: (r) => { close(); onStarted(r.id); } });
          }}>
            <DialogHeader>
              <DialogTitle>Run {workflow.name}</DialogTitle>
              <DialogDescription>
                {workflow.steps.map((s, i) => `${i + 1}. ${describeStep(s)}`).join(" · ")}
              </DialogDescription>
            </DialogHeader>
            <FormField label="Employee" htmlFor="run-person" required={workflow.needs_employee}
                       hint={workflow.needs_employee ? "The steps mention an employee." : "Optional: the steps don't mention one."}>
              <EmployeePicker id="run-person" value={person} onChange={setPerson} />
            </FormField>
            <FormError message={run.error?.message} />
            <DialogFooter>
              <Button type="button" variant="outline" onClick={close}>Cancel</Button>
              <Button type="submit" disabled={run.isPending || (workflow.needs_employee && !person)}>{run.isPending ? "Starting…" : "Start run"}</Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
