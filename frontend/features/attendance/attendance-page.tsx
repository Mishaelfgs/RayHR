"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { CalendarClock, CheckCircle2, Link2Off, Pencil, Plus, Trash2, UserX } from "lucide-react";

import { EmptyState, ErrorState, PageHeader, RestrictedState } from "@/components/common/states";
import { EmployeePicker, type PickedEmployee } from "@/components/forms/employee-picker";
import { FormError, FormField } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { can } from "@/lib/permissions";
import { cn, formatDate } from "@/lib/utils";
import {
  useAbsences, useApprovals, useAttendanceSettings, useAttendanceStatus, useCancelCorrection, useCorrections, useDecideApproval,
  useDirectReports, useMe, useSaveAttendanceSettings, useTimesheet,
} from "@/services/queries";
import type { AttendanceCorrection, CorrectionStatus, CurrentUser, DayKind, PersonRef } from "@/types/api";
import { SectionSwitch } from "./section-switch";
import { ClockCard } from "./clock-card";
import { clockTime, formatMinutes, shiftDate, weekday } from "./time";
import { TimeDialog, type TimeDialogState } from "./time-dialog";

type Tab = "timesheet" | "absences" | "corrections" | "settings";
type Preset = "this_week" | "last_week" | "last_14" | "this_month";

function presetRange(p: Preset, today: string): [string, string] {
  const monday = shiftDate(today, -weekday(today));
  if (p === "this_week") return [monday, today];
  if (p === "last_week") return [shiftDate(monday, -7), shiftDate(monday, -1)];
  if (p === "this_month") return [`${today.slice(0, 8)}01`, today];
  return [shiftDate(today, -13), today];
}
const PRESETS: { key: Preset; label: string }[] = [
  { key: "this_week", label: "This week" }, { key: "last_week", label: "Last week" },
  { key: "last_14", label: "Last 14 days" }, { key: "this_month", label: "This month" },
];

const KIND: Record<DayKind, { label: string; variant: "success" | "default" | "muted" | "destructive" | "outline" | "warning" }> = {
  worked: { label: "Worked", variant: "success" },
  leave: { label: "Leave", variant: "default" },
  holiday: { label: "Holiday", variant: "muted" },
  weekend: { label: "Weekend", variant: "muted" },
  absent: { label: "No time recorded", variant: "destructive" },
  future: { label: "Upcoming", variant: "outline" },
  not_employed: { label: "Not employed", variant: "outline" },
  not_tracked: { label: "Not tracked", variant: "outline" },
};

const CORRECTION_VARIANT: Record<CorrectionStatus, "warning" | "success" | "destructive" | "muted"> = {
  pending: "warning", approved: "success", rejected: "destructive", cancelled: "muted",
};

