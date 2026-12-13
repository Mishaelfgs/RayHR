"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import {
  AlertTriangle, BarChart3, CalendarClock, Copy, Download, FileSpreadsheet, History, Loader2, Lock, Pause, Pencil, Play, Plus,
  SlidersHorizontal, Trash2, Users, X,
} from "lucide-react";

import { EmptyState, ErrorState, PageHeader, RestrictedState } from "@/components/common/states";
import { FormError } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { downloadUrl } from "@/lib/api";
import { can } from "@/lib/permissions";
import { cn, formatDate } from "@/lib/utils";
import { formatDateTime, relative } from "@/features/automation/labels";
import {
  useCustomReports, useDeleteCustomReport, useMe, useReportCatalogue, useReportRun, useReportRuns, useReportSchedules, useSaveSchedule,
} from "@/services/queries";
import type { CurrentUser, CustomReport, ReportDefinition, ReportRun, ReportSchedule } from "@/types/api";
import { FORMAT_LABEL, RunStatusBadge, describeWhen, formatBytes, periodLabel, toInput } from "./labels";
import { RunDialog, type RunTarget } from "./run-dialog";
import { DeleteScheduleDialog, ScheduleDialog, type ScheduleTarget } from "./schedule-dialog";

type Tab = "reports" | "history" | "schedules";
const TABS: { key: Tab; label: string }[] = [
  { key: "reports", label: "Reports" }, { key: "history", label: "History" }, { key: "schedules", label: "Schedules" },
];
const ALL = "all";
const CUSTOM = "custom:";

export function ReportsPage() {
  const { data: me, isLoading } = useMe();
  const allowed = can(me, "reports.run");
  const catalogue = useReportCatalogue(allowed);
  const customs = useCustomReports(allowed);
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const [running, setRunning] = useState<RunTarget | null>(null);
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
        description="HR reports as CSV or Excel files, run now or delivered on a schedule. Each one shows only what your role already lets you see."
        actions={!!reports.length && (
          <>
            <Button asChild variant="outline"><Link href="/reports/builder"><SlidersHorizontal /> Build a report</Link></Button>
            <Button variant="outline" onClick={() => setScheduling({ seed: {} })}><CalendarClock /> New schedule</Button>
          </>
        )}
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
          <Catalogue me={me} reports={reports} customs={customs} onRun={setRunning} onRuns={(c) => go("history", { custom: c.id })} />
        ) : tab === "history" ? (
          <RunHistory reports={reports} customs={customs.data ?? []} reportKey={params.get("report")} customId={params.get("custom")}
                      scheduleId={params.get("schedule")} runId={params.get("run")}
                      onFilter={(f) => go("history", Object.fromEntries(Object.entries(f).filter(([, v]) => v)) as Record<string, string>)} />
        ) : (
          <Schedules me={me} reports={reports} onNew={() => setScheduling({ seed: {} })} onEdit={(s) => setScheduling({ schedule: s })}
                     onRuns={(s) => go("history", { schedule: s.id })} />
        )}
      <RunDialog target={running} onClose={() => setRunning(null)}
                 onSchedule={(t, p, format) => {
                   setRunning(null);
                   setScheduling({ seed: { report_key: t.report.key, custom_report_id: t.custom?.id ?? null, params: p, format } });
                 }}
                 onHistory={(id) => { setRunning(null); go("history", { run: id }); }} />
      {!!reports.length && <ScheduleDialog target={scheduling} catalogue={reports} customs={customs.data ?? []} me={me} onClose={() => setScheduling(null)} />}
    </div>
  );
}

// --- Catalogue ------------------------------------------------------------------------------

function Catalogue({ me, reports, customs, onRun, onRuns }: {
  me: CurrentUser; reports: ReportDefinition[]; customs: ReturnType<typeof useCustomReports>;
  onRun: (t: RunTarget) => void; onRuns: (c: CustomReport) => void;
}) {
  const [deleting, setDeleting] = useState<CustomReport | null>(null);
  const mine = (customs.data ?? []).filter((c) => reports.some((r) => r.key === c.report_key));
  return (
    <div className="space-y-6">
      {customs.isError ? <Card><ErrorState message={`Custom reports couldn't be loaded: ${customs.error.message}`} onRetry={() => customs.refetch()} /></Card>
        : customs.isLoading ? <Skeleton className="h-40 rounded-xl" />
        : !!mine.length && (
          <section className="space-y-3" aria-labelledby="custom-reports">
            <h2 id="custom-reports" className="text-sm font-medium">Custom reports</h2>
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {mine.map((c) => (
                <CustomCard key={c.id} me={me} custom={c} report={reports.find((r) => r.key === c.report_key)!}
                            onRun={onRun} onRuns={() => onRuns(c)} onDelete={() => setDeleting(c)} />
              ))}
            </div>
          </section>
        )}
      <section className="space-y-3" aria-labelledby="standard-reports">
        <h2 id="standard-reports" className="text-sm font-medium">Standard reports</h2>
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
                <Button size="sm" onClick={() => onRun({ report: r })}><Play /> Open</Button>
                <Button asChild size="sm" variant="ghost">
                  <Link href={`/reports/builder?base=${r.key}`} aria-label={`Customise ${r.name}`}><SlidersHorizontal /> Customise</Link>
                </Button>
              </div>
            </Card>
          ))}
        </div>
      </section>
      {customs.isSuccess && !mine.length && (
        <Card className="flex-row flex-wrap items-center gap-4 border-dashed p-5">
          <SlidersHorizontal className="text-muted-foreground size-5 shrink-0" />
          <div className="min-w-0 flex-1 space-y-0.5">
            <p className="font-medium">Build your own from a standard report</p>
            <p className="text-muted-foreground text-sm">
              Keep the columns you need, filter and sort the rows, or count them by department or month. Save it to run or schedule it again,
              and share it with colleagues who can run the same report.
            </p>
          </div>
          <Button asChild variant="outline"><Link href="/reports/builder"><Plus /> Build a report</Link></Button>
        </Card>
      )}
      <DeleteCustomDialog custom={deleting} onClose={() => setDeleting(null)} />
    </div>
  );
}

