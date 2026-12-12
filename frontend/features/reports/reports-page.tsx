"use client";

import { useEffect, useRef, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import {
  AlertTriangle, BarChart3, CalendarClock, Download, FileSpreadsheet, History, Pause, Pencil, Play, Plus, Trash2, X,
} from "lucide-react";

import { EmptyState, ErrorState, PageHeader, RestrictedState } from "@/components/common/states";
import { FormError } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { downloadUrl } from "@/lib/api";
import { can } from "@/lib/permissions";
import { cn, formatDate } from "@/lib/utils";
import { formatDateTime, relative } from "@/features/automation/labels";
import { useMe, useReportCatalogue, useReportRun, useReportRuns, useReportSchedules, useSaveSchedule } from "@/services/queries";
import type { CurrentUser, ReportDefinition, ReportRun, ReportSchedule } from "@/types/api";
import { FORMAT_LABEL, RunStatusBadge, describeWhen, formatBytes, periodLabel, toInput } from "./labels";
import { RunDialog } from "./run-dialog";
import { DeleteScheduleDialog, ScheduleDialog, type ScheduleTarget } from "./schedule-dialog";

type Tab = "reports" | "history" | "schedules";
const TABS: { key: Tab; label: string }[] = [
  { key: "reports", label: "Reports" }, { key: "history", label: "History" }, { key: "schedules", label: "Schedules" },
];
const ALL = "all";

export function ReportsPage() {
  const { data: me, isLoading } = useMe();
  const allowed = can(me, "reports.run");
  const catalogue = useReportCatalogue(allowed);
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const [running, setRunning] = useState<ReportDefinition | null>(null);
  const [scheduling, setScheduling] = useState<ScheduleTarget | null>(null);

  if (isLoading || !me) return <Skeleton className="h-96 rounded-xl" />;
  if (!allowed) return <Card><RestrictedState permission="reports.run" /></Card>;
  const tab: Tab = TABS.find((t) => t.key === params.get("tab"))?.key ?? "reports";
  const go = (t: Tab, extra: Record<string, string> = {}) =>
    router.replace(`${pathname}?${new URLSearchParams({ tab: t, ...extra })}`, { scroll: false });
  const reports = catalogue.data ?? [];

  return (
    <div className="space-y-5">
      <PageHeader
        title="Reports"
        description="Standard HR reports as CSV or Excel files, run now or delivered on a schedule. Each one shows only what your role already lets you see."
        actions={!!reports.length && <Button variant="outline" onClick={() => setScheduling({ seed: {} })}><CalendarClock /> New schedule</Button>}
      />
      <div className="border-b" role="tablist">
        <div className="-mb-px flex gap-1 overflow-x-auto">
          {TABS.map(({ key: t, label }) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => go(t)}
                    className={cn("border-b-2 px-3 py-2 text-sm whitespace-nowrap transition-colors",
                      tab === t ? "border-primary text-foreground font-medium" : "text-muted-foreground hover:text-foreground border-transparent")}>
              {label}
            </button>
          ))}
        </div>
      </div>
      {catalogue.isError ? <Card><ErrorState message={catalogue.error.message} onRetry={() => catalogue.refetch()} /></Card>
        : catalogue.isLoading ? <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-40 rounded-xl" />)}</div>
        : !reports.length ? (
          <Card><EmptyState icon={BarChart3} title="No reports for your role"
                            description="Each report needs the permission for the data in it, such as reading all leave or managing recruitment. Ask an administrator if you need one." /></Card>
        ) : tab === "reports" ? (
          <Catalogue reports={reports} onRun={setRunning} />
        ) : tab === "history" ? (
          <RunHistory reports={reports} reportKey={params.get("report")} scheduleId={params.get("schedule")} runId={params.get("run")}
                      onFilter={(f) => go("history", Object.fromEntries(Object.entries(f).filter(([, v]) => v)) as Record<string, string>)} />
        ) : (
          <Schedules me={me} reports={reports} onNew={() => setScheduling({ seed: {} })} onEdit={(s) => setScheduling({ schedule: s })}
                     onRuns={(s) => go("history", { schedule: s.id })} />
        )}
      <RunDialog report={running} onClose={() => setRunning(null)}
                 onSchedule={(r, p, format) => { setRunning(null); setScheduling({ seed: { report_key: r.key, params: p, format } }); }}
                 onHistory={(id) => { setRunning(null); go("history", { run: id }); }} />
      {!!reports.length && <ScheduleDialog target={scheduling} catalogue={reports} me={me} onClose={() => setScheduling(null)} />}
    </div>
  );
}