export function AttendancePage() {
  const { data: me, isLoading } = useMe();
  const allowed = can(me, "attendance.record") || can(me, "attendance.read_all");
  const status = useAttendanceStatus(allowed);
  const reports = useDirectReports(me?.employee_id ?? "");
  const [tab, setTab] = useState<Tab>("timesheet");
  const [dialog, setDialog] = useState<TimeDialogState | null>(null);

  if (isLoading || !me) return <Skeleton className="h-96 rounded-xl" />;
  if (!allowed) return <Card><RestrictedState permission="attendance.record" /></Card>;
  const readAll = can(me, "attendance.read_all");
  const manage = can(me, "attendance.manage");
  const hasTeam = (reports.data?.length ?? 0) > 0;
  const linked = !!me.employee_id;
  const s = status.data;
  const tabs: { key: Tab; label: string; show: boolean }[] = [
    { key: "timesheet", label: "Timesheet", show: true },
    { key: "absences", label: "Absences", show: hasTeam || readAll },
    { key: "corrections", label: "Corrections", show: true },
    { key: "settings", label: "Settings", show: manage },
  ];

  return (
    <div className="space-y-5">
      <PageHeader title="Leave & Attendance" description="Time is worked out from clock-in and clock-out records by plain arithmetic in the backend." />
      <SectionSwitch current="attendance" />
      {linked && can(me, "attendance.record") ? (
        <ClockCard status={s} onRequestCorrection={() => s?.open_record && setDialog({ mode: "correction", record: s.open_record })} />
      ) : !linked && (
        <Card><EmptyState icon={Link2Off} title="Your account isn't linked to an employee record"
                           description="You can review others' attendance, but there's nothing for you to clock." /></Card>
      )}
      <div className="border-b" role="tablist">
        <div className="-mb-px flex gap-1 overflow-x-auto">
          {tabs.filter((t) => t.show).map((t) => (
            <button key={t.key} role="tab" aria-selected={tab === t.key} onClick={() => setTab(t.key)}
                    className={cn("border-b-2 px-3 py-2 text-sm whitespace-nowrap transition-colors",
                      tab === t.key ? "border-primary text-foreground font-medium" : "text-muted-foreground hover:text-foreground border-transparent")}>
              {t.label}
            </button>
          ))}
        </div>
      </div>
      {!s ? <Skeleton className="h-72 rounded-xl" /> : (
        <>
          {tab === "timesheet" && <TimesheetTab me={me} readAll={readAll} manage={manage} reports={reports.data ?? []} tz={s.timezone} today={s.today} onDialog={setDialog} />}
          {tab === "absences" && (hasTeam || readAll) && <AbsencesTab today={s.today} manage={manage} onSettings={() => setTab("settings")} />}
          {tab === "corrections" && <CorrectionsTab tz={s.timezone} showTeam={hasTeam || readAll} canRequest={linked} today={s.today}
                                                    onNew={() => setDialog({ mode: "correction", record: null })} />}
          {tab === "settings" && manage && <SettingsTab />}
          <TimeDialog state={dialog} tz={s.timezone} today={s.today} onClose={() => setDialog(null)} />
        </>
      )}
    </div>
  );
}

function RangePicker({ preset, setPreset }: { preset: Preset; setPreset: (p: Preset) => void }) {
  return (
    <Select value={preset} onValueChange={(x) => setPreset(x as Preset)}>
      <SelectTrigger className="w-36" aria-label="Period"><SelectValue /></SelectTrigger>
      <SelectContent>{PRESETS.map((p) => <SelectItem key={p.key} value={p.key}>{p.label}</SelectItem>)}</SelectContent>
    </Select>
  );
}

// --- Timesheet -----------------------------------------------------------------------------

