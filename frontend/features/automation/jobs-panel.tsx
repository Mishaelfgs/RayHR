"use client";

import { useState } from "react";
import { CalendarClock, CheckCircle2, CircleAlert, Loader2, RotateCcw } from "lucide-react";

import { EmptyState, ErrorState } from "@/components/common/states";
import { FormError } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useJobRuns, useJobs, useRetryJobRun } from "@/services/queries";
import type { JobRun, JobRunStatus } from "@/types/api";
import { formatDateTime, relative } from "./labels";

const STATUS: Record<JobRunStatus, { label: string; variant: "success" | "destructive" | "secondary" }> = {
  succeeded: { label: "Done", variant: "success" },
  failed: { label: "Failed", variant: "destructive" },
  running: { label: "Running", variant: "secondary" },
};

/** "2026-12-11" → 11 Dec 2026, "2027-02" → February 2027, "2027" → 2027. */
function periodLabel(p: string) {
  if (p.length === 4) return p;
  const [y, m, d] = p.split("-").map(Number);
  if (!d) return new Date(y, m - 1, 1).toLocaleDateString("en-GB", { month: "long", year: "numeric" });
  return new Date(y, m - 1, d).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

function RunOutcome({ run }: { run: JobRun }) {
  if (run.status === "failed") {
    return (
      <span className="text-destructive">
        {run.error}
        <span className="text-muted-foreground block">
          {run.next_attempt_at ? `Attempt ${run.attempts} failed; retrying ${relative(run.next_attempt_at)}.` : `Gave up after ${run.attempts} attempts. HR managers were alerted.`}
        </span>
      </span>
    );
  }
  if (run.status === "running") return <span className="text-muted-foreground">Running since {formatDateTime(run.started_at)}</span>;
  return <span>{run.summary}</span>;
}

export function JobsPanel({ manage }: { manage: boolean }) {
  const jobs = useJobs();
  const [job, setJob] = useState("all");
  const [status, setStatus] = useState("all");
  const [page, setPage] = useState(1);
  const runs = useJobRuns({ job: job === "all" ? undefined : job, status: status === "all" ? undefined : status, page });
  const retry = useRetryJobRun();
  const names = Object.fromEntries((jobs.data ?? []).map((j) => [j.key, j.label]));

  return (
    <div className="space-y-4">
      <Card className="flex-row items-start gap-3 p-4">
        <CalendarClock className="text-muted-foreground mt-0.5 size-5 shrink-0" />
        <p className="text-muted-foreground text-sm">
          Built-in jobs the automation worker runs in your organisation&apos;s time zone. Each runs once per period, makes its changes
          through the same rules as people do, and records them in the audit trail. Leave that builds up monthly needs no job:
          balances are calculated from the rules whenever they&apos;re shown.
        </p>
      </Card>
      {jobs.isLoading ? <div className="grid gap-3 lg:grid-cols-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-40 rounded-xl" />)}</div>
        : jobs.isError ? <Card><ErrorState message={jobs.error.message} onRetry={() => jobs.refetch()} /></Card>
        : (
          <div className="grid gap-3 lg:grid-cols-3">
            {jobs.data!.map((j) => {
              const r = j.last_run;
              const Icon = !r ? CalendarClock : r.status === "failed" ? CircleAlert : r.status === "running" ? Loader2 : CheckCircle2;
              return (
                <Card key={j.key} className="gap-2 p-5">
                  <p className="font-medium">{j.label}</p>
                  <p className="text-muted-foreground text-xs">{j.cadence}</p>
                  <p className="text-sm">{j.description}</p>
                  <p className={"mt-1 flex items-start gap-1.5 text-xs " + (r?.status === "failed" ? "text-destructive" : "text-muted-foreground")}>
                    <Icon className="mt-px size-3.5 shrink-0" />
                    {r ? <span>Last run {formatDateTime(r.started_at)} for {periodLabel(r.period)}: {r.status === "failed" ? "failed" : r.summary ?? "running"}</span>
                      : <span>Hasn&apos;t run yet. It runs when the automation worker next checks, within a minute of starting.</span>}
                  </p>
                </Card>
              );
            })}
          </div>
        )}
      <Card>
        <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
          <div className="min-w-64 flex-1">
            <CardTitle>Job history</CardTitle>
            <CardDescription>Every run, newest first. Failed runs are retried after 1, 5, 15 and 60 minutes.</CardDescription>
          </div>
          <div className="flex flex-wrap gap-2">
            <Select value={job} onValueChange={(v) => { setPage(1); setJob(v); }}>
              <SelectTrigger className="w-60" aria-label="Job"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All jobs</SelectItem>
                {jobs.data?.map((j) => <SelectItem key={j.key} value={j.key}>{j.label}</SelectItem>)}
              </SelectContent>
            </Select>
            <Select value={status} onValueChange={(v) => { setPage(1); setStatus(v); }}>
              <SelectTrigger className="w-36" aria-label="Job status"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">Any status</SelectItem>
                {(Object.keys(STATUS) as JobRunStatus[]).map((s) => <SelectItem key={s} value={s}>{STATUS[s].label}</SelectItem>)}
              </SelectContent>
            </Select>
          </div>
        </CardHeader>
        {retry.error && <div className="px-6"><FormError message={retry.error.message} /></div>}
        {runs.isLoading ? <div className="space-y-2 px-6 pb-6">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-10" />)}</div>
          : runs.isError ? <ErrorState message={runs.error.message} onRetry={() => runs.refetch()} />
          : !runs.data!.items.length ? (
            <EmptyState icon={CalendarClock} title="No job runs"
                        description={job !== "all" || status !== "all" ? "Nothing matches these filters." : "Runs appear here once the automation worker is running."} />
          ) : (
            <>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="pl-6">Job</TableHead>
                    <TableHead>Period</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Outcome</TableHead>
                    <TableHead className="pr-6">Started</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {runs.data!.items.map((r) => (
                    <TableRow key={r.id}>
                      <TableCell className="pl-6 font-medium">{names[r.job_key] ?? r.job_key}</TableCell>
                      <TableCell className="text-sm whitespace-nowrap">{periodLabel(r.period)}</TableCell>
                      <TableCell><Badge variant={STATUS[r.status].variant}>{STATUS[r.status].label}</Badge></TableCell>
                      <TableCell className="max-w-md text-xs whitespace-normal">
                        <div className="flex items-start gap-2">
                          <div className="line-clamp-3 flex-1"><RunOutcome run={r} /></div>
                          {manage && r.status === "failed" && (
                            <Button size="sm" variant="outline" disabled={retry.isPending} onClick={() => retry.mutate(r.id)}><RotateCcw /> Retry</Button>
                          )}
                        </div>
                      </TableCell>
                      <TableCell className="text-muted-foreground pr-6 text-xs whitespace-nowrap">{formatDateTime(r.started_at)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              {runs.data!.total > runs.data!.page_size && (
                <div className="flex items-center justify-between border-t px-6 py-3 text-xs">
                  <span className="text-muted-foreground">Page {page} of {Math.ceil(runs.data!.total / runs.data!.page_size)} · {runs.data!.total} runs</span>
                  <div className="flex gap-2">
                    <Button size="sm" variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button>
                    <Button size="sm" variant="outline" disabled={page * runs.data!.page_size >= runs.data!.total} onClick={() => setPage(page + 1)}>Next</Button>
                  </div>
                </div>
              )}
            </>
          )}
      </Card>
    </div>
  );
}