// --- Catalogue ------------------------------------------------------------------------------

function Catalogue({ reports, onRun }: { reports: ReportDefinition[]; onRun: (r: ReportDefinition) => void }) {
  return (
    <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
      {reports.map((r) => (
        <Card key={r.key} className="gap-3 p-5">
          <div className="flex items-start gap-3">
            <div className="bg-primary/10 text-primary grid size-9 shrink-0 place-items-center rounded-lg"><FileSpreadsheet className="size-4.5" /></div>
            <div className="min-w-0 space-y-1">
              <p className="font-medium">{r.name}</p>
              <p className="text-muted-foreground text-sm">{r.description}</p>
            </div>
          </div>
          <p className="text-muted-foreground text-xs">
            {r.default_period ? `Default period: ${periodLabel(r, {})?.toLowerCase()}` : "As of today"}
            {` · ${r.columns.length} columns`}{r.department ? " · by department" : ""}
          </p>
          <div className="mt-auto flex gap-2 border-t pt-3">
            <Button size="sm" onClick={() => onRun(r)}><Play /> Open</Button>
          </div>
        </Card>
      ))}
    </div>
  );
}

// --- History --------------------------------------------------------------------------------

function source(run: ReportRun) {
  if (run.requested_by) return run.requested_by.name;
  if (run.schedule) return <span className="inline-flex items-center gap-1"><CalendarClock className="size-3.5" />{run.schedule.name}</span>;
  return <span className="text-muted-foreground">A deleted schedule</span>;
}