function TimesheetTab({ me, readAll, manage, reports, tz, today, onDialog }: {
  me: CurrentUser; readAll: boolean; manage: boolean; reports: { id: string; full_name: string; job_title: string }[];
  tz: string; today: string; onDialog: (d: TimeDialogState) => void;
}) {
  const [picked, setPicked] = useState<PickedEmployee | null>(null);
  const [preset, setPreset] = useState<Preset>("this_week");
  const employeeId = picked?.id ?? me.employee_id ?? "";
  const [start, end] = presetRange(preset, today);
  const q = useTimesheet(employeeId, start, end);
  const mine = employeeId === me.employee_id;

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <CardTitle>{q.data && !mine ? `${q.data.employee.full_name}'s timesheet` : "Timesheet"}</CardTitle>
          <CardDescription>
            {q.data ? `${formatMinutes(q.data.total_minutes)} over ${q.data.days_worked} day${q.data.days_worked === 1 ? "" : "s"}`
              + (q.data.days_absent ? ` · ${q.data.days_absent} without time recorded` : "") : "Times in " + tz}
          </CardDescription>
        </div>
        <div className="flex flex-wrap gap-2">
          {readAll ? (
            <div className="w-56"><EmployeePicker id="ts-emp" value={picked} onChange={setPicked} placeholder={me.employee_id ? "Me" : "Choose an employee"} /></div>
          ) : reports.length > 0 && (
            <Select value={picked?.id ?? "me"} onValueChange={(x) => setPicked(x === "me" ? null : reports.find((r) => r.id === x) ?? null)}>
              <SelectTrigger className="w-52" aria-label="Whose timesheet"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="me">Me</SelectItem>
                {reports.map((r) => <SelectItem key={r.id} value={r.id}>{r.full_name}</SelectItem>)}
              </SelectContent>
            </Select>
          )}
          <RangePicker preset={preset} setPreset={setPreset} />
          {manage && q.data && (
            <Button variant="outline" onClick={() => onDialog({ mode: "manual", employee: q.data!.employee })}><Plus /> Add record</Button>
          )}
        </div>
      </CardHeader>
      {!employeeId ? <EmptyState icon={CalendarClock} title="Choose an employee" description="Pick someone to see their timesheet." />
        : q.isLoading ? <div className="space-y-2 px-6 pb-6">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-12" />)}</div>
        : q.isError ? <ErrorState message={q.error.message} onRetry={() => q.refetch()} />
        : (
          <ul className="divide-y border-t">
            {q.data!.days.map((d) => (
              <li key={d.date} className="grid gap-2 px-6 py-3 sm:grid-cols-[10rem_1fr_6rem] sm:items-start">
                <div>
                  <p className="text-sm font-medium">{formatDate(d.date, true)}, {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][weekday(d.date)]}</p>
                  <Badge variant={KIND[d.kind].variant} className="mt-1">{KIND[d.kind].label}</Badge>
                </div>
                <div className="space-y-1.5 text-sm">
                  {d.leave && <p className="text-muted-foreground">{d.leave}</p>}
                  {d.holiday && <p className="text-muted-foreground">{d.holiday}</p>}
                  {d.records.map((r) => (
                    <div key={r.id} className="flex flex-wrap items-center gap-x-3 gap-y-1">
                      <span className="tabular-nums">{clockTime(r.clock_in, tz)} – {r.clock_out ? clockTime(r.clock_out, tz) : "now"}</span>
                      {r.clock_out && r.break_minutes > 0 && <span className="text-muted-foreground text-xs">{r.break_minutes} min break</span>}
                      {r.source !== "clock" && <Badge variant="outline" className="text-[10px]">{r.source === "manual" ? "HR entry" : "Corrected"}</Badge>}
                      <span className="ml-auto flex gap-1">
                        {mine && r.clock_out && (
                          <Button size="sm" variant="ghost" onClick={() => onDialog({ mode: "correction", record: r })}>Request correction</Button>
                        )}
                        {manage && r.clock_out && <Button size="icon-sm" variant="ghost" aria-label="Edit record" onClick={() => onDialog({ mode: "edit", record: r })}><Pencil /></Button>}
                        {manage && <Button size="icon-sm" variant="ghost" aria-label="Delete record" onClick={() => onDialog({ mode: "delete", record: r })}><Trash2 /></Button>}
                      </span>
                    </div>
                  ))}
                  {mine && d.kind === "absent" && (
                    <Button size="sm" variant="link" className="h-auto px-0" onClick={() => onDialog({ mode: "correction", record: null, date: d.date })}>
                      Add missing time
                    </Button>
                  )}
                </div>
                <p className="text-sm tabular-nums sm:text-right">{d.minutes ? formatMinutes(d.minutes) : ""}</p>
              </li>
            ))}
          </ul>
        )}
    </Card>
  );
}

// --- Absences ------------------------------------------------------------------------------

function AbsencesTab({ today, manage, onSettings }: { today: string; manage: boolean; onSettings: () => void }) {
  const [preset, setPreset] = useState<Preset>("last_14");
  const [start, end] = presetRange(preset, shiftDate(today, -1));
  const q = useAbsences(start, end);
  const grouped = useMemo(() => {
    const m = new Map<string, { employee: PersonRef; dates: string[] }>();
    for (const r of q.data?.rows ?? []) {
      const g = m.get(r.employee.id) ?? { employee: r.employee, dates: [] };
      g.dates.push(r.date);
      m.set(r.employee.id, g);
    }
    return [...m.values()].sort((a, b) => b.dates.length - a.dates.length);
  }, [q.data]);

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <CardTitle>Working days without time recorded</CardTitle>
          <CardDescription>
            Weekdays that aren&apos;t public holidays, with no clock-in and no approved leave. Today isn&apos;t included.
            Only active and onboarding staff are checked. This is a prompt to check in with people, not a judgement.
          </CardDescription>
        </div>
        <RangePicker preset={preset} setPreset={setPreset} />
      </CardHeader>
      {q.isLoading ? <div className="space-y-2 px-6 pb-6">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-12" />)}</div>
        : q.isError ? <ErrorState message={q.error.message} onRetry={() => q.refetch()} />
        : !q.data!.tracking_from ? (
          <EmptyState icon={CalendarClock} title="Attendance tracking hasn't started"
                      description="HR sets the date from which missing time counts as an absence.">
            {manage && <Button size="sm" variant="outline" onClick={onSettings}>Set the start date</Button>}
          </EmptyState>
        ) : grouped.length === 0 ? (
          <EmptyState icon={CheckCircle2} title="Nothing missing"
                      description={`Everyone checked (${q.data!.employees_checked}) has time or leave recorded for each working day.`} />
        ) : (
          <>
            <p className="text-muted-foreground px-6 pb-3 text-xs">
              Counting from {formatDate(q.data!.tracking_from)} · {grouped.length} of {q.data!.employees_checked} people
            </p>
            <ul className="divide-y border-t">
              {grouped.map((g) => (
                <li key={g.employee.id} className="grid gap-2 px-6 py-3 sm:grid-cols-[16rem_1fr] sm:items-center">
                  <div className="flex items-center gap-2">
                    <UserX className="text-muted-foreground size-4 shrink-0" />
                    <span className="min-w-0">
                      <Link href={`/people/${g.employee.id}`} className="block truncate text-sm font-medium hover:underline">{g.employee.full_name}</Link>
                      <span className="text-muted-foreground block truncate text-xs">{g.dates.length} day{g.dates.length === 1 ? "" : "s"} · {g.employee.job_title}</span>
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {g.dates.map((d) => <Badge key={d} variant="outline">{formatDate(d, true)}</Badge>)}
                  </div>
                </li>
              ))}
            </ul>
          </>
        )}
    </Card>
  );
}

