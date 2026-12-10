"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { Checkbox, FormError, FormField, NONE, fromSelect, toSelect } from "@/components/forms/form-field";
import { EmployeePicker, type PickedEmployee } from "@/components/forms/employee-picker";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { can } from "@/lib/permissions";
import { humanize, isoDate } from "@/lib/utils";
import { useCreateEmployee, useDepartments, useMe, usePositions, useUpdateEmployee } from "@/services/queries";
import type { EmployeeDetail, EmployeeWrite, EmploymentStatus, EmploymentType } from "@/types/api";

const STATUSES: EmploymentStatus[] = ["onboarding", "active", "on_leave", "suspended"];
const TYPES: EmploymentType[] = ["full_time", "part_time", "contract", "temporary", "intern"];

interface State {
  employee_number: string;
  first_name: string;
  last_name: string;
  preferred_name: string;
  work_email: string;
  job_title: string;
  department_id: string | null;
  position_id: string | null;
  manager: PickedEmployee | null;
  employment_status: EmploymentStatus;
  employment_type: EmploymentType;
  hire_date: string;
  work_location: string;
  personal_email: string;
  phone: string;
  date_of_birth: string;
  effective_date: string;
}

function initial(e?: EmployeeDetail): State {
  const today = isoDate(new Date());
  return {
    employee_number: e?.employee_number ?? "",
    first_name: e?.first_name ?? "",
    last_name: e?.last_name ?? "",
    preferred_name: e?.preferred_name ?? "",
    work_email: e?.work_email ?? "",
    job_title: e?.job_title ?? "",
    department_id: e?.department?.id ?? null,
    position_id: e?.position_id ?? null,
    manager: e?.manager ? { id: e.manager.id, full_name: e.manager.full_name } : null,
    employment_status: e && e.employment_status !== "terminated" ? e.employment_status : "onboarding",
    employment_type: e?.employment_type ?? "full_time",
    hire_date: e?.hire_date ?? today,
    work_location: e?.work_location ?? "",
    personal_email: e?.personal_email ?? "",
    phone: e?.phone ?? "",
    date_of_birth: e?.date_of_birth ?? "",
    effective_date: today,
  };
}

const blank = (v: string) => (v.trim() === "" ? null : v.trim());

/** Builds a PATCH body with only the fields that actually changed. */
function diff(before: State, after: State, sensitive: boolean): EmployeeWrite {
  const out: EmployeeWrite = {};
  const text = ["first_name", "last_name", "work_email", "job_title"] as const;
  for (const k of text) if (before[k] !== after[k]) out[k] = after[k].trim();
  if (before.preferred_name !== after.preferred_name) out.preferred_name = blank(after.preferred_name);
  if (before.work_location !== after.work_location) out.work_location = blank(after.work_location);
  if (before.department_id !== after.department_id) out.department_id = after.department_id;
  if (before.position_id !== after.position_id) out.position_id = after.position_id;
  if ((before.manager?.id ?? null) !== (after.manager?.id ?? null)) out.manager_id = after.manager?.id ?? null;
  if (before.employment_status !== after.employment_status) out.employment_status = after.employment_status;
  if (before.employment_type !== after.employment_type) out.employment_type = after.employment_type;
  if (sensitive) {
    if (before.personal_email !== after.personal_email) out.personal_email = blank(after.personal_email);
    if (before.phone !== after.phone) out.phone = blank(after.phone);
    if (before.date_of_birth !== after.date_of_birth) out.date_of_birth = blank(after.date_of_birth);
  }
  return out;
}

