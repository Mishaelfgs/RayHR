"use client";

import { useMemo, useState } from "react";
import { AlertTriangle, Loader2 } from "lucide-react";

import { Checkbox, FormError, FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useDeleteSchedule, useReportRecipients, useSaveSchedule } from "@/services/queries";
import type { CurrentUser, CustomReport, ReportDefinition, ReportFrequency, ReportParams, ReportSchedule, ScheduleInput } from "@/types/api";
import { WEEKDAYS, describeWhen, hourLabel, ordinal, toInput } from "./labels";
import { FormatPicker, ReportOptions, cleanParams } from "./options";

/** Either an existing schedule to edit or the starting point for a new one. */
export type ScheduleTarget = { schedule: ReportSchedule } | { seed: Partial<ScheduleInput> };

export function ScheduleDialog({ target, catalogue, customs, me, onClose }: {
  target: ScheduleTarget | null; catalogue: ReportDefinition[]; customs: CustomReport[]; me: CurrentUser; onClose: () => void;
}) {
  return (
    <Dialog open={!!target} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-2xl">
        {target && <ScheduleForm target={target} catalogue={catalogue} customs={customs} me={me} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

const CUSTOM = "custom:";

/** A schedule moves with the calendar: fixed dates fall back to the report's usual period. */
function movable(report: ReportDefinition | undefined, params: ReportParams): ReportParams {
  const out = { ...params };
  if (out.period === "custom") { out.period = report?.default_period ?? null; out.start = null; out.end = null; }
  return out;
}

function initial(target: ScheduleTarget, catalogue: ReportDefinition[], customs: CustomReport[], me: CurrentUser): ScheduleInput {
  if ("schedule" in target) {
    const s = target.schedule;
    // Paused by RayHR (not by a person): whoever opens it is usually fixing it, so saving resumes it.
    return { ...toInput(s), is_active: s.is_active || !!s.paused_reason };
  }
  const custom = customs.find((c) => c.id === target.seed.custom_report_id);
  const key = custom?.report_key ?? target.seed.report_key ?? catalogue[0]?.key ?? "";
  const report = catalogue.find((r) => r.key === key);
  return {
    name: target.seed.name ?? custom?.name ?? report?.name ?? "", report_key: key, format: target.seed.format ?? "xlsx",
    params: movable(report, target.seed.params ?? custom?.params ?? {}), frequency: "monthly", weekday: 0, day_of_month: 1,
    hour: 7, recipient_user_ids: [me.id], is_active: true, custom_report_id: custom?.id ?? null,
  };
}

function ScheduleForm({ target, catalogue, customs, me, onClose }: {
  target: ScheduleTarget; catalogue: ReportDefinition[]; customs: CustomReport[]; me: CurrentUser; onClose: () => void;
}) {
  const editing = "schedule" in target ? target.schedule : null;
  const [v, setV] = useState<ScheduleInput>(() => initial(target, catalogue, customs, me));
  const [filter, setFilter] = useState("");
  const report = catalogue.find((r) => r.key === v.report_key);
  const custom = customs.find((c) => c.id === v.custom_report_id);
  // A schedule of a custom report someone else keeps private: it can't be re-pointed here, only kept.
  const hidden = !!v.custom_report_id && !custom ? editing?.custom_report : null;
  const recipients = useReportRecipients(v.report_key || null);
  const save = useSaveSchedule();
  const eligible = useMemo(() => new Set(recipients.data?.map((r) => r.id)), [recipients.data]);
  const chosen = v.recipient_user_ids.filter((id) => eligible.has(id));
  // Earlier recipients who can no longer receive this report are dropped on save; say who.
  const dropped = recipients.data ? (editing?.recipients ?? []).filter((r) => !eligible.has(r.id) && v.report_key === editing?.report_key) : [];
  const timezone = editing?.timezone ?? me.organisation.timezone;
  const shown = recipients.data?.filter((r) => !filter || `${r.name} ${r.email}`.toLowerCase().includes(filter.toLowerCase())) ?? [];

  const setReport = (value: string) => {
    const nextCustom = value.startsWith(CUSTOM) ? customs.find((c) => c.id === value.slice(CUSTOM.length)) : undefined;
    const key = nextCustom?.report_key ?? value;
    const next = catalogue.find((r) => r.key === key);
    const keepName = !v.name || v.name === (custom?.name ?? report?.name);
    setV({
      ...v, report_key: key, custom_report_id: nextCustom?.id ?? null,
      params: nextCustom ? movable(next, nextCustom.params) : { period: next?.default_period ?? null },
      name: keepName ? (nextCustom?.name ?? next?.name ?? v.name) : v.name,
    });
  };
  const toggle = (id: string, on: boolean) =>
    setV({ ...v, recipient_user_ids: on ? [...v.recipient_user_ids, id] : v.recipient_user_ids.filter((x) => x !== id) });

  return (
    <form className="grid gap-5" onSubmit={(e) => {
      e.preventDefault();
      if (!report) return;
      save.mutate({ ...v, id: editing?.id, params: cleanParams(report, v.params), recipient_user_ids: chosen,
                    custom_report_id: v.custom_report_id ?? null }, { onSuccess: onClose });
    }}>
      <DialogHeader>
        <DialogTitle>{editing ? `Edit ${editing.name}` : "Schedule a report"}</DialogTitle>
        <DialogDescription>
          RayHR runs the report at the time you choose and sends each recipient a notification and an email with a link to it.
          The file itself is never attached.
        </DialogDescription>
      </DialogHeader>
      {editing?.paused_reason && (
        <p className="border-warning/50 bg-warning/8 rounded-md border px-3 py-2 text-sm">
          Paused: {editing.paused_reason} Saving starts it again unless you untick &ldquo;Runs on schedule&rdquo;.
        </p>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Name" htmlFor="sc-name" required>
          <Input id="sc-name" required maxLength={120} value={v.name} onChange={(e) => setV({ ...v, name: e.target.value })} />
        </FormField>
        <FormField label="Report" htmlFor="sc-report" required>
          <Select value={v.custom_report_id ? `${CUSTOM}${v.custom_report_id}` : v.report_key} onValueChange={setReport}>
            <SelectTrigger id="sc-report" className="w-full"><SelectValue placeholder="Choose a report" /></SelectTrigger>
            <SelectContent>
              <SelectGroup>
                {(customs.length > 0 || hidden) && <SelectLabel>Standard reports</SelectLabel>}
                {catalogue.map((r) => <SelectItem key={r.key} value={r.key}>{r.name}</SelectItem>)}
              </SelectGroup>
              {(customs.length > 0 || hidden) && (
                <SelectGroup>
                  <SelectLabel>Custom reports</SelectLabel>
                  {customs.map((c) => <SelectItem key={c.id} value={`${CUSTOM}${c.id}`}>{c.name}</SelectItem>)}
                  {hidden && <SelectItem value={`${CUSTOM}${hidden.id}`}>{hidden.name}</SelectItem>}
                </SelectGroup>
              )}
            </SelectContent>
          </Select>
        </FormField>
      </div>
      {hidden && (
        <p className="border-warning/50 bg-warning/8 rounded-md border px-3 py-2 text-sm">
          {hidden.name} isn&apos;t shared with you, so saving this schedule won&apos;t work. Choose another report to keep it running.
        </p>
      )}
      {custom && (
        <p className="text-muted-foreground -mt-2 text-xs">
          A custom report built on {custom.report_name.toLowerCase()}. Each run uses the report as it is at the time.
        </p>
      )}
      {report && <ReportOptions report={report} params={v.params} onChange={(params) => setV({ ...v, params })} idPrefix="sc" scheduled />}
      <FormatPicker value={v.format} onChange={(format) => setV({ ...v, format })} idPrefix="sc" />
      <div className="grid gap-4 sm:grid-cols-3">
        <FormField className="content-start" label="How often" htmlFor="sc-freq">
          <Select value={v.frequency} onValueChange={(f) => setV({ ...v, frequency: f as ReportFrequency, weekday: v.weekday ?? 0, day_of_month: v.day_of_month ?? 1 })}>
            <SelectTrigger id="sc-freq" className="w-full"><SelectValue /></SelectTrigger>
            <SelectContent><SelectItem value="weekly">Every week</SelectItem><SelectItem value="monthly">Every month</SelectItem></SelectContent>
          </Select>
        </FormField>
        {v.frequency === "weekly" ? (
          <FormField className="content-start" label="On" htmlFor="sc-day">
            <Select value={String(v.weekday ?? 0)} onValueChange={(d) => setV({ ...v, weekday: Number(d) })}>
              <SelectTrigger id="sc-day" className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>{WEEKDAYS.map((d, i) => <SelectItem key={d} value={String(i)}>{d}</SelectItem>)}</SelectContent>
            </Select>
          </FormField>
        ) : (
          <FormField className="content-start" label="On the" htmlFor="sc-day" hint="Up to the 28th, so it runs every month.">
            <Select value={String(v.day_of_month ?? 1)} onValueChange={(d) => setV({ ...v, day_of_month: Number(d) })}>
              <SelectTrigger id="sc-day" className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>{Array.from({ length: 28 }, (_, i) => i + 1).map((d) => <SelectItem key={d} value={String(d)}>{ordinal(d)}</SelectItem>)}</SelectContent>
            </Select>
          </FormField>
        )}
        <FormField className="content-start" label="At" htmlFor="sc-hour" hint={`${timezone} time`}>
          <Select value={String(v.hour)} onValueChange={(h) => setV({ ...v, hour: Number(h) })}>
            <SelectTrigger id="sc-hour" className="w-full"><SelectValue /></SelectTrigger>
            <SelectContent>{Array.from({ length: 24 }, (_, h) => <SelectItem key={h} value={String(h)}>{hourLabel(h)}</SelectItem>)}</SelectContent>
          </Select>
        </FormField>
      </div>
      <fieldset className="grid gap-2">
        <legend className="mb-1 text-sm font-medium">Send to <span className="text-destructive" aria-hidden>*</span></legend>
        <p className="text-muted-foreground -mt-1 text-xs">
          Only people who could run this report themselves are listed, so nobody receives data their role doesn&apos;t already show them.
          {chosen.length > 0 ? ` ${chosen.length} chosen.` : " Choose at least one person."}
        </p>
        {dropped.length > 0 && (
          <p className="flex gap-1.5 text-xs">
            <AlertTriangle className="text-warning mt-px size-3.5 shrink-0" />
            {dropped.map((r) => r.name).join(", ")} can no longer receive this report and {dropped.length === 1 ? "is" : "are"} removed when you save.
          </p>
        )}
        {(recipients.data?.length ?? 0) > 8 && (
          <Input aria-label="Find a recipient" placeholder="Find a person" value={filter} onChange={(e) => setFilter(e.target.value)} className="h-8" />
        )}
        {recipients.isLoading ? <Skeleton className="h-20" /> : recipients.isError ? <FormError message={recipients.error.message} /> : (
          <div className="grid max-h-52 gap-2 overflow-y-auto rounded-md border p-3 sm:grid-cols-2">
            {shown.map((r) => (
              <Checkbox key={r.id} id={`sc-r-${r.id}`} checked={v.recipient_user_ids.includes(r.id)} onChange={(on) => toggle(r.id, on)}
                        label={r.id === me.id ? `${r.name} (you)` : r.name} description={r.email} />
            ))}
            {!shown.length && <p className="text-muted-foreground text-sm">Nobody matches.</p>}
          </div>
        )}
      </fieldset>
      {editing && (
        <Checkbox id="sc-active" checked={v.is_active} onChange={(is_active) => setV({ ...v, is_active })}
                  label="Runs on schedule" description="Untick to pause it without deleting it." />
      )}
      <p className="text-muted-foreground text-xs">
        {describeWhen(v)} ({timezone}). It runs with the permissions of whoever last saved it{editing?.owner && editing.owner.id !== me.id ? `, which will be you rather than ${editing.owner.name}` : ", which will be you"}.
        If they lose access to this report, it pauses and tells them.
      </p>
      <FormError message={save.error?.message} />
      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={save.isPending || !report || !chosen.length || !v.name.trim()}>
          {save.isPending && <Loader2 className="animate-spin" />} {editing ? "Save changes" : "Create schedule"}
        </Button>
      </DialogFooter>
    </form>
  );
}

export function DeleteScheduleDialog({ schedule, onClose }: { schedule: ReportSchedule | null; onClose: () => void }) {
  const del = useDeleteSchedule();
  return (
    <Dialog open={!!schedule} onOpenChange={(v) => { if (!v) { del.reset(); onClose(); } }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete {schedule?.name}?</DialogTitle>
          <DialogDescription>
            It stops running. Reports it already produced stay in the history until they expire. The deletion is recorded in the audit trail.
          </DialogDescription>
        </DialogHeader>
        <FormError message={del.error?.message} />
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="destructive" disabled={del.isPending} onClick={() => schedule && del.mutate(schedule.id, { onSuccess: onClose })}>
            {del.isPending && <Loader2 className="animate-spin" />} Delete schedule
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