// --- Corrections ---------------------------------------------------------------------------

function CorrectionRow({ c, tz, showWho, decidable }: { c: AttendanceCorrection; tz: string; showWho: boolean; decidable: boolean }) {
  const cancel = useCancelCorrection();
  const [deciding, setDeciding] = useState<"approve" | "reject" | null>(null);
  return (
    <li className="grid gap-2 px-6 py-3.5 sm:grid-cols-[1fr_auto] sm:items-start">
      <div className="min-w-0 space-y-1 text-sm">
        <p className="flex flex-wrap items-center gap-2">
          {showWho && <span className="font-medium">{c.employee.full_name}</span>}
          <span className={showWho ? "" : "font-medium"}>{formatDate(c.work_date)}</span>
          <span className="tabular-nums">{clockTime(c.clock_in, tz)} – {clockTime(c.clock_out, tz)}</span>
          {c.break_minutes > 0 && <span className="text-muted-foreground text-xs">{c.break_minutes} min break</span>}
          <Badge variant={CORRECTION_VARIANT[c.status]}>{c.status === "pending" ? "Awaiting decision" : c.status[0].toUpperCase() + c.status.slice(1)}</Badge>
        </p>
        <p className="text-muted-foreground text-xs">{c.record_id || c.previous ? "Fix to an existing record" : "Missing time"} · {c.reason}</p>
        {c.previous && (
          <p className="text-muted-foreground text-xs">
            Was {clockTime(c.previous.clock_in, tz)} – {c.previous.clock_out ? clockTime(c.previous.clock_out, tz) : "open"}
          </p>
        )}
        {c.decision_note && <p className="text-xs">Decision note: {c.decision_note}</p>}
        <FormError message={cancel.error?.message} />
      </div>
      <div className="flex gap-2">
        {c.can_cancel && <Button size="sm" variant="outline" disabled={cancel.isPending} onClick={() => cancel.mutate(c.id)}>Withdraw</Button>}
        {decidable && (
          <>
            <Button size="sm" variant="outline" onClick={() => setDeciding("reject")}>Reject</Button>
            <Button size="sm" onClick={() => setDeciding("approve")}>Approve</Button>
          </>
        )}
      </div>
      {deciding && c.approval_id && <DecideDialog approvalId={c.approval_id} decision={deciding} who={c.employee.full_name} onClose={() => setDeciding(null)} />}
    </li>
  );
}

