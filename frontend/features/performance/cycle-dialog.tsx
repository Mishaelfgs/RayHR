"use client";

import { useState } from "react";

import { FormError, FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { useSaveCycle } from "@/services/queries";
import type { PerformanceCycle } from "@/types/api";

/** Create a review cycle, or edit one (the period is fixed once it is active). */
export function CycleDialog({ open, cycle, onClose }: { open: boolean; cycle?: PerformanceCycle | null; onClose: () => void }) {
  return (
    <Dialog open={open} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="sm:max-w-lg">{open && <CycleForm cycle={cycle ?? null} onClose={onClose} />}</DialogContent>
    </Dialog>
  );
}

function CycleForm({ cycle, onClose }: { cycle: PerformanceCycle | null; onClose: () => void }) {
  const save = useSaveCycle();
  const periodLocked = cycle?.status === "active";
  const [v, setV] = useState({
    name: cycle?.name ?? "", starts_on: cycle?.starts_on ?? "", ends_on: cycle?.ends_on ?? "",
    self_review_due: cycle?.self_review_due ?? "", manager_review_due: cycle?.manager_review_due ?? "",
  });
  const set = (k: keyof typeof v) => (e: React.ChangeEvent<HTMLInputElement>) => setV({ ...v, [k]: e.target.value });

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const body = {
      name: v.name.trim(), self_review_due: v.self_review_due || null, manager_review_due: v.manager_review_due || null,
      ...(periodLocked ? {} : { starts_on: v.starts_on, ends_on: v.ends_on }),
    };
    save.mutate(cycle ? { id: cycle.id, ...body } : body, { onSuccess: onClose });
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{cycle ? "Edit review cycle" : "New review cycle"}</DialogTitle>
        <DialogDescription>
          {cycle ? "Changes are recorded in the audit trail." : "Cycles start as drafts. Starting one creates a review for each eligible employee."}
        </DialogDescription>
      </DialogHeader>
      <FormField label="Name" htmlFor="cy-name" required>
        <Input id="cy-name" required minLength={2} maxLength={120} value={v.name} onChange={set("name")} placeholder="e.g. 2027 mid-year review" />
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Period starts" htmlFor="cy-start" required>
          <Input id="cy-start" type="date" required disabled={periodLocked} value={v.starts_on} onChange={set("starts_on")} />
        </FormField>
        <FormField label="Period ends" htmlFor="cy-end" required>
          <Input id="cy-end" type="date" required disabled={periodLocked} min={v.starts_on || undefined} value={v.ends_on} onChange={set("ends_on")} />
        </FormField>
        <FormField label="Self-assessments due" htmlFor="cy-self">
          <Input id="cy-self" type="date" value={v.self_review_due} onChange={set("self_review_due")} />
        </FormField>
        <FormField label="Manager reviews due" htmlFor="cy-mgr">
          <Input id="cy-mgr" type="date" min={v.self_review_due || undefined} value={v.manager_review_due} onChange={set("manager_review_due")} />
        </FormField>
      </div>
      {periodLocked && <p className="text-muted-foreground text-xs">The review period can&apos;t change once a cycle is active.</p>}
      <FormError message={save.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={save.isPending}>{save.isPending ? "Saving…" : cycle ? "Save changes" : "Create draft"}</Button>
      </DialogFooter>
    </form>
  );
}
