"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { FormError, FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useSaveVacancy } from "@/services/queries";
import type { Requisition, Vacancy } from "@/types/api";

/** Create a vacancy for an approved requisition, or edit an existing one. */
export function VacancyDialog({ requisition, vacancy, onClose }: {
  requisition?: Requisition | null; vacancy?: Vacancy | null; onClose: () => void;
}) {
  const open = !!requisition || !!vacancy;
  return (
    <Dialog open={open} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-2xl">
        {open && <VacancyForm requisition={requisition ?? null} vacancy={vacancy ?? null} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function VacancyForm({ requisition, vacancy, onClose }: { requisition: Requisition | null; vacancy: Vacancy | null; onClose: () => void }) {
  const router = useRouter();
  const save = useSaveVacancy();
  const [v, setV] = useState({
    title: vacancy?.title ?? requisition?.title ?? "",
    description: vacancy?.description ?? "",
    requirements: vacancy?.requirements ?? "",
    location: vacancy?.location ?? requisition?.location ?? "",
    closes_on: vacancy?.closes_on ?? "",
  });

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const body = { title: v.title.trim(), description: v.description.trim(), requirements: v.requirements.trim() || null,
                   location: v.location.trim() || null, closes_on: v.closes_on || null };
    if (vacancy) save.mutate({ id: vacancy.id, ...body }, { onSuccess: onClose });
    else save.mutate({ requisition_id: requisition!.id, ...body }, {
      onSuccess: (created) => { onClose(); router.push(`/recruitment/vacancies/${created.id}`); },
    });
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{vacancy ? `Edit vacancy: ${vacancy.title}` : `Create vacancy for ${requisition?.reference}`}</DialogTitle>
        <DialogDescription>
          {vacancy ? "Changes are recorded in the audit trail."
            : "The vacancy starts as a draft. Open it when you're ready to add candidates."}
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Title" htmlFor="vc-title" required>
          <Input id="vc-title" required minLength={2} maxLength={160} value={v.title} onChange={(e) => setV({ ...v, title: e.target.value })} />
        </FormField>
        <FormField label="Location" htmlFor="vc-loc">
          <Input id="vc-loc" maxLength={120} value={v.location} onChange={(e) => setV({ ...v, location: e.target.value })} />
        </FormField>
      </div>
      <FormField label="Description" htmlFor="vc-desc" required hint="At least 20 characters. What the role is and why it matters.">
        <Textarea id="vc-desc" required minLength={20} maxLength={20000} rows={5} value={v.description}
                  onChange={(e) => setV({ ...v, description: e.target.value })} />
      </FormField>
      <FormField label="Requirements" htmlFor="vc-req" hint="Job-related skills and experience only.">
        <Textarea id="vc-req" maxLength={20000} rows={3} value={v.requirements} onChange={(e) => setV({ ...v, requirements: e.target.value })} />
      </FormField>
      <FormField label="Closing date" htmlFor="vc-close" hint="For reference; vacancies are closed by a person, not automatically.">
        <Input id="vc-close" type="date" value={v.closes_on} onChange={(e) => setV({ ...v, closes_on: e.target.value })} className="sm:w-48" />
      </FormField>
      <FormError message={save.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={save.isPending}>{save.isPending ? "Saving…" : vacancy ? "Save" : "Create draft"}</Button>
      </DialogFooter>
    </form>
  );
}
