"use client";

import { useState } from "react";
import { ShieldAlert } from "lucide-react";

import { FormError, FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { isoDate } from "@/lib/utils";
import { useRequestTermination } from "@/services/queries";
import type { EmployeeDetail } from "@/types/api";

/**
 * Submits a termination *request*. Nothing changes on the record until a person with
 * the high-risk approval permission approves it in the Approval Centre.
 */
export function TerminationDialog({ employee, open, onOpenChange }: {
  employee: EmployeeDetail; open: boolean; onOpenChange: (v: boolean) => void;
}) {
  const today = isoDate(new Date());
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
                Approval Centre. On approval, the record is closed, their sign-in is revoked and leave after
                the last day is cancelled.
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
                       hint="Today or earlier. Future-dated terminations need the scheduler, which arrives in Phase 4.">
              <Input id="term-date" type="date" required value={date} max={today} min={employee.hire_date}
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