function DecideDialog({ approvalId, decision, who, onClose }: { approvalId: string; decision: "approve" | "reject"; who: string; onClose: () => void }) {
  const decide = useDecideApproval();
  const [note, setNote] = useState("");
  const reject = decision === "reject";
  return (
    <Dialog open onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="sm:max-w-md">
        <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); decide.mutate({ id: approvalId, decision, note: note.trim() || undefined }, { onSuccess: onClose }); }}>
          <DialogHeader>
            <DialogTitle>{reject ? "Reject" : "Approve"} {who}&apos;s correction?</DialogTitle>
            <DialogDescription>{reject ? "Their records stay as they are." : "Their time record is updated straight away."} The decision is recorded in the audit trail.</DialogDescription>
          </DialogHeader>
          <FormField label={reject ? "Reason (required)" : "Note"} htmlFor="dc-note">
            <Textarea id="dc-note" rows={2} required={reject} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
          </FormField>
          <FormError message={decide.error?.message} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
            <Button type="submit" variant={reject ? "destructive" : "default"} disabled={decide.isPending || (reject && !note.trim())}>
              {decide.isPending ? "Saving…" : reject ? "Reject" : "Approve"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function CorrectionsTab({ tz, showTeam, canRequest, onNew }: { tz: string; showTeam: boolean; canRequest: boolean; today: string; onNew: () => void }) {
  const { data: me } = useMe();
  const mine = useCorrections("mine", undefined, canRequest);
  const team = useCorrections("team", "pending", showTeam);
  const approvals = useApprovals("pending", can(me, "approvals.read"));
  const decidable = useMemo(
    () => new Set((approvals.data?.items ?? []).filter((a) => a.can_decide).map((a) => a.id)),
    [approvals.data],
  );
  const teamItems = (team.data ?? []).filter((c) => c.employee.id !== me?.employee_id);
  return (
    <div className="space-y-4">
      {showTeam && (
        <Card>
          <CardHeader>
            <div>
              <CardTitle>Waiting for a decision</CardTitle>
              <CardDescription>Corrections from people whose attendance you oversee. They also appear in the Approval Centre.</CardDescription>
            </div>
          </CardHeader>
          {team.isLoading ? <Skeleton className="mx-6 mb-6 h-16" /> : team.isError ? <ErrorState message={team.error.message} onRetry={() => team.refetch()} />
            : teamItems.length === 0 ? <EmptyState icon={CheckCircle2} title="Nothing to decide" description="New correction requests will show here." />
            : <ul className="divide-y border-t">{teamItems.map((c) => <CorrectionRow key={c.id} c={c} tz={tz} showWho decidable={!!c.approval_id && decidable.has(c.approval_id)} />)}</ul>}
        </Card>
      )}
      {canRequest && (
        <Card>
          <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              <CardTitle>My corrections</CardTitle>
              <CardDescription>Ask for a fix when you forgot to clock in or out. Your line manager decides.</CardDescription>
            </div>
            <Button variant="outline" onClick={onNew}><Plus /> Add missing time</Button>
          </CardHeader>
          {mine.isLoading ? <Skeleton className="mx-6 mb-6 h-16" /> : mine.isError ? <ErrorState message={mine.error.message} onRetry={() => mine.refetch()} />
            : mine.data!.length === 0 ? <EmptyState icon={CalendarClock} title="No corrections" description="Requests you make will show here with their outcome." />
            : <ul className="divide-y border-t">{mine.data!.map((c) => <CorrectionRow key={c.id} c={c} tz={tz} showWho={false} decidable={false} />)}</ul>}
        </Card>
      )}
    </div>
  );
}

// --- Settings ------------------------------------------------------------------------------

function SettingsTab() {
  const q = useAttendanceSettings();
  const save = useSaveAttendanceSettings();
  const [value, setValue] = useState<string | null>(null);
  const current = value ?? q.data?.tracking_from ?? "";
  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>Attendance tracking</CardTitle>
          <CardDescription>
            Missing time only counts as an absence from this date. Set it to the day people started clocking in, so earlier
            days aren&apos;t reported as absences.
          </CardDescription>
        </div>
      </CardHeader>
      <CardContent>
        {q.isLoading ? <Skeleton className="h-10 w-64" /> : (
          <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); save.mutate({ tracking_from: current || null }, { onSuccess: () => setValue(null) }); }}>
            <FormField label="Tracking starts on" htmlFor="at-from">
              <Input id="at-from" type="date" className="w-48" value={current} onChange={(e) => setValue(e.target.value)} />
            </FormField>
            <Button type="submit" disabled={save.isPending || value === null}>{save.isPending ? "Saving…" : "Save"}</Button>
            {save.isSuccess && value === null && <span className="text-muted-foreground text-xs" role="status">Saved</span>}
          </form>
        )}
        <FormError message={save.error?.message} />
      </CardContent>
    </Card>
  );
}
