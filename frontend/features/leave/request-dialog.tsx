"use client";

import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, Loader2 } from "lucide-react";

import { Checkbox, FormError, FormField } from "@/components/forms/form-field";
import { EmployeePicker, type PickedEmployee } from "@/components/forms/employee-picker";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { formatDate, formatDays, isoDate } from "@/lib/utils";
import { useLeavePreview, useLeaveTypes, useSubmitLeave } from "@/services/queries";
import type { LeaveRequestInput } from "@/types/api";

export function LeaveRequestDialog({ open, onOpenChange, onBehalf }: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  /** HR (leave.manage) may book on behalf of another employee. */
  onBehalf: boolean;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-xl">
        {open && <RequestForm onBehalf={onBehalf} onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  );
}

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

function RequestForm({ onBehalf, onDone }: { onBehalf: boolean; onDone: () => void }) {
  const types = useLeaveTypes();
  const submit = useSubmitLeave();
  const [today] = useState(() => isoDate(new Date()));
  const [forOther, setForOther] = useState(false);
  const [employee, setEmployee] = useState<PickedEmployee | null>(null);
  const [typeId, setTypeId] = useState<string>("");
  const [start, setStart] = useState(today);
  const [end, setEnd] = useState(today);
  const [halfDay, setHalfDay] = useState(false);
  const [reason, setReason] = useState("");
  const [done, setDone] = useState<string | null>(null);

  const leaveType = types.data?.find((t) => t.id === typeId);
  const effectiveEnd = halfDay ? start : end;
  const datesValid = !!start && !!effectiveEnd && effectiveEnd >= start && start.slice(0, 4) === effectiveEnd.slice(0, 4);
  const input: LeaveRequestInput | null = useMemo(() => {
    if (!typeId || !datesValid || (forOther && !employee)) return null;
    return { leave_type_id: typeId, start_date: start, end_date: effectiveEnd, half_day: halfDay,
             employee_id: forOther ? employee!.id : null, reason: reason.trim() || null };
  }, [typeId, datesValid, forOther, employee, start, effectiveEnd, halfDay, reason]);
  // Reason does not affect the calculation; leave it out of the preview key.
  const previewInput = useDebounced(input ? { ...input, reason: null } : null, 250);
  const preview = useLeavePreview(previewInput);
  const p = preview.data;
  const stale = preview.isFetching || JSON.stringify(previewInput) !== JSON.stringify(input ? { ...input, reason: null } : null);
  const blocked = !input || !p || stale || p.problems.length > 0;

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!input) return;
    try {
      const r = await submit.mutateAsync(input);
      setDone(r.status === "approved"
        ? `${r.leave_type.name} recorded. This type does not need approval.`
        : `Request sent to ${p?.approver?.full_name ?? "HR"} for approval.`);
    } catch { /* error shown below */ }
  }

  if (done) {
    return (
      <div className="grid gap-4">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><CheckCircle2 className="text-success size-5" /> Leave request submitted</DialogTitle>
          <DialogDescription>{done}</DialogDescription>
        </DialogHeader>
        <DialogFooter><Button onClick={onDone}>Done</Button></DialogFooter>
      </div>
    );
  }

  return (
    <form onSubmit={onSubmit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>Request leave</DialogTitle>
        <DialogDescription>Working days and balances are calculated by RayHR&apos;s leave rules before you submit.</DialogDescription>
      </DialogHeader>

      {onBehalf && (
        <div className="grid gap-2">
          <Checkbox id="lr-other" checked={forOther} onChange={setForOther} label="Book for another employee"
                    description="As HR. The request still goes to their line manager." />
          {forOther && <EmployeePicker id="lr-emp" value={employee} onChange={setEmployee} />}
        </div>
      )}

      <FormField label="Leave type" htmlFor="lr-type" required>
        <Select value={typeId} onValueChange={setTypeId}>
          <SelectTrigger id="lr-type"><SelectValue placeholder={types.isLoading ? "Loading…" : "Choose a leave type"} /></SelectTrigger>
          <SelectContent>
            {types.data?.map((t) => <SelectItem key={t.id} value={t.id}>{t.name}{!t.is_paid ? " (unpaid)" : ""}</SelectItem>)}
          </SelectContent>
        </Select>
      </FormField>
      {leaveType?.description && <p className="text-muted-foreground -mt-2 text-xs">{leaveType.description}</p>}

      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="From" htmlFor="lr-start" required>
          <Input id="lr-start" type="date" required value={start}
                 onChange={(e) => { setStart(e.target.value); if (e.target.value > end) setEnd(e.target.value); }} />
        </FormField>
        <FormField label="To" htmlFor="lr-end" required>
          <Input id="lr-end" type="date" required value={effectiveEnd} min={start} disabled={halfDay}
                 onChange={(e) => setEnd(e.target.value)} />
        </FormField>
      </div>
      <Checkbox id="lr-half" checked={halfDay} onChange={setHalfDay} label="Half day" description="Single date only." />
      {!datesValid && start && end && (
        <p className="text-destructive text-xs">
          {end < start ? "The end date is before the start date." : "A request cannot span two calendar years; submit one per year."}
        </p>
      )}

      <FormField label="Reason" htmlFor="lr-reason" hint="Optional. Visible to your approver and HR.">
        <Textarea id="lr-reason" rows={2} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} />
      </FormField>

      <PreviewPanel loading={!!input && (!p || stale)} error={preview.error?.message} p={input ? p : undefined} trackBalance={leaveType?.tracks_balance} />

      <FormError message={submit.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>Cancel</Button>
        <Button type="submit" disabled={blocked || submit.isPending}>{submit.isPending ? "Submitting…" : "Submit request"}</Button>
      </DialogFooter>
    </form>
  );
}