/** "3 columns · 2 filters · sorted by Available", from the saved definition. */
function describeSpec(report: ReportDefinition, c: CustomReport) {
  const label = (key: string) => report.columns.find((col) => col.key === key)?.label ?? key;
  const { spec } = c;
  const summary = spec.group_by.length > 0 || spec.totals.length > 0;
  const parts = summary
    ? [spec.group_by.length ? `Counts by ${spec.group_by.map((g) => `${label(g.column).toLowerCase()}${g.by === "value" ? "" : ` (${g.by})`}`).join(" and ")}` : "One summary row",
       spec.totals.length ? `${spec.totals.length} total${spec.totals.length > 1 ? "s" : ""}` : null]
    : [`${spec.columns.length} of ${report.columns.length} columns`];
  if (spec.filters.length) parts.push(`${spec.filters.length} filter${spec.filters.length > 1 ? "s" : ""}`);
  return parts.filter(Boolean).join(" · ");
}

function CustomCard({ me, custom: c, report, onRun, onRuns, onDelete }: {
  me: CurrentUser; custom: CustomReport; report: ReportDefinition; onRun: (t: RunTarget) => void; onRuns: () => void; onDelete: () => void;
}) {
  const yours = c.owner?.id === me.id;
  return (
    <Card className="gap-3 p-5">
      <div className="flex items-start gap-3">
        <div className="bg-primary/10 text-primary grid size-9 shrink-0 place-items-center rounded-lg"><SlidersHorizontal className="size-4.5" /></div>
        <div className="min-w-0 flex-1 space-y-1">
          <p className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{c.name}</span>
            {c.shared ? <Badge variant="secondary" className="gap-1"><Users className="size-3" /> Shared</Badge>
              : <Badge variant="muted" className="gap-1"><Lock className="size-3" /> Private</Badge>}
          </p>
          {c.description && <p className="text-muted-foreground text-sm">{c.description}</p>}
        </div>
      </div>
      <p className="text-muted-foreground text-xs">
        {sentence([`Built on ${report.name.toLowerCase()}`, describeSpec(report, c),
                   yours ? "by you" : c.owner ? `by ${c.owner.name}` : null,
                   c.schedules.length ? `${c.schedules.length} schedule${c.schedules.length > 1 ? "s" : ""}` : null])}
      </p>
      {c.can_edit && !yours && (
        <p className="flex gap-2 text-xs"><AlertTriangle className="text-warning size-3.5 shrink-0" />
          {c.owner ? `${c.owner.name} no longer has an active account` : "Nobody owns it now"}: editing it makes it yours.</p>
      )}
      <div className="mt-auto flex flex-wrap gap-2 border-t pt-3">
        <Button size="sm" onClick={() => onRun({ report, custom: c })}><Play /> Open</Button>
        {c.can_edit
          ? <Button asChild size="sm" variant="ghost"><Link href={`/reports/builder?id=${c.id}`} aria-label={`Edit ${c.name}`}><Pencil /> Edit</Link></Button>
          : <Button asChild size="sm" variant="ghost"><Link href={`/reports/builder?copy=${c.id}`} aria-label={`Copy ${c.name}`}><Copy /> Copy</Link></Button>}
        <Button size="sm" variant="ghost" onClick={onRuns}><History /> Runs</Button>
        {c.can_edit && <Button size="icon-sm" variant="ghost" className="ml-auto" aria-label={`Delete ${c.name}`} onClick={onDelete}><Trash2 /></Button>}
      </div>
    </Card>
  );
}

