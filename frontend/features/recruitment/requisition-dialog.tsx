"use client";

import { useState } from "react";
import { CheckCircle2 } from "lucide-react";

import { FormError, FormField, NONE, fromSelect, toSelect } from "@/components/forms/form-field";
import { EmployeePicker, type PickedEmployee } from "@/components/forms/employee-picker";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { humanize } from "@/lib/utils";
import { useCreateRequisition, useDepartments, usePositions } from "@/services/queries";
import type { EmploymentType, Requisition } from "@/types/api";

const TYPES: EmploymentType[] = ["full_time", "part_time", "contract", "temporary", "intern"];

export function RequisitionDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-2xl">
        {open && <RequisitionForm onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  );
}

function RequisitionForm({ onDone }: { onDone: () => void }) {
  const departments = useDepartments();
  const positions = usePositions();
  const create = useCreateRequisition();
  const [created, setCreated] = useState<Requisition | null>(null);
  const [manager, setManager] = useState<PickedEmployee | null>(null);
  const [v, setV] = useState({
    title: "", department_id: null as string | null, position_id: null as string | null, headcount: "1",
    employment_type: "full_time" as EmploymentType, location: "", justification: "", salary_min: "", salary_max: "",
    salary_currency: "GBP", target_start_date: "",
  });
  const num = (x: string) => (x.trim() === "" ? null : Number(x));
  const deptPositions = (positions.data ?? []).filter((p) => p.is_active && (!v.department_id || p.department?.id === v.department_id));

  function submit(e: React.FormEvent) {
    e.preventDefault();
    create.mutate({
      title: v.title.trim(), department_id: v.department_id, position_id: v.position_id,
      hiring_manager_id: manager?.id ?? null, headcount: Number(v.headcount), employment_type: v.employment_type,
      location: v.location.trim() || null, justification: v.justification.trim(), salary_min: num(v.salary_min),
      salary_max: num(v.salary_max), salary_currency: v.salary_currency, target_start_date: v.target_start_date || null,
    }, { onSuccess: setCreated });
  }

  if (created) {
    return (
      <div className="grid gap-4">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><CheckCircle2 className="text-success size-5" /> Requisition {created.reference} submitted</DialogTitle>
          <DialogDescription>
            It is now waiting for approval in the Approval Centre. Once approved, HR can open a vacancy and start adding
            candidates. You can&apos;t approve your own requisition.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter><Button onClick={onDone}>Done</Button></DialogFooter>
      </div>
    );
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>New job requisition</DialogTitle>
        <DialogDescription>A request to hire. It needs approval before a vacancy can be opened.</DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-[1fr_7rem]">
        <FormField label="Job title" htmlFor="rq-title" required>
          <Input id="rq-title" required minLength={2} maxLength={160} value={v.title} onChange={(e) => setV({ ...v, title: e.target.value })} />
        </FormField>
        <FormField label="Headcount" htmlFor="rq-hc" required>
          <Input id="rq-hc" type="number" min={1} max={500} required value={v.headcount} onChange={(e) => setV({ ...v, headcount: e.target.value })} />
        </FormField>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Department" htmlFor="rq-dept">
          <Select value={toSelect(v.department_id)} onValueChange={(x) => setV({ ...v, department_id: fromSelect(x), position_id: null })}>
            <SelectTrigger id="rq-dept"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value={NONE}>No department</SelectItem>
              {departments.data?.filter((d) => d.is_active).map((d) => <SelectItem key={d.id} value={d.id}>{d.name}</SelectItem>)}
            </SelectContent>
          </Select>
        </FormField>
        <FormField label="Position" htmlFor="rq-pos" hint="Optional link to a budgeted position.">
          <Select value={toSelect(v.position_id)} onValueChange={(x) => {
            const id = fromSelect(x);
            const p = positions.data?.find((p) => p.id === id);
            setV({ ...v, position_id: id, department_id: p?.department?.id ?? v.department_id, title: v.title || p?.title || "" });
          }}>
            <SelectTrigger id="rq-pos"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value={NONE}>No position</SelectItem>
              {deptPositions.map((p) => <SelectItem key={p.id} value={p.id}>{p.title} ({p.filled}/{p.budgeted_headcount} filled)</SelectItem>)}
            </SelectContent>
          </Select>
        </FormField>
        <FormField label="Hiring manager" htmlFor="rq-mgr" hint="Defaults to you.">
          <EmployeePicker id="rq-mgr" value={manager} onChange={setManager} placeholder="Me" />
        </FormField>
        <FormField label="Employment type" htmlFor="rq-type">
          <Select value={v.employment_type} onValueChange={(x) => setV({ ...v, employment_type: x as EmploymentType })}>
            <SelectTrigger id="rq-type"><SelectValue /></SelectTrigger>
            <SelectContent>{TYPES.map((t) => <SelectItem key={t} value={t}>{humanize(t)}</SelectItem>)}</SelectContent>
          </Select>
        </FormField>
        <FormField label="Location" htmlFor="rq-loc">
          <Input id="rq-loc" maxLength={120} value={v.location} onChange={(e) => setV({ ...v, location: e.target.value })} />
        </FormField>
        <FormField label="Target start date" htmlFor="rq-start">
          <Input id="rq-start" type="date" value={v.target_start_date} onChange={(e) => setV({ ...v, target_start_date: e.target.value })} />
        </FormField>
      </div>
      <fieldset className="grid gap-4 sm:grid-cols-[1fr_1fr_6rem]">
        <legend className="text-muted-foreground mb-2 text-xs font-medium tracking-wide uppercase">Salary range (optional)</legend>
        <FormField label="Minimum" htmlFor="rq-smin">
          <Input id="rq-smin" type="number" min={0} step={500} value={v.salary_min} onChange={(e) => setV({ ...v, salary_min: e.target.value })} />
        </FormField>
        <FormField label="Maximum" htmlFor="rq-smax">
          <Input id="rq-smax" type="number" min={0} step={500} value={v.salary_max} onChange={(e) => setV({ ...v, salary_max: e.target.value })} />
        </FormField>
        <FormField label="Currency" htmlFor="rq-cur">
          <Input id="rq-cur" required pattern="[A-Za-z]{3}" maxLength={3} value={v.salary_currency}
                 onChange={(e) => setV({ ...v, salary_currency: e.target.value.toUpperCase() })} />
        </FormField>
      </fieldset>
      <FormField label="Business justification" htmlFor="rq-just" required hint="Why the role is needed now. Shown to the approver.">
        <Textarea id="rq-just" required minLength={10} maxLength={4000} rows={3} value={v.justification}
                  onChange={(e) => setV({ ...v, justification: e.target.value })} />
      </FormField>
      <FormError message={create.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>Cancel</Button>
        <Button type="submit" disabled={create.isPending}>{create.isPending ? "Submitting…" : "Submit for approval"}</Button>
      </DialogFooter>
    </form>
  );
}
