"use client";

import { useState } from "react";
import { CalendarDays, Pencil, Plus, Trash2 } from "lucide-react";

import { EmptyState, ErrorState } from "@/components/common/states";
import { Checkbox, FormError, FormField } from "@/components/forms/form-field";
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
import { formatDate, timeAgo } from "@/lib/utils";
import {
  useAddAdjustment, useAddHoliday, useDeleteHoliday, useHolidays, useLeaveAdjustments, useLeaveTypes, useSaveLeaveType,
} from "@/services/queries";
import type { Holiday, LeaveAccrual, LeaveAdjustmentKind, LeaveType } from "@/types/api";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const ADJUSTMENT_KIND: Record<LeaveAdjustmentKind, string | null> = {
  manual: null, carry_over_in: "Carried over", carry_over_out: "Carried out", carry_over_expired: "Expired",
};

export function HolidayList({ year, canManage }: { year: number; canManage: boolean }) {
  const q = useHolidays(year);
  const del = useDeleteHoliday();
  const add = useAddHoliday();
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState({ holiday_date: "", name: "" });
  const [removing, setRemoving] = useState<Holiday | null>(null);

  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-3">
        <div>
          <CardTitle>Public holidays {year}</CardTitle>
          <CardDescription>Excluded from working-day counts for every leave request.</CardDescription>
        </div>
        {canManage && <Button size="sm" variant="outline" onClick={() => setAdding((v) => !v)}><Plus /> Add</Button>}
      </CardHeader>
      <CardContent>
        {adding && (
          <form className="mb-4 grid gap-3 rounded-lg border p-3 sm:grid-cols-[10rem_1fr_auto] sm:items-end"
                onSubmit={(e) => { e.preventDefault(); add.mutate(form, { onSuccess: () => { setForm({ holiday_date: "", name: "" }); setAdding(false); } }); }}>
            <FormField label="Date" htmlFor="hol-date" required>
              <Input id="hol-date" type="date" required value={form.holiday_date} onChange={(e) => setForm({ ...form, holiday_date: e.target.value })} />
            </FormField>
            <FormField label="Name" htmlFor="hol-name" required>
              <Input id="hol-name" required maxLength={120} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
            </FormField>
            <Button type="submit" disabled={add.isPending}>{add.isPending ? "Adding…" : "Add holiday"}</Button>
            <div className="sm:col-span-3"><FormError message={add.error?.message} /></div>
          </form>
        )}
        {q.isLoading ? <Skeleton className="h-24" /> : q.isError ? <ErrorState message={q.error.message} onRetry={() => q.refetch()} /> :
          !q.data?.length ? <EmptyState icon={CalendarDays} title={`No public holidays recorded for ${year}`} className="py-6" /> : (
          <ul className="divide-y">
            {q.data.map((h) => (
              <li key={h.id} className="flex items-center justify-between gap-3 py-2 text-sm">
                <span className="flex items-baseline gap-3">
                  <time dateTime={h.holiday_date} className="text-muted-foreground w-28 shrink-0 tabular-nums">{formatDate(h.holiday_date)}</time>
                  {h.name}
                </span>
                {canManage && <Button size="icon-sm" variant="ghost" aria-label={`Remove ${h.name}`} onClick={() => setRemoving(h)}><Trash2 /></Button>}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
      <Dialog open={!!removing} onOpenChange={(v) => !v && setRemoving(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Remove {removing?.name}?</DialogTitle>
            <DialogDescription>
              Future working-day counts will include this date. Requests already submitted keep the day count they were
              calculated with.
            </DialogDescription>
          </DialogHeader>
          <FormError message={del.error?.message} />
          <DialogFooter>
            <Button variant="outline" onClick={() => setRemoving(null)}>Cancel</Button>
            <Button variant="destructive" disabled={del.isPending}
                    onClick={() => removing && del.mutate(removing.id, { onSuccess: () => setRemoving(null) })}>Remove</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  );
}

export function LeaveTypesAdmin() {
  const q = useLeaveTypes(true);
  const [editing, setEditing] = useState<LeaveType | "new" | null>(null);
  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-3">
        <div>
          <CardTitle>Leave types</CardTitle>
          <CardDescription>Entitlements are pro-rated by employment dates in the year and rounded to the nearest half day.</CardDescription>
        </div>
        <Button size="sm" variant="outline" onClick={() => setEditing("new")}><Plus /> New type</Button>
      </CardHeader>
      <CardContent className="px-0">
        {q.isLoading ? <Skeleton className="mx-6 h-24" /> : q.isError ? <ErrorState message={q.error.message} onRetry={() => q.refetch()} /> : (
          <Table>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead className="pl-6">Type</TableHead>
                <TableHead className="text-right">Days / year</TableHead>
                <TableHead>Rules</TableHead>
                <TableHead className="pr-6 text-right"><span className="sr-only">Edit</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {q.data?.map((t) => (
                <TableRow key={t.id} className={t.is_active ? undefined : "opacity-60"}>
                  <TableCell className="pl-6">
                    <span className="flex items-center gap-2 font-medium">
                      <span className="size-2.5 rounded-full" style={{ background: t.colour ?? "var(--chart-1)" }} aria-hidden />
                      {t.name} <span className="text-muted-foreground text-xs font-normal">{t.code}</span>
                    </span>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{t.tracks_balance ? t.annual_entitlement_days : "—"}</TableCell>
                  <TableCell>
                    <div className="flex flex-wrap gap-1">
                      {!t.is_active && <Badge variant="muted">Inactive</Badge>}
                      <Badge variant={t.is_paid ? "secondary" : "muted"}>{t.is_paid ? "Paid" : "Unpaid"}</Badge>
                      {!t.tracks_balance && <Badge variant="muted">No allowance</Badge>}
                      {t.accrual === "monthly" && <Badge variant="outline">Builds up monthly</Badge>}
                      {t.carry_over_max_days > 0 && (
                        <Badge variant="outline">
                          Carries over up to {t.carry_over_max_days} day{t.carry_over_max_days === 1 ? "" : "s"}
                          {t.carry_over_expiry_month ? `, use by end of ${MONTHS[t.carry_over_expiry_month - 1]}` : ""}
                        </Badge>
                      )}
                      <Badge variant={t.requires_approval ? "outline" : "muted"}>{t.requires_approval ? "Needs approval" : "Auto-approved"}</Badge>
                    </div>
                  </TableCell>
                  <TableCell className="pr-6 text-right">
                    <Button size="icon-sm" variant="ghost" aria-label={`Edit ${t.name}`} onClick={() => setEditing(t)}><Pencil /></Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
      <Dialog open={!!editing} onOpenChange={(v) => !v && setEditing(null)}>
        <DialogContent>{editing && <LeaveTypeForm type={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}</DialogContent>
      </Dialog>
    </Card>
  );
}

function LeaveTypeForm({ type, onClose }: { type: LeaveType | null; onClose: () => void }) {
  const save = useSaveLeaveType();
  const [v, setV] = useState({
    code: type?.code ?? "", name: type?.name ?? "", description: type?.description ?? "",
    annual_entitlement_days: String(type?.annual_entitlement_days ?? 0), tracks_balance: type?.tracks_balance ?? true,
    is_paid: type?.is_paid ?? true, requires_approval: type?.requires_approval ?? true, is_active: type?.is_active ?? true,
    colour: type?.colour ?? "#3161c9",
    accrual: (type?.accrual ?? "upfront") as LeaveAccrual,
    carry_over_max_days: String(type?.carry_over_max_days ?? 0),
    carry_over_expiry_month: type?.carry_over_expiry_month ? String(type.carry_over_expiry_month) : "never",
  });
  const tracks = type ? type.tracks_balance : v.tracks_balance;
  const carries = Number(v.carry_over_max_days) > 0;
  function submit(e: React.FormEvent) {
    e.preventDefault();
    const common = { name: v.name.trim(), description: v.description.trim() || null,
                     annual_entitlement_days: Number(v.annual_entitlement_days), requires_approval: v.requires_approval, colour: v.colour,
                     ...(tracks ? {
                       accrual: v.accrual, carry_over_max_days: Number(v.carry_over_max_days),
                       carry_over_expiry_month: carries && v.carry_over_expiry_month !== "never" ? Number(v.carry_over_expiry_month) : null,
                     } : {}) };
    const body = type ? { id: type.id, ...common, is_active: v.is_active }
      : { ...common, code: v.code.trim().toUpperCase(), tracks_balance: v.tracks_balance, is_paid: v.is_paid };
    save.mutate(body, { onSuccess: onClose });
  }
  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{type ? `Edit ${type.name}` : "New leave type"}</DialogTitle>
        <DialogDescription>
          {type ? "Code, paid status and balance tracking are fixed once created, so past balances stay consistent." : "Applies to every employee in the organisation."}
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-[8rem_1fr]">
        <FormField label="Code" htmlFor="lt-code" required>
          <Input id="lt-code" required disabled={!!type} maxLength={20} pattern="[A-Za-z0-9_\-]+" value={v.code}
                 onChange={(e) => setV({ ...v, code: e.target.value.toUpperCase() })} />
        </FormField>
        <FormField label="Name" htmlFor="lt-name" required>
          <Input id="lt-name" required maxLength={120} value={v.name} onChange={(e) => setV({ ...v, name: e.target.value })} />
        </FormField>
      </div>
      <FormField label="Description" htmlFor="lt-desc">
        <Textarea id="lt-desc" rows={2} maxLength={2000} value={v.description} onChange={(e) => setV({ ...v, description: e.target.value })} />
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Days per year" htmlFor="lt-days" hint="Whole or half days.">
          <Input id="lt-days" type="number" min={0} max={366} step={0.5} required disabled={type ? !type.tracks_balance : !v.tracks_balance}
                 value={v.annual_entitlement_days} onChange={(e) => setV({ ...v, annual_entitlement_days: e.target.value })} />
        </FormField>
        <FormField label="Colour" htmlFor="lt-colour">
          <Input id="lt-colour" type="color" value={v.colour} onChange={(e) => setV({ ...v, colour: e.target.value })} className="h-9 w-20 p-1" />
        </FormField>
      </div>
      {tracks && (
        <fieldset className="grid gap-4 rounded-lg border p-3">
          <legend className="px-1 text-sm font-medium">Balance rules</legend>
          <FormField label="How the allowance becomes available" htmlFor="lt-accrual"
                     hint={v.accrual === "monthly"
                       ? "Days build up through the year, counted to the end of each month. Leave can be booked against what will have built up by the month it starts."
                       : "The whole year's allowance is available from 1 January (pro-rated for joiners and leavers)."}>
            <Select value={v.accrual} onValueChange={(a) => setV({ ...v, accrual: a as LeaveAccrual })}>
              <SelectTrigger id="lt-accrual" className="sm:w-64"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="upfront">All at the start of the year</SelectItem>
                <SelectItem value="monthly">Builds up monthly</SelectItem>
              </SelectContent>
            </Select>
          </FormField>
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField label="Carry over up to (days)" htmlFor="lt-carry" hint="Unused days moved into the next year on 1 January. 0: none.">
              <Input id="lt-carry" type="number" min={0} max={366} step={0.5} required value={v.carry_over_max_days}
                     onChange={(e) => setV({ ...v, carry_over_max_days: e.target.value })} />
            </FormField>
            <FormField label="Carried days must be used by" htmlFor="lt-expiry" hint={carries ? "Days taken count against carried days first." : "Set a carry-over first."}>
              <Select value={carries ? v.carry_over_expiry_month : "never"} disabled={!carries}
                      onValueChange={(m) => setV({ ...v, carry_over_expiry_month: m })}>
                <SelectTrigger id="lt-expiry"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="never">No deadline</SelectItem>
                  {MONTHS.map((m, i) => <SelectItem key={m} value={String(i + 1)}>End of {m}</SelectItem>)}
                </SelectContent>
              </Select>
            </FormField>
          </div>
        </fieldset>
      )}
      <div className="grid gap-2.5">
        {!type && <Checkbox id="lt-track" checked={v.tracks_balance} onChange={(b) => setV({ ...v, tracks_balance: b })}
                            label="Tracks an allowance" description="Off for types like sickness that are recorded but not capped." />}
        {!type && <Checkbox id="lt-paid" checked={v.is_paid} onChange={(b) => setV({ ...v, is_paid: b })} label="Paid leave" />}
        <Checkbox id="lt-appr" checked={v.requires_approval} onChange={(b) => setV({ ...v, requires_approval: b })}
                  label="Requires approval" description="Off: requests are recorded as approved immediately." />
        {type && <Checkbox id="lt-active" checked={v.is_active} onChange={(b) => setV({ ...v, is_active: b })}
                           label="Active" description="Inactive types can't be requested; history is kept." />}
      </div>
      <FormError message={save.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</Button>
      </DialogFooter>
    </form>
  );
}

export function AdjustmentsAdmin({ year }: { year: number }) {
  const types = useLeaveTypes();
  const add = useAddAdjustment();
  const [employee, setEmployee] = useState<PickedEmployee | null>(null);
  const [typeId, setTypeId] = useState("");
  const [days, setDays] = useState("");
  const [reason, setReason] = useState("");
  const [adjYear, setAdjYear] = useState(year);
  const history = useLeaveAdjustments(employee?.id ?? "", adjYear, !!employee);
  const tracked = types.data?.filter((t) => t.tracks_balance) ?? [];

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!employee) return;
    add.mutate({ employee_id: employee.id, leave_type_id: typeId, year: adjYear, days: Number(days), reason: reason.trim() },
               { onSuccess: () => { setDays(""); setReason(""); } });
  }
  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>Balance adjustments</CardTitle>
          <CardDescription>Carry-over, time off in lieu or corrections. Each adjustment needs a reason and is audited.</CardDescription>
        </div>
      </CardHeader>
      <CardContent className="grid gap-4">
        <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
          <FormField label="Employee" htmlFor="adj-emp" required className="sm:col-span-2">
            <EmployeePicker id="adj-emp" value={employee} onChange={setEmployee} />
          </FormField>
          <FormField label="Leave type" htmlFor="adj-type" required>
            <Select value={typeId} onValueChange={setTypeId}>
              <SelectTrigger id="adj-type"><SelectValue placeholder="Choose" /></SelectTrigger>
              <SelectContent>{tracked.map((t) => <SelectItem key={t.id} value={t.id}>{t.name}</SelectItem>)}</SelectContent>
            </Select>
          </FormField>
          <div className="grid grid-cols-2 gap-3">
            <FormField label="Year" htmlFor="adj-year" required>
              <Input id="adj-year" type="number" min={2000} max={2100} required value={adjYear} onChange={(e) => setAdjYear(Number(e.target.value))} />
            </FormField>
            <FormField label="Days (±)" htmlFor="adj-days" required>
              <Input id="adj-days" type="number" step={0.5} min={-366} max={366} required value={days} onChange={(e) => setDays(e.target.value)} />
            </FormField>
          </div>
          <FormField label="Reason" htmlFor="adj-reason" required className="sm:col-span-2">
            <Input id="adj-reason" required minLength={3} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} />
          </FormField>
          <div className="sm:col-span-2"><FormError message={add.error?.message} /></div>
          <div className="sm:col-span-2">
            <Button type="submit" disabled={!employee || !typeId || !days || Number(days) === 0 || add.isPending}>
              {add.isPending ? "Saving…" : "Add adjustment"}
            </Button>
          </div>
        </form>
        {employee && (
          <div>
            <h4 className="mb-2 text-sm font-medium">{employee.full_name}: adjustments in {adjYear}</h4>
            {history.isLoading ? <Skeleton className="h-10" /> : history.isError ? <ErrorState message={history.error.message} /> :
              !history.data?.length ? <p className="text-muted-foreground text-sm">None.</p> : (
              <ul className="divide-y text-sm">
                {history.data.map((a) => (
                  <li key={a.id} className="flex justify-between gap-3 py-2">
                    <span>
                      {types.data?.find((t) => t.id === a.leave_type_id)?.name ?? "Leave"} · {a.reason}
                      {ADJUSTMENT_KIND[a.kind] && <Badge variant="outline" className="ml-1.5">{ADJUSTMENT_KIND[a.kind]}</Badge>}
                    </span>
                    <span className="text-muted-foreground shrink-0 text-xs">
                      <span className="text-foreground tabular-nums">{a.days > 0 ? "+" : ""}{a.days}</span> · {a.created_by_label}, {timeAgo(a.created_at)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
