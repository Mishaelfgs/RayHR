"use client";

import { useState } from "react";
import Link from "next/link";
import {
  ArrowRightLeft, Building2, CalendarClock, CalendarDays, Contact, Pencil, Plus, ShieldAlert, Star, Trash2, UserCheck, UserMinus,
  Undo2, UserPlus, Users, type LucideIcon,
} from "lucide-react";

import { EmptyState, ErrorState } from "@/components/common/states";
import { EmploymentStatusBadge } from "@/components/common/status-badges";
import { Checkbox, FormError, FormField } from "@/components/forms/form-field";
import { LeaveRequestTable } from "@/features/leave/request-table";
import { BalanceCards } from "@/features/leave/balance-cards";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDate, timeAgo } from "@/lib/utils";
import {
  useDeleteEmergencyContact, useDirectReports, useEmergencyContacts, useEmployeeHistory, useLeaveRequests,
  useSaveEmergencyContact,
} from "@/services/queries";
import type { EmergencyContact, EmployeeEventType } from "@/types/api";

const EVENT_ICONS: Record<EmployeeEventType, LucideIcon> = {
  hired: UserPlus,
  job_change: Pencil,
  department_change: Building2,
  position_change: ArrowRightLeft,
  manager_change: Users,
  status_change: UserCheck,
  termination_requested: ShieldAlert,
  termination_scheduled: CalendarClock,
  termination_cancelled: Undo2,
  terminated: UserMinus,
};

export function HistoryTimeline({ employeeId }: { employeeId: string }) {
  const q = useEmployeeHistory(employeeId);
  if (q.isLoading) return <div className="space-y-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-12" />)}</div>;
  if (q.isError) return <ErrorState message={q.error.message} onRetry={() => q.refetch()} />;
  if (!q.data?.length) return <EmptyState icon={CalendarDays} title="No history yet" description="Changes to this record will appear here." />;
  return (
    <ol className="relative space-y-5 border-l pl-6">
      {q.data.map((ev) => {
        const Icon = EVENT_ICONS[ev.event_type] ?? Pencil;
        const danger = ["terminated", "termination_requested", "termination_scheduled"].includes(ev.event_type);
        return (
          <li key={ev.id} className="relative">
            <span className={`bg-card absolute top-0 -left-[35px] flex size-6 items-center justify-center rounded-full border ${danger ? "text-destructive" : "text-primary"}`}>
              <Icon className="size-3.5" />
            </span>
            <p className="text-sm font-medium">{ev.summary}</p>
            <p className="text-muted-foreground mt-0.5 text-xs">
              Effective {formatDate(ev.effective_date)} · recorded by {ev.recorded_by_label}{" "}
              <time dateTime={ev.recorded_at} title={new Date(ev.recorded_at).toLocaleString()}>{timeAgo(ev.recorded_at)}</time>
            </p>
          </li>
        );
      })}
    </ol>
  );
}

export function DirectReports({ employeeId }: { employeeId: string }) {
  const q = useDirectReports(employeeId);
  if (q.isLoading) return <Skeleton className="h-16" />;
  if (q.isError) return <ErrorState message={q.error.message} onRetry={() => q.refetch()} />;
  if (!q.data?.length) return <p className="text-muted-foreground text-sm">No direct reports.</p>;
  return (
    <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
      {q.data.map((r) => (
        <li key={r.id}>
          <Link href={`/people/${r.id}`} className="hover:bg-muted/50 flex items-center gap-3 rounded-lg border p-2.5 transition-colors">
            <Avatar name={r.full_name} />
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-medium">{r.full_name}</span>
              <span className="text-muted-foreground block truncate text-xs">{r.job_title}</span>
            </span>
            {r.employment_status !== "active" && <EmploymentStatusBadge status={r.employment_status} />}
          </Link>
        </li>
      ))}
    </ul>
  );
}

