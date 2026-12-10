"use client";

import { useState } from "react";
import Link from "next/link";
import { ArrowLeft, Building2, Pencil, Plus } from "lucide-react";

import { EmptyState, ErrorState, PageHeader, RestrictedState } from "@/components/common/states";
import { Checkbox, FormError, FormField, NONE, fromSelect, toSelect } from "@/components/forms/form-field";
import { EmployeePicker, type PickedEmployee } from "@/components/forms/employee-picker";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { can } from "@/lib/permissions";
import { useDepartments, useEmployee, useMe, usePositions, useSaveDepartment, useSavePosition } from "@/services/queries";
import type { Department, Position } from "@/types/api";

export function OrganisationPage() {
  const { data: me } = useMe();
  const departments = useDepartments();
  const positions = usePositions(can(me, "departments.read"));
  const write = can(me, "departments.write");
  const [dept, setDept] = useState<Department | "new" | null>(null);
  const [pos, setPos] = useState<Position | "new" | null>(null);

  if (me && !can(me, "departments.read")) return <Card><RestrictedState permission="departments.read" /></Card>;
  const deptName = (id: string | null) => departments.data?.find((d) => d.id === id)?.name;

  return (
    <div className="space-y-5">
      <Button asChild variant="ghost" size="sm" className="-ml-2"><Link href="/people"><ArrowLeft /> Directory</Link></Button>
      <PageHeader title="Organisation" description="Departments, reporting structure and budgeted positions." />

      <Card>
        <CardHeader className="flex-row items-start justify-between gap-3">
          <div>
            <CardTitle>Departments</CardTitle>
            <CardDescription>Headcount counts employees who have not left.</CardDescription>
          </div>
          {write && <Button size="sm" variant="outline" onClick={() => setDept("new")}><Plus /> New department</Button>}
        </CardHeader>
        <CardContent className="px-0">
          {departments.isLoading ? <Skeleton className="mx-6 h-32" /> : departments.isError ? <ErrorState message={departments.error.message} onRetry={() => departments.refetch()} /> :
            !departments.data?.length ? <EmptyState icon={Building2} title="No departments yet" /> : (
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead className="pl-6">Department</TableHead>
                  <TableHead className="hidden md:table-cell">Part of</TableHead>
                  <TableHead className="text-right">Headcount</TableHead>
                  <TableHead className="pr-6 text-right"><span className="sr-only">Actions</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {departments.data.map((d) => (
                  <TableRow key={d.id} className={d.is_active ? undefined : "opacity-60"}>
                    <TableCell className="pl-6">
                      <Link href={`/people?department=${d.id}`} className="font-medium hover:underline">{d.name}</Link>
                      <span className="text-muted-foreground ml-2 text-xs">{d.code}</span>
                      {!d.is_active && <Badge variant="muted" className="ml-2">Inactive</Badge>}
                      {d.description && <span className="text-muted-foreground block max-w-md truncate text-xs">{d.description}</span>}
                    </TableCell>
                    <TableCell className="text-muted-foreground hidden md:table-cell">{deptName(d.parent_id) ?? "—"}</TableCell>
                    <TableCell className="text-right tabular-nums">{d.employee_count}</TableCell>
                    <TableCell className="pr-6 text-right">
                      {write && <Button size="icon-sm" variant="ghost" aria-label={`Edit ${d.name}`} onClick={() => setDept(d)}><Pencil /></Button>}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex-row items-start justify-between gap-3">
          <div>
            <CardTitle>Positions</CardTitle>
            <CardDescription>Filled counts employees in the position who have not left.</CardDescription>
          </div>
          {write && <Button size="sm" variant="outline" onClick={() => setPos("new")}><Plus /> New position</Button>}
        </CardHeader>
        <CardContent className="px-0">
          {positions.isLoading ? <Skeleton className="mx-6 h-32" /> : positions.isError ? <ErrorState message={positions.error.message} onRetry={() => positions.refetch()} /> :
            !positions.data?.length ? <EmptyState icon={Building2} title="No positions yet" /> : (
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead className="pl-6">Position</TableHead>
                  <TableHead className="hidden md:table-cell">Department</TableHead>
                  <TableHead className="hidden sm:table-cell">Grade</TableHead>
                  <TableHead className="text-right">Filled / budget</TableHead>
                  <TableHead className="pr-6 text-right"><span className="sr-only">Actions</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {positions.data.map((p) => {
                  const vacant = p.budgeted_headcount - p.filled;
                  return (
                    <TableRow key={p.id} className={p.is_active ? undefined : "opacity-60"}>
                      <TableCell className="pl-6">
                        <span className="font-medium">{p.title}</span>
                        <span className="text-muted-foreground ml-2 text-xs">{p.code}</span>
                        {!p.is_active && <Badge variant="muted" className="ml-2">Inactive</Badge>}
                      </TableCell>
                      <TableCell className="text-muted-foreground hidden md:table-cell">{p.department?.name ?? "—"}</TableCell>
                      <TableCell className="text-muted-foreground hidden sm:table-cell">{p.grade ?? "—"}</TableCell>
                      <TableCell className="text-right tabular-nums">
                        {p.filled} / {p.budgeted_headcount}
                        {vacant > 0 && <Badge variant="warning" className="ml-2">{vacant} open</Badge>}
                        {vacant < 0 && <Badge variant="destructive" className="ml-2">{-vacant} over</Badge>}
                      </TableCell>
                      <TableCell className="pr-6 text-right">
                        {write && <Button size="icon-sm" variant="ghost" aria-label={`Edit ${p.title}`} onClick={() => setPos(p)}><Pencil /></Button>}
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Dialog open={!!dept} onOpenChange={(v) => !v && setDept(null)}>
        <DialogContent>{dept && <DepartmentForm dept={dept === "new" ? null : dept} all={departments.data ?? []} onClose={() => setDept(null)} />}</DialogContent>
      </Dialog>
      <Dialog open={!!pos} onOpenChange={(v) => !v && setPos(null)}>
        <DialogContent>{pos && <PositionForm pos={pos === "new" ? null : pos} departments={departments.data ?? []} onClose={() => setPos(null)} />}</DialogContent>
      </Dialog>
    </div>
  );
}

function DepartmentForm({ dept, all, onClose }: { dept: Department | null; all: Department[]; onClose: () => void }) {
  const save = useSaveDepartment();
  const head = useEmployee(dept?.head_employee_id ?? "");
  const [v, setV] = useState({
    name: dept?.name ?? "", code: dept?.code ?? "", description: dept?.description ?? "",
    parent_id: dept?.parent_id ?? null, is_active: dept?.is_active ?? true,
  });
  const [headPick, setHeadPick] = useState<PickedEmployee | null | undefined>(undefined);
  const currentHead = headPick !== undefined ? headPick
    : head.data ? { id: head.data.id, full_name: head.data.full_name } : null;

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const base = { name: v.name.trim(), description: v.description.trim() || null, parent_id: v.parent_id };
    if (dept) {
      save.mutate({ id: dept.id, ...base, is_active: v.is_active,
                    ...(headPick !== undefined ? { head_employee_id: headPick?.id ?? null } : {}) }, { onSuccess: onClose });
    } else {
      save.mutate({ ...base, code: v.code.trim().toUpperCase() }, { onSuccess: onClose });
    }
  }
  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{dept ? `Edit ${dept.name}` : "New department"}</DialogTitle>
        <DialogDescription>Changes are recorded in the audit trail.</DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-[1fr_8rem]">
        <FormField label="Name" htmlFor="d-name" required>
          <Input id="d-name" required maxLength={160} value={v.name} onChange={(e) => setV({ ...v, name: e.target.value })} />
        </FormField>
        <FormField label="Code" htmlFor="d-code" required>
          <Input id="d-code" required disabled={!!dept} maxLength={20} pattern="[A-Za-z0-9_\-]+" value={v.code}
                 onChange={(e) => setV({ ...v, code: e.target.value.toUpperCase() })} />
        </FormField>
      </div>
      <FormField label="Part of" htmlFor="d-parent">
        <Select value={toSelect(v.parent_id)} onValueChange={(x) => setV({ ...v, parent_id: fromSelect(x) })}>
          <SelectTrigger id="d-parent"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value={NONE}>Top level</SelectItem>
            {all.filter((d) => d.id !== dept?.id).map((d) => <SelectItem key={d.id} value={d.id}>{d.name}</SelectItem>)}
          </SelectContent>
        </Select>
      </FormField>
      {dept && (
        <FormField label="Head of department" htmlFor="d-head">
          <EmployeePicker id="d-head" value={currentHead} onChange={(p) => setHeadPick(p)} placeholder="No head" />
        </FormField>
      )}
      <FormField label="Description" htmlFor="d-desc">
        <Textarea id="d-desc" rows={2} maxLength={2000} value={v.description} onChange={(e) => setV({ ...v, description: e.target.value })} />
      </FormField>
      {dept && <Checkbox id="d-active" checked={v.is_active} onChange={(b) => setV({ ...v, is_active: b })} label="Active" />}
      <FormError message={save.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</Button>
      </DialogFooter>
    </form>
  );
}

function PositionForm({ pos, departments, onClose }: { pos: Position | null; departments: Department[]; onClose: () => void }) {
  const save = useSavePosition();
  const [v, setV] = useState({
    title: pos?.title ?? "", code: pos?.code ?? "", department_id: pos?.department?.id ?? null,
    grade: pos?.grade ?? "", budgeted_headcount: String(pos?.budgeted_headcount ?? 1), is_active: pos?.is_active ?? true,
  });
  function submit(e: React.FormEvent) {
    e.preventDefault();
    const base = { title: v.title.trim(), department_id: v.department_id, grade: v.grade.trim() || null,
                   budgeted_headcount: Number(v.budgeted_headcount) };
    save.mutate(pos ? { id: pos.id, ...base, is_active: v.is_active } : { ...base, code: v.code.trim().toUpperCase() },
                { onSuccess: onClose });
  }
  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{pos ? `Edit ${pos.title}` : "New position"}</DialogTitle>
        <DialogDescription>Budgeted headcount drives the open-positions figure on the Command Centre.</DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-[1fr_9rem]">
        <FormField label="Title" htmlFor="p-title" required>
          <Input id="p-title" required maxLength={160} value={v.title} onChange={(e) => setV({ ...v, title: e.target.value })} />
        </FormField>
        <FormField label="Code" htmlFor="p-code" required>
          <Input id="p-code" required disabled={!!pos} maxLength={30} pattern="[A-Za-z0-9_\-]+" value={v.code}
                 onChange={(e) => setV({ ...v, code: e.target.value.toUpperCase() })} />
        </FormField>
      </div>
      <FormField label="Department" htmlFor="p-dept">
        <Select value={toSelect(v.department_id)} onValueChange={(x) => setV({ ...v, department_id: fromSelect(x) })}>
          <SelectTrigger id="p-dept"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value={NONE}>No department</SelectItem>
            {departments.map((d) => <SelectItem key={d.id} value={d.id}>{d.name}</SelectItem>)}
          </SelectContent>
        </Select>
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Grade" htmlFor="p-grade">
          <Input id="p-grade" maxLength={20} value={v.grade} onChange={(e) => setV({ ...v, grade: e.target.value })} />
        </FormField>
        <FormField label="Budgeted headcount" htmlFor="p-hc" required>
          <Input id="p-hc" type="number" min={0} max={10000} required value={v.budgeted_headcount}
                 onChange={(e) => setV({ ...v, budgeted_headcount: e.target.value })} />
        </FormField>
      </div>
      {pos && <Checkbox id="p-active" checked={v.is_active} onChange={(b) => setV({ ...v, is_active: b })} label="Active" />}
      <FormError message={save.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</Button>
      </DialogFooter>
    </form>
  );
}