function RunHistory({ reports, reportKey, scheduleId, runId, onFilter }: {
  reports: ReportDefinition[]; reportKey: string | null; scheduleId: string | null; runId: string | null;
  onFilter: (f: { report?: string; schedule?: string; run?: string }) => void;
}) {
  const runs = useReportRuns({ report_key: reportKey ?? undefined, schedule_id: scheduleId ?? undefined });
  const linked = useReportRun(runId);
  const rowRef = useRef<HTMLTableRowElement>(null);
  const inList = !!runId && !!runs.data?.some((r) => r.id === runId);
  useEffect(() => { if (inList) rowRef.current?.scrollIntoView({ block: "center", behavior: "smooth" }); }, [inList]);
  const scheduleName = runs.data?.find((r) => r.schedule?.id === scheduleId)?.schedule?.name;

  return (
    <div className="space-y-3">
      {runId && (linked.isError ? (
        <FormError message={`The report you followed a link to isn't available: ${linked.error.message}`} />
      ) : linked.data && <LinkedRun run={linked.data} onDismiss={() => onFilter({ report: reportKey ?? undefined, schedule: scheduleId ?? undefined })} />)}
      <div className="flex flex-wrap items-center gap-2">
        <Select value={reportKey ?? ALL} onValueChange={(v) => onFilter({ report: v === ALL ? undefined : v, schedule: scheduleId ?? undefined })}>
          <SelectTrigger className="w-64" aria-label="Report"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All reports</SelectItem>
            {reports.map((r) => <SelectItem key={r.key} value={r.key}>{r.name}</SelectItem>)}
          </SelectContent>
        </Select>
        {scheduleId && (
          <Badge variant="secondary" className="gap-1 py-1">
            Schedule: {scheduleName ?? "selected"}
            <button aria-label="Show every run" onClick={() => onFilter({ report: reportKey ?? undefined })}><X className="size-3" /></button>
          </Badge>
        )}
        <p className="text-muted-foreground ml-auto text-xs">Files are kept for 30 days. Only the 100 most recent runs are listed.</p>
      </div>
      <Card className="overflow-hidden p-0">
        {runs.isLoading ? <Skeleton className="m-4 h-40" />
          : runs.isError ? <ErrorState message={runs.error.message} onRetry={() => runs.refetch()} />
          : !runs.data!.length ? <EmptyState icon={History} title="No reports run yet" description="Reports you or your colleagues run, and those your schedules produce, appear here." />
          : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Report</TableHead><TableHead>Period</TableHead><TableHead className="text-right">Rows</TableHead>
                    <TableHead>Status</TableHead><TableHead>Run by</TableHead><TableHead>When</TableHead><TableHead><span className="sr-only">Download</span></TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {runs.data!.map((r) => (
                    <TableRow key={r.id} ref={r.id === runId ? rowRef : undefined} className={cn(r.id === runId && "bg-primary/5")}>
                      <TableCell className="max-w-80">
                        <p className="truncate font-medium" title={r.title}>{r.title}</p>
                        {r.status === "failed" ? <p className="text-destructive text-xs">{r.error}</p>
                          : <p className="text-muted-foreground text-xs">{FORMAT_LABEL[r.format]}{r.size_bytes ? ` · ${formatBytes(r.size_bytes)}` : ""}</p>}
                      </TableCell>
                      <TableCell className="text-sm whitespace-nowrap">
                        {r.period_start && r.period_end ? `${formatDate(r.period_start)} to ${formatDate(r.period_end)}` : `As of ${formatDate(r.created_at)}`}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">{r.status === "failed" ? "—" : r.row_count.toLocaleString("en-GB")}</TableCell>
                      <TableCell><RunStatusBadge status={r.status} /></TableCell>
                      <TableCell className="text-sm">{source(r)}</TableCell>
                      <TableCell className="text-sm whitespace-nowrap">
                        {formatDateTime(r.created_at)}
                        {r.status === "succeeded" && r.expires_at && <p className="text-muted-foreground text-xs">Deleted {relative(r.expires_at)}</p>}
                      </TableCell>
                      <TableCell className="text-right">
                        {r.can_download && (
                          <Button asChild size="sm" variant="ghost">
                            <a href={downloadUrl(`/reports/runs/${r.id}/download`)} download aria-label={`Download ${r.title}`}><Download /> Download</a>
                          </Button>
                        )}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
      </Card>
    </div>
  );
}

/** The run a notification or email linked to, shown first whatever the filters. */
function LinkedRun({ run, onDismiss }: { run: ReportRun; onDismiss: () => void }) {
  return (
    <Card className="border-primary/40 bg-primary/5 flex-row flex-wrap items-center gap-3 p-4">
      <FileSpreadsheet className="text-primary size-5 shrink-0" />
      <div className="min-w-0 flex-1 text-sm">
        <p className="font-medium">{run.title}</p>
        <p className="text-muted-foreground text-xs">
          {run.schedule ? `From the schedule ${run.schedule.name}` : run.requested_by ? `Run by ${run.requested_by.name}` : "Scheduled"}
          {` · ${formatDateTime(run.created_at)}`}
          {run.status === "succeeded" ? ` · ${run.row_count.toLocaleString("en-GB")} rows` : run.status === "expired" ? " · its file was deleted after 30 days" : ` · failed: ${run.error}`}
        </p>
      </div>
      {run.can_download && (
        <Button asChild size="sm"><a href={downloadUrl(`/reports/runs/${run.id}/download`)} download><Download /> Download {FORMAT_LABEL[run.format]}</a></Button>
      )}
      <Button size="icon-sm" variant="ghost" aria-label="Dismiss" onClick={onDismiss}><X /></Button>
    </Card>
  );
}

// --- Schedules ------------------------------------------------------------------------------

/** "Leave taken · last month · Excel", starting with a capital whichever part comes first. */
function sentence(parts: (string | false | null | undefined)[]) {
  const text = parts.filter(Boolean).join(" · ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function Schedules({ me, reports, onNew, onEdit, onRuns }: {
  me: CurrentUser; reports: ReportDefinition[]; onNew: () => void; onEdit: (s: ReportSchedule) => void; onRuns: (s: ReportSchedule) => void;
}) {
  const q = useReportSchedules();
  const save = useSaveSchedule();
  const [deleting, setDeleting] = useState<ReportSchedule | null>(null);
  if (q.isLoading) return <div className="space-y-3">{[0, 1].map((i) => <Skeleton key={i} className="h-32 rounded-xl" />)}</div>;
  if (q.isError) return <Card><ErrorState message={q.error.message} onRetry={() => q.refetch()} /></Card>;
  if (!q.data!.length) {
    return (
      <Card>
        <EmptyState icon={CalendarClock} title="No scheduled reports"
                    description="Send a report every week or month. Recipients get a link to the file, never the file itself, and only people who could run the report can receive it." />
        <div className="flex justify-center pb-6"><Button onClick={onNew}><Plus /> New schedule</Button></div>
      </Card>
    );
  }
  return (
    <>
      <p className="text-muted-foreground text-sm">
        Schedules run with the permissions of whoever last saved them, in the organisation&apos;s time zone ({me.organisation.timezone}).
        You see the schedules for reports your role can run.
      </p>
      <FormError message={save.error?.message} />
      <div className="grid gap-3 lg:grid-cols-2">
        {q.data!.map((s) => {
          const report = reports.find((r) => r.key === s.report_key);
          const period = periodLabel(report, s.params);
          return (
            <Card key={s.id} className={cn("gap-3 p-5", !s.is_active && "bg-muted/30")}>
              <div className="flex items-start gap-3">
                <div className={cn("grid size-9 shrink-0 place-items-center rounded-lg", s.is_active ? "bg-primary/10 text-primary" : "bg-muted text-muted-foreground")}>
                  <CalendarClock className="size-4.5" />
                </div>
                <div className="min-w-0 flex-1 space-y-1">
                  <p className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{s.name}</span>
                    {s.is_active ? <Badge variant="success">On</Badge> : <Badge variant={s.paused_reason ? "warning" : "muted"}>Paused</Badge>}
                  </p>
                  <p className="text-muted-foreground text-xs">
                    {sentence([s.name !== s.report_name && s.report_name, period?.toLowerCase(), FORMAT_LABEL[s.format]])}
                  </p>
                </div>
              </div>
              {s.paused_reason && (
                <p className="flex gap-2 text-sm">
                  <AlertTriangle className="text-warning mt-0.5 size-4 shrink-0" />{s.paused_reason}
                </p>
              )}
              <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
                <dt className="text-muted-foreground">When</dt>
                <dd>{describeWhen(s)} ({s.timezone}){s.next_run_at && <span className="text-muted-foreground"> · next {formatDateTime(s.next_run_at)}, {relative(s.next_run_at)}</span>}</dd>
                <dt className="text-muted-foreground">To</dt>
                <dd>{s.recipients.length ? s.recipients.map((r) => r.name).join(", ") : <span className="text-muted-foreground">Nobody</span>}</dd>
                <dt className="text-muted-foreground">Owner</dt>
                <dd>{s.owner ? (s.owner.id === me.id ? "You" : s.owner.name) : <span className="text-muted-foreground">Nobody: edit it to take it over</span>}</dd>
                <dt className="text-muted-foreground">Last run</dt>
                <dd>{s.last_run ? <>{formatDateTime(s.last_run.created_at)} <RunStatusBadge status={s.last_run.status} /></> : <span className="text-muted-foreground">Not yet</span>}</dd>
              </dl>
              <div className="flex flex-wrap gap-2 border-t pt-3">
                <Button size="sm" variant={s.is_active ? "outline" : "default"} disabled={save.isPending}
                        onClick={() => save.mutate({ ...toInput(s), id: s.id, is_active: !s.is_active })}>
                  {s.is_active ? <><Pause /> Pause</> : <><Play /> Resume</>}
                </Button>
                <Button size="sm" variant="ghost" onClick={() => onEdit(s)}><Pencil /> Edit</Button>
                <Button size="sm" variant="ghost" onClick={() => onRuns(s)}><History /> Runs</Button>
                <Button size="icon-sm" variant="ghost" className="ml-auto" aria-label={`Delete ${s.name}`} onClick={() => setDeleting(s)}><Trash2 /></Button>
              </div>
            </Card>
          );
        })}
      </div>
      <DeleteScheduleDialog schedule={deleting} onClose={() => setDeleting(null)} />
    </>
  );
}