function PreviewPanel({ p, loading, error, trackBalance }: {
  p?: { days: number; balance_before: number | null; balance_after: number | null; approver: { full_name: string } | null;
        requires_approval: boolean; problems: string[]; excluded_holidays: { holiday_date: string; name: string }[] };
  loading: boolean; error?: string; trackBalance?: boolean;
}) {
  if (error) return <FormError message={error} />;
  if (!p) {
    return <div className="bg-muted/50 text-muted-foreground rounded-lg border border-dashed px-3 py-4 text-center text-sm">
      {loading ? <span className="inline-flex items-center gap-2"><Loader2 className="size-4 animate-spin" /> Calculating…</span>
        : "Choose a leave type and dates to see the working days and balance impact."}
    </div>;
  }
  return (
    <div className={`rounded-lg border p-3 text-sm ${loading ? "opacity-60" : ""}`} aria-live="polite">
      <dl className="grid grid-cols-3 gap-3">
        <div><dt className="text-muted-foreground text-xs">Working days</dt><dd className="text-lg font-semibold tabular-nums">{p.days}</dd></div>
        {trackBalance !== false && p.balance_before !== null ? (
          <>
            <div><dt className="text-muted-foreground text-xs">Available now</dt><dd className="text-lg font-semibold tabular-nums">{p.balance_before}</dd></div>
            <div><dt className="text-muted-foreground text-xs">After request</dt>
              <dd className={`text-lg font-semibold tabular-nums ${(p.balance_after ?? 0) < 0 ? "text-destructive" : ""}`}>{p.balance_after}</dd></div>
          </>
        ) : <div className="text-muted-foreground col-span-2 self-center text-xs">This leave type has no fixed allowance.</div>}
      </dl>
      {p.excluded_holidays.length > 0 && (
        <p className="text-muted-foreground mt-2 text-xs">
          Excludes public holiday{p.excluded_holidays.length > 1 ? "s" : ""}:{" "}
          {p.excluded_holidays.map((h) => `${h.name} (${formatDate(h.holiday_date, true)})`).join(", ")}
        </p>
      )}
      <p className="text-muted-foreground mt-2 text-xs">
        {p.requires_approval ? <>Approver: <span className="text-foreground">{p.approver?.full_name ?? "HR team (no line manager account)"}</span></>
          : "No approval needed for this leave type."}
      </p>
      {p.problems.length > 0 && (
        <ul className="text-destructive mt-2 space-y-1 text-xs">
          {p.problems.map((x) => <li key={x} className="flex gap-1.5"><AlertTriangle className="mt-px size-3.5 shrink-0" />{x}</li>)}
        </ul>
      )}
      {p.problems.length === 0 && p.days > 0 && <p className="sr-only">{formatDays(p.days)} will be requested.</p>}
    </div>
  );
}