function DeleteCustomDialog({ custom, onClose }: { custom: CustomReport | null; onClose: () => void }) {
  const del = useDeleteCustomReport();
  const close = () => { del.reset(); onClose(); };
  const used = custom?.schedules ?? [];
  return (
    <Dialog open={!!custom} onOpenChange={(v) => !v && close()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete {custom?.name}?</DialogTitle>
          <DialogDescription>
            {custom?.shared ? "Nobody can run it any more, including the colleagues it's shared with. " : "You can't run it any more. "}
            Files it already produced stay in the history until they expire. The deletion is recorded in the audit trail.
          </DialogDescription>
        </DialogHeader>
        {used.length > 0 && (
          <p className="flex gap-2 text-sm">
            <AlertTriangle className="text-warning mt-0.5 size-4 shrink-0" />
            {used.length === 1 ? `The schedule '${used[0].name}' runs it. Delete that schedule first.`
              : `The schedules ${used.map((s) => `'${s.name}'`).join(", ")} run it. Delete those schedules first.`}
          </p>
        )}
        <FormError message={del.error?.message} />
        <DialogFooter>
          <Button variant="ghost" onClick={close}>Cancel</Button>
          <Button variant="destructive" disabled={del.isPending || used.length > 0} onClick={() => custom && del.mutate(custom.id, { onSuccess: close })}>
            {del.isPending && <Loader2 className="animate-spin" />} Delete report
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// --- History --------------------------------------------------------------------------------

function source(run: ReportRun) {
  if (run.requested_by) return run.requested_by.name;
  if (run.schedule) return <span className="inline-flex items-center gap-1"><CalendarClock className="size-3.5" />{run.schedule.name}</span>;
  return <span className="text-muted-foreground">A deleted schedule</span>;
}

function RunHistory({ reports, customs, reportKey, customId, scheduleId, runId, onFilter }: {
  reports: ReportDefinition[]; customs: CustomReport[]; reportKey: string | null; customId: string | null; scheduleId: string | null; runId: string | null;
  onFilter: (f: { report?: string; custom?: string; schedule?: string; run?: string }) => void;
}) {
  const runs = useReportRuns({
    report_key: customId ? undefined : reportKey ?? undefined, custom_report_id: customId ?? undefined, schedule_id: scheduleId ?? undefined,
  });
  const linked = useReportRun(runId);
  const rowRef = useRef<HTMLTableRowElement>(null);
  const inList = !!runId && !!runs.data?.some((r) => r.id === runId);
  useEffect(() => { if (inList) rowRef.current?.scrollIntoView({ block: "center", behavior: "smooth" }); }, [inList]);
  const scheduleName = runs.data?.find((r) => r.schedule?.id === scheduleId)?.schedule?.name;

  return (
    <div className="space-y-3">
      {runId && (linked.isError ? (
        <FormError message={`The report you followed a link to isn't available: ${linked.error.message}`} />
      ) : linked.data && <LinkedRun run={linked.data} onDismiss={() => onFilter({ report: reportKey ?? undefined, custom: customId ?? undefined, schedule: scheduleId ?? undefined })} />)}
      <div className="flex flex-wrap items-center gap-2">
        <Select value={customId ? CUSTOM + customId : reportKey ?? ALL}
                onValueChange={(v) => onFilter({
                  report: v === ALL || v.startsWith(CUSTOM) ? undefined : v, custom: v.startsWith(CUSTOM) ? v.slice(CUSTOM.length) : undefined,
                  schedule: scheduleId ?? undefined,
                })}>
          <SelectTrigger className="w-64" aria-label="Report"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All reports</SelectItem>
            <SelectGroup>
              <SelectLabel>Standard reports</SelectLabel>
              {reports.map((r) => <SelectItem key={r.key} value={r.key}>{r.name}</SelectItem>)}
            </SelectGroup>
            {(customs.length > 0 || customId) && (
              <SelectGroup>
                <SelectLabel>Custom reports</SelectLabel>
                {customs.map((c) => <SelectItem key={c.id} value={CUSTOM + c.id}>{c.name}</SelectItem>)}
                {customId && !customs.some((c) => c.id === customId) && <SelectItem value={CUSTOM + customId}>A custom report you can&apos;t see</SelectItem>}
              </SelectGroup>
            )}
          </SelectContent>
        </Select>
        {scheduleId && (
          <Badge variant="secondary" className="gap-1 py-1">
            Schedule: {scheduleName ?? "selected"}
            <button aria-label="Show every run" onClick={() => onFilter({ report: reportKey ?? undefined, custom: customId ?? undefined })}><X className="size-3" /></button>
          </Badge>
        )}
        <p className="text-muted-foreground ml-auto text-xs">Files are kept for 30 days. Only the 100 most recent runs are listed.</p>
      </div>
      <Card className="overflow-hidden p-0">
        {runs.isLoading ? <Skeleton className="m-4 h-40" />
          : runs.isError ? <ErrorState message={runs.error.message} onRetry={() => runs.refetch()} />
          : !runs.data!.length ? (
            <EmptyState icon={History} title={reportKey || customId || scheduleId ? "Not run yet" : "No reports run yet"}
                        description={reportKey || customId || scheduleId ? "Nobody has run this report in the last 30 days. Runs from now on appear here."
                          : "Reports you or your colleagues run, and those your schedules produce, appear here."} />
          )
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
