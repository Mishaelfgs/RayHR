"use client";

import { useState } from "react";
import { ShieldAlert } from "lucide-react";

import { FormError, FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { formatDate, isoDate } from "@/lib/utils";
import { useCancelTermination, useRequestTermination } from "@/services/queries";
import type { EmployeeDetail } from "@/types/api";

/**
 * Submits a termination *request*. Nothing changes on the record until a person with
 * the high-risk approval permission approves it in the Approval Centre.
 */
export function TerminationDialog({ employee, open, onOpenChange }: {
  employee: EmployeeDetail; open: boolean; onOpenChange: (v: boolean) => void;
}) {
  const now = new Date();
  const today = isoDate(now);
  const latest = isoDate(new Date(now.getFullYear() + 1, now.getMonth(), now.getDate()));
  const [date, setDate] = useState(today);
  const [reason, setReason] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const m = useRequestTermination(employee.id);

  function close(v: boolean) {
    onOpenChange(v);
    if (!v) { setDate(today); setReason(""); setConfirm(""); setError(null); setDone(false); }
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await m.mutateAsync({ termination_date: date, reason: reason.trim() });
      setDone(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Request failed");
    }
  }

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent>
        {done ? (
          <>
            <DialogHeader>
              <DialogTitle>Termination request submitted</DialogTitle>
              <DialogDescription>
                {employee.full_name}&apos;s employment is unchanged until an HR manager approves the request in the
                Approval Centre. On approval, leave after the last day is cancelled.{" "}
                {date > today
                  ? <>Employment then ends automatically the night after {formatDate(date)}: the record is closed and their sign-in is revoked. Until then, HR can withdraw the leaving date.</>
                  : <>The record is closed and their sign-in is revoked at once.</>}
              </DialogDescription>
            </DialogHeader>
            <DialogFooter><Button onClick={() => close(false)}>Done</Button></DialogFooter>
          </>
        ) : (
          <form onSubmit={submit} className="grid gap-4">
            <DialogHeader>
              <DialogTitle className="flex items-center gap-2"><ShieldAlert className="text-destructive size-5" /> Request termination</DialogTitle>
              <DialogDescription>
                This creates a high-risk approval request. It does not end employment by itself, and the
                person who requests it cannot approve it.
              </DialogDescription>
            </DialogHeader>
            <FormField label="Last day of employment" htmlFor="term-date" required
                       hint="Up to a year ahead. A future last day is scheduled: employment ends automatically the night after it.">
              <Input id="term-date" type="date" required value={date} max={latest} min={employee.hire_date}
                     onChange={(e) => setDate(e.target.value)} className="sm:w-48" />
            </FormField>
            <FormField label="Reason" htmlFor="term-reason" required hint="Shown to the approver and kept in the audit trail.">
              <Textarea id="term-reason" required minLength={3} maxLength={2000} rows={3} value={reason}
                        onChange={(e) => setReason(e.target.value)} />
            </FormField>
            <FormField label={`Type "${employee.employee_number}" to confirm`} htmlFor="term-confirm" required>
              <Input id="term-confirm" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" />
            </FormField>
            <FormError message={error} />
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => close(false)}>Cancel</Button>
              <Button type="submit" variant="destructive"
                      disabled={m.isPending || confirm.trim() !== employee.employee_number || reason.trim().length < 3}>
                {m.isPending ? "Submitting…" : "Submit for approval"}
              </Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** Withdraws a scheduled last day before employment has ended. */
export function CancelTerminationDialog({ employee, open, onOpenChange }: {
  employee: EmployeeDetail; open: boolean; onOpenChange: (v: boolean) => void;
}) {
  const [reason, setReason] = useState("");
  const m = useCancelTermination(employee.id);
  function close(v: boolean) {
    onOpenChange(v);
    if (!v) { setReason(""); m.reset(); }
  }
  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent>
        <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); m.mutate({ reason: reason.trim() }, { onSuccess: () => close(false) }); }}>
          <DialogHeader>
            <DialogTitle>Withdraw leaving date</DialogTitle>
            <DialogDescription>
              {employee.full_name} stays employed and keeps their sign-in. Leave that was cancelled when the
              leaving date was approved isn&apos;t restored.
            </DialogDescription>
          </DialogHeader>
          <FormField label="Reason" htmlFor="cancel-term-reason" required hint="Kept in the history and the audit trail.">
            <Textarea id="cancel-term-reason" required minLength={3} maxLength={1000} rows={3} value={reason}
                      onChange={(e) => setReason(e.target.value)} />
          </FormField>
          <FormError message={m.error?.message} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => close(false)}>Keep leaving date</Button>
            <Button type="submit" disabled={m.isPending || reason.trim().length < 3}>{m.isPending ? "Withdrawing…" : "Withdraw"}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