export function EmployeeFormDialog({
  open,
  onOpenChange,
  employee,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  employee?: EmployeeDetail;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-2xl">
        {/* Remount on open so the form always starts from the current record. */}
        {open && <EmployeeForm employee={employee} onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  );
}

function EmployeeForm({ employee, onDone }: { employee?: EmployeeDetail; onDone: () => void }) {
  const router = useRouter();
  const { data: me } = useMe();
  const editing = !!employee;
  const sensitive = can(me, "employees.read_sensitive");
  const [start] = useState(() => initial(employee));
  const [s, setS] = useState<State>(start);
  const [error, setError] = useState<string | null>(null);
  const [anotherAfter, setAnotherAfter] = useState(false);
  const departments = useDepartments();
  const positions = usePositions();
  const create = useCreateEmployee();
  const update = useUpdateEmployee(employee?.id ?? "");
  const pending = create.isPending || update.isPending;
  const set = <K extends keyof State>(k: K, v: State[K]) => setS((p) => ({ ...p, [k]: v }));

  const deptPositions = (positions.data ?? []).filter(
    (p) => p.is_active && (!s.department_id || p.department?.id === s.department_id),
  );
  const changes = editing ? diff(start, s, sensitive) : null;
  const changed = changes ? Object.keys(changes).length > 0 : true;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      if (editing) {
        await update.mutateAsync({ ...changes, effective_date: s.effective_date });
        onDone();
      } else {
        const body: EmployeeWrite = {
          employee_number: s.employee_number.trim(), first_name: s.first_name.trim(), last_name: s.last_name.trim(),
          preferred_name: blank(s.preferred_name), work_email: s.work_email.trim(), job_title: s.job_title.trim(),
          department_id: s.department_id, position_id: s.position_id, manager_id: s.manager?.id ?? null,
          employment_status: s.employment_status, employment_type: s.employment_type, hire_date: s.hire_date,
          work_location: blank(s.work_location),
          ...(sensitive ? { personal_email: blank(s.personal_email), phone: blank(s.phone), date_of_birth: blank(s.date_of_birth) } : {}),
        };
        const created = await create.mutateAsync(body);
        if (anotherAfter) {
          setS(initial());
        } else {
          onDone();
          router.push(`/people/${created.id}`);
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-5">
      <DialogHeader>
        <DialogTitle>{editing ? `Edit ${employee.full_name}` : "Add employee"}</DialogTitle>
        <DialogDescription>
          {editing
            ? "Only changed fields are saved. Each change is recorded in the employee's history and the audit trail."
            : "Creates the employee record. A sign-in account is not created automatically."}
        </DialogDescription>
      </DialogHeader>

      <fieldset className="grid gap-4 sm:grid-cols-2">
        <legend className="text-muted-foreground mb-2 text-xs font-medium tracking-wide uppercase">Identity</legend>
        {!editing && (
          <FormField label="Employee number" htmlFor="ef-number" required hint="Letters, digits, - _ /">
            <Input id="ef-number" required value={s.employee_number} onChange={(e) => set("employee_number", e.target.value)}
                   pattern="[A-Za-z0-9_\/\-]+" maxLength={30} />
          </FormField>
        )}
        <FormField label="Work email" htmlFor="ef-email" required className={editing ? "sm:col-span-2" : undefined}>
          <Input id="ef-email" type="email" required value={s.work_email} onChange={(e) => set("work_email", e.target.value)} />
        </FormField>
        <FormField label="First name" htmlFor="ef-first" required>
          <Input id="ef-first" required value={s.first_name} onChange={(e) => set("first_name", e.target.value)} maxLength={100} />
        </FormField>
        <FormField label="Last name" htmlFor="ef-last" required>
          <Input id="ef-last" required value={s.last_name} onChange={(e) => set("last_name", e.target.value)} maxLength={100} />
        </FormField>
        <FormField label="Preferred name" htmlFor="ef-pref">
          <Input id="ef-pref" value={s.preferred_name} onChange={(e) => set("preferred_name", e.target.value)} maxLength={100} />
        </FormField>
      </fieldset>

      <fieldset className="grid gap-4 sm:grid-cols-2">
        <legend className="text-muted-foreground mb-2 text-xs font-medium tracking-wide uppercase">Role and reporting</legend>
        <FormField label="Job title" htmlFor="ef-title" required>
          <Input id="ef-title" required value={s.job_title} onChange={(e) => set("job_title", e.target.value)} maxLength={160} />
        </FormField>
        <FormField label="Department" htmlFor="ef-dept">
          <Select value={toSelect(s.department_id)}
                  onValueChange={(v) => setS((p) => ({ ...p, department_id: fromSelect(v), position_id: null }))}>
            <SelectTrigger id="ef-dept"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value={NONE}>No department</SelectItem>
              {departments.data?.filter((d) => d.is_active || d.id === s.department_id)
                .map((d) => <SelectItem key={d.id} value={d.id}>{d.name}</SelectItem>)}
            </SelectContent>
          </Select>
        </FormField>
        <FormField label="Position" htmlFor="ef-pos" hint={positions.isError ? "Positions could not be loaded" : undefined}>
          <Select value={toSelect(s.position_id)} onValueChange={(v) => {
            const id = fromSelect(v);
            const pos = positions.data?.find((p) => p.id === id);
            setS((p) => ({ ...p, position_id: id, department_id: pos?.department?.id ?? p.department_id,
                           job_title: p.job_title || pos?.title || "" }));
          }}>
            <SelectTrigger id="ef-pos"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value={NONE}>No position</SelectItem>
              {deptPositions.map((p) => (
                <SelectItem key={p.id} value={p.id}>
                  {p.title} · {p.code} ({p.filled}/{p.budgeted_headcount} filled)
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </FormField>
        <FormField label="Reports to" htmlFor="ef-manager">
          <EmployeePicker id="ef-manager" value={s.manager} onChange={(v) => set("manager", v)} excludeId={employee?.id}
                          placeholder="No manager" />
        </FormField>
      </fieldset>

      <fieldset className="grid gap-4 sm:grid-cols-2">
        <legend className="text-muted-foreground mb-2 text-xs font-medium tracking-wide uppercase">Employment</legend>
        <FormField label="Status" htmlFor="ef-status"
                   hint={editing ? "To end employment, use Request termination; it needs an approval." : undefined}>
          <Select value={s.employment_status} onValueChange={(v) => set("employment_status", v as EmploymentStatus)}>
            <SelectTrigger id="ef-status"><SelectValue /></SelectTrigger>
            <SelectContent>{STATUSES.map((v) => <SelectItem key={v} value={v}>{humanize(v)}</SelectItem>)}</SelectContent>
          </Select>
        </FormField>
        <FormField label="Employment type" htmlFor="ef-type">
          <Select value={s.employment_type} onValueChange={(v) => set("employment_type", v as EmploymentType)}>
            <SelectTrigger id="ef-type"><SelectValue /></SelectTrigger>
            <SelectContent>{TYPES.map((v) => <SelectItem key={v} value={v}>{humanize(v)}</SelectItem>)}</SelectContent>
          </Select>
        </FormField>
        {!editing && (
          <FormField label="Start date" htmlFor="ef-hire" required>
            <Input id="ef-hire" type="date" required value={s.hire_date} onChange={(e) => set("hire_date", e.target.value)} />
          </FormField>
        )}
        <FormField label="Work location" htmlFor="ef-loc">
          <Input id="ef-loc" value={s.work_location} onChange={(e) => set("work_location", e.target.value)} maxLength={120} />
        </FormField>
      </fieldset>

      {sensitive && (
        <fieldset className="grid gap-4 sm:grid-cols-2">
          <legend className="text-muted-foreground mb-2 text-xs font-medium tracking-wide uppercase">
            Personal (sensitive — values are not written to the audit trail)
          </legend>
          <FormField label="Personal email" htmlFor="ef-pemail">
            <Input id="ef-pemail" type="email" value={s.personal_email} onChange={(e) => set("personal_email", e.target.value)} />
          </FormField>
          <FormField label="Phone" htmlFor="ef-phone">
            <Input id="ef-phone" type="tel" value={s.phone} onChange={(e) => set("phone", e.target.value)} maxLength={40} />
          </FormField>
          <FormField label="Date of birth" htmlFor="ef-dob">
            <Input id="ef-dob" type="date" value={s.date_of_birth} onChange={(e) => set("date_of_birth", e.target.value)} />
          </FormField>
        </fieldset>
      )}

      {editing && (
        <FormField label="Effective date" htmlFor="ef-eff" hint="Recorded against each change in the employee's history.">
          <Input id="ef-eff" type="date" required value={s.effective_date} onChange={(e) => set("effective_date", e.target.value)}
                 className="sm:w-48" />
        </FormField>
      )}

      <FormError message={error} />
      <DialogFooter className="items-center">
        {!editing && (
          <div className="mr-auto">
            <Checkbox id="ef-another" checked={anotherAfter} onChange={setAnotherAfter} label="Add another after saving" />
          </div>
        )}
        <Button type="button" variant="outline" onClick={onDone}>Cancel</Button>
        <Button type="submit" disabled={pending || !changed}>
          {pending ? "Saving…" : editing ? (changed ? "Save changes" : "No changes") : "Create employee"}
        </Button>
      </DialogFooter>
    </form>
  );
}
