"use client";

import { useState } from "react";

import { FormError, FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { formatDate } from "@/lib/utils";
import { useDeleteRecord, useRequestCorrection, useSaveRecord } from "@/services/queries";
import type { PersonRef, TimeRecord } from "@/types/api";
import { clockTime, formatMinutes, nextDay, zonedIso, zonedParts } from "./time";

export type TimeDialogState =
  | { mode: "correction"; record: TimeRecord | null; date?: string }
  | { mode: "manual"; employee: PersonRef; date?: string }
  | { mode: "edit"; record: TimeRecord }
  | { mode: "delete"; record: TimeRecord };

/** One dialog for the three ways time records change: an employee's correction request
 *  (decided by their manager), and HR adding or editing a record directly with a reason. */
export function TimeDialog({ state, tz, today, onClose }: { state: TimeDialogState | null; tz: string; today: string; onClose: () => void }) {
  return (
    <Dialog open={!!state} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="sm:max-w-md">
        {state && (state.mode === "delete"
          ? <DeleteForm record={state.record} tz={tz} onClose={onClose} />
          : <TimesForm state={state} tz={tz} today={today} onClose={onClose} />)}
      </DialogContent>
    </Dialog>
  );
}

function TimesForm({ state, tz, today, onClose }: { state: Exclude<TimeDialogState, { mode: "delete" }>; tz: string; today: string; onClose: () => void }) {
  const correction = useRequestCorrection();
  const save = useSaveRecord();
  const m = state.mode === "correction" ? correction : save;
  const record = state.mode === "manual" ? null : state.record;
  const start = record ? zonedParts(record.clock_in, tz) : null;
  const end = record?.clock_out ? zonedParts(record.clock_out, tz) : null;
  const [v, setV] = useState({
    date: start?.date ?? (state.mode !== "edit" ? state.date : undefined) ?? today,
    in: start?.time ?? "09:00", out: end?.time ?? "17:00",
    break: String(record?.break_minutes ?? 30), reason: "",
  });
  const overnight = v.out <= v.in;
  const clockIn = zonedIso(v.date, v.in, tz);
  const clockOut = zonedIso(overnight ? nextDay(v.date) : v.date, v.out, tz);
  const worked = Math.round((new Date(clockOut).getTime() - new Date(clockIn).getTime()) / 60000) - (Number(v.break) || 0);
  const who = state.mode === "manual" ? state.employee.full_name : record?.employee.full_name;

  const copy = {
    correction: { title: record ? "Request a correction" : "Add missing time",
      desc: "Your line manager (or HR, if you don't have one) decides this in the Approval Centre. Nothing changes until it's approved.",
      button: "Send for approval", reason: "Why does this need changing?" },
    manual: { title: `Add a time record for ${who}`, desc: "Recorded as an HR entry. The reason is kept in the audit trail.",
      button: "Add record", reason: "Reason" },
    edit: { title: `Edit ${who}'s record`, desc: "The previous times and your reason are kept in the audit trail.", button: "Save changes", reason: "Reason" },
  }[state.mode];

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const times = { clock_in: clockIn, clock_out: clockOut, break_minutes: Number(v.break) || 0, reason: v.reason.trim() };
    if (state.mode === "correction") correction.mutate({ ...times, record_id: record?.id ?? null }, { onSuccess: onClose });
    else if (state.mode === "manual") save.mutate({ ...times, employee_id: state.employee.id }, { onSuccess: onClose });
    else save.mutate({ ...times, id: state.record.id }, { onSuccess: onClose });
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{copy.title}</DialogTitle>
        <DialogDescription>{copy.desc}</DialogDescription>
      </DialogHeader>
      {record && (
        <p className="bg-muted/60 rounded-md px-3 py-2 text-xs">
          Currently {formatDate(record.work_date)}, {clockTime(record.clock_in, tz)} – {record.clock_out ? clockTime(record.clock_out, tz) : "still open"}
          {record.clock_out && <>, {record.break_minutes} min break</>}
        </p>
      )}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <FormField label="Date" htmlFor="td-date" required className="col-span-2">
          <Input id="td-date" type="date" required max={today} value={v.date} onChange={(e) => setV({ ...v, date: e.target.value })} />
        </FormField>
        <FormField label="In" htmlFor="td-in" required>
          <Input id="td-in" type="time" required value={v.in} onChange={(e) => setV({ ...v, in: e.target.value })} />
        </FormField>
        <FormField label="Out" htmlFor="td-out" required>
          <Input id="td-out" type="time" required value={v.out} onChange={(e) => setV({ ...v, out: e.target.value })} />
        </FormField>
      </div>
      <FormField label="Break (minutes)" htmlFor="td-break">
        <Input id="td-break" type="number" min={0} max={720} className="w-28" value={v.break} onChange={(e) => setV({ ...v, break: e.target.value })} />
      </FormField>
      <p className="text-muted-foreground text-xs">
        {overnight && "Finishes the next day. "}
        {worked > 0 ? `${formatMinutes(worked)} worked` : "The break is longer than the time worked"} · times in {tz}
      </p>
      <FormField label={copy.reason} htmlFor="td-reason" required>
        <Textarea id="td-reason" rows={2} required minLength={3} maxLength={1000} value={v.reason} onChange={(e) => setV({ ...v, reason: e.target.value })} />
      </FormField>
      <FormError message={m.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={m.isPending || worked <= 0 || v.reason.trim().length < 3}>{m.isPending ? "Saving…" : copy.button}</Button>
      </DialogFooter>
    </form>
  );
}

function DeleteForm({ record, tz, onClose }: { record: TimeRecord; tz: string; onClose: () => void }) {
  const del = useDeleteRecord();
  const [reason, setReason] = useState("");
  return (
    <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); del.mutate({ id: record.id, reason: reason.trim() }, { onSuccess: onClose }); }}>
      <DialogHeader>
        <DialogTitle>Delete this record?</DialogTitle>
        <DialogDescription>
          {record.employee.full_name}, {formatDate(record.work_date)}, {clockTime(record.clock_in, tz)} – {record.clock_out ? clockTime(record.clock_out, tz) : "open"}.
          The times and your reason are kept in the audit trail.
        </DialogDescription>
      </DialogHeader>
      <FormField label="Reason" htmlFor="td-del" required>
        <Textarea id="td-del" rows={2} required minLength={3} maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} />
      </FormField>
      <FormError message={del.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" variant="destructive" disabled={del.isPending || reason.trim().length < 3}>{del.isPending ? "Deleting…" : "Delete record"}</Button>
      </DialogFooter>
    </form>
  );
}