export function EmergencyContacts({ employeeId, canEdit }: { employeeId: string; canEdit: boolean }) {
  const q = useEmergencyContacts(employeeId, true);
  const del = useDeleteEmergencyContact(employeeId);
  const [editing, setEditing] = useState<EmergencyContact | "new" | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<EmergencyContact | null>(null);

  return (
    <div>
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-sm font-semibold">Emergency contacts</h3>
        {canEdit && <Button size="sm" variant="outline" onClick={() => setEditing("new")}><Plus /> Add contact</Button>}
      </div>
      {q.isLoading ? <Skeleton className="h-16" /> : q.isError ? <ErrorState message={q.error.message} onRetry={() => q.refetch()} /> :
        !q.data?.length ? <EmptyState icon={Contact} title="No emergency contacts" className="py-6"
                                     description={canEdit ? "Add someone to contact in an emergency." : undefined} /> : (
        <ul className="grid gap-2 sm:grid-cols-2">
          {q.data.map((c) => (
            <li key={c.id} className="rounded-lg border p-3">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="flex items-center gap-2 text-sm font-medium">
                    {c.name}
                    {c.is_primary && <Badge variant="default"><Star /> Primary</Badge>}
                  </p>
                  <p className="text-muted-foreground text-xs">{c.relationship}</p>
                  <p className="mt-1.5 text-sm">{c.phone}</p>
                  {c.email && <p className="text-muted-foreground text-xs">{c.email}</p>}
                </div>
                {canEdit && (
                  <div className="flex">
                    <Button size="icon-sm" variant="ghost" aria-label={`Edit ${c.name}`} onClick={() => setEditing(c)}><Pencil /></Button>
                    <Button size="icon-sm" variant="ghost" aria-label={`Remove ${c.name}`} onClick={() => setConfirmDelete(c)}><Trash2 /></Button>
                  </div>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      <ContactDialog employeeId={employeeId} contact={editing} onClose={() => setEditing(null)} />
      <Dialog open={!!confirmDelete} onOpenChange={(v) => !v && setConfirmDelete(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Remove {confirmDelete?.name}?</DialogTitle>
            <DialogDescription>The contact is deleted from this employee&apos;s record. This is logged in the audit trail.</DialogDescription>
          </DialogHeader>
          <FormError message={del.error?.message} />
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirmDelete(null)}>Cancel</Button>
            <Button variant="destructive" disabled={del.isPending}
                    onClick={() => confirmDelete && del.mutate(confirmDelete.id, { onSuccess: () => setConfirmDelete(null) })}>
              {del.isPending ? "Removing…" : "Remove"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function ContactDialog({ employeeId, contact, onClose }: {
  employeeId: string; contact: EmergencyContact | "new" | null; onClose: () => void;
}) {
  return (
    <Dialog open={!!contact} onOpenChange={(v) => !v && onClose()}>
      <DialogContent>
        {contact && <ContactForm employeeId={employeeId} contact={contact === "new" ? null : contact} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function ContactForm({ employeeId, contact, onClose }: { employeeId: string; contact: EmergencyContact | null; onClose: () => void }) {
  const save = useSaveEmergencyContact(employeeId);
  const [v, setV] = useState({
    name: contact?.name ?? "", relationship: contact?.relationship ?? "", phone: contact?.phone ?? "",
    email: contact?.email ?? "", is_primary: contact?.is_primary ?? false,
  });
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    await save.mutateAsync({ id: contact?.id, ...v, email: v.email.trim() || null }).then(onClose, () => undefined);
  }
  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{contact ? "Edit emergency contact" : "Add emergency contact"}</DialogTitle>
        <DialogDescription>Visible only to roles that can see sensitive personal information.</DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Name" htmlFor="ec-name" required>
          <Input id="ec-name" required maxLength={200} value={v.name} onChange={(e) => setV({ ...v, name: e.target.value })} />
        </FormField>
        <FormField label="Relationship" htmlFor="ec-rel" required>
          <Input id="ec-rel" required maxLength={80} value={v.relationship} onChange={(e) => setV({ ...v, relationship: e.target.value })} />
        </FormField>
        <FormField label="Phone" htmlFor="ec-phone" required>
          <Input id="ec-phone" type="tel" required minLength={3} maxLength={40} value={v.phone} onChange={(e) => setV({ ...v, phone: e.target.value })} />
        </FormField>
        <FormField label="Email" htmlFor="ec-email">
          <Input id="ec-email" type="email" value={v.email} onChange={(e) => setV({ ...v, email: e.target.value })} />
        </FormField>
      </div>
      <Checkbox id="ec-primary" checked={v.is_primary} onChange={(b) => setV({ ...v, is_primary: b })}
                label="Primary contact" description="Replaces the current primary contact, if any." />
      <FormError message={save.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</Button>
      </DialogFooter>
    </form>
  );
}

export function EmployeeLeave({ employeeId }: { employeeId: string }) {
  const [year] = useState(() => new Date().getFullYear());
  const requests = useLeaveRequests({ employee_id: employeeId, page_size: 50 });
  return (
    <div className="space-y-6">
      <BalanceCards employeeId={employeeId} year={year} />
      <div>
        <h3 className="mb-3 text-sm font-semibold">Requests</h3>
        <LeaveRequestTable query={requests} showEmployee={false} emptyText="No leave requests for this employee." />
      </div>
    </div>
  );
}
