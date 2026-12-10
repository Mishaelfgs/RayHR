"use client";

import { useState } from "react";

import { EmployeePicker, type PickedEmployee } from "@/components/forms/employee-picker";
import { FormError, FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { useCycles, useSaveGoal } from "@/services/queries";
import type { Goal } from "@/types/api";

const NONE = "__none__";

/** Create a goal (for yourself, a direct report or, for HR, anyone) or edit one. */
export function GoalDialog({ open, goal, canChooseOwner, defaultCycleId, onClose }: {
  open: boolean; goal?: Goal | null; canChooseOwner: boolean; defaultCycleId?: string | null; onClose: () => void;
}) {
  return (
    <Dialog open={open} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="sm:max-w-lg">
        {open && <GoalForm goal={goal ?? null} canChooseOwner={canChooseOwner} defaultCycleId={defaultCycleId ?? null} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function GoalForm({ goal, canChooseOwner, defaultCycleId, onClose }: {
  goal: Goal | null; canChooseOwner: boolean; defaultCycleId: string | null; onClose: () => void;
}) {
  const save = useSaveGoal();
  const cycles = useCycles();
  const active = (cycles.data ?? []).filter((c) => c.status === "active" || c.id === goal?.cycle?.id);
  const [owner, setOwner] = useState<PickedEmployee | null>(null);
  const [v, setV] = useState({
    title: goal?.title ?? "", description: goal?.description ?? "", due_date: goal?.due_date ?? "",
    cycle_id: goal ? goal.cycle?.id ?? null : defaultCycleId,
  });

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const body = { title: v.title.trim(), description: v.description.trim() || null, due_date: v.due_date || null, cycle_id: v.cycle_id };
    save.mutate(goal ? { id: goal.id, ...body } : { ...body, employee_id: owner?.id ?? null }, { onSuccess: onClose });
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{goal ? "Edit goal" : "New goal"}</DialogTitle>
        <DialogDescription>
          {goal ? `For ${goal.employee.full_name}.` : "Goals are visible to the person, their line manager and HR."}
        </DialogDescription>
      </DialogHeader>
      {!goal && canChooseOwner && (
        <FormField label="For" htmlFor="gl-owner" hint="Leave empty to set a goal for yourself. You can set goals for your direct reports.">
          <EmployeePicker id="gl-owner" value={owner} onChange={setOwner} placeholder="Me" />
        </FormField>
      )}
      <FormField label="Goal" htmlFor="gl-title" required>
        <Input id="gl-title" required minLength={3} maxLength={200} value={v.title} onChange={(e) => setV({ ...v, title: e.target.value })}
               placeholder="e.g. Ship the self-service payslip download" />
      </FormField>
      <FormField label="Details" htmlFor="gl-desc" hint="What does done look like?">
        <Textarea id="gl-desc" rows={3} maxLength={4000} value={v.description} onChange={(e) => setV({ ...v, description: e.target.value })} />
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Due" htmlFor="gl-due">
          <Input id="gl-due" type="date" value={v.due_date} onChange={(e) => setV({ ...v, due_date: e.target.value })} />
        </FormField>
        <FormField label="Review cycle" htmlFor="gl-cycle">
          <Select value={v.cycle_id ?? NONE} onValueChange={(x) => setV({ ...v, cycle_id: x === NONE ? null : x })}>
            <SelectTrigger id="gl-cycle"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value={NONE}>Not linked</SelectItem>
              {active.map((c) => <SelectItem key={c.id} value={c.id}>{c.name}</SelectItem>)}
            </SelectContent>
          </Select>
        </FormField>
      </div>
      <FormError message={save.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={save.isPending}>{save.isPending ? "Saving…" : goal ? "Save changes" : "Add goal"}</Button>
      </DialogFooter>
    </form>
  );
}
