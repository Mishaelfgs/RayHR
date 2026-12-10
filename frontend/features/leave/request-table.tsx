"use client";

import { useState } from "react";
import Link from "next/link";
import type { UseQueryResult } from "@tanstack/react-query";
import { CalendarX, Check, X } from "lucide-react";

import { EmptyState, ErrorState } from "@/components/common/states";
import { LeaveStatusBadge } from "@/components/common/status-badges";
import { FormError, FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { formatDate } from "@/lib/utils";
import { useCancelLeave, useDecideLeave } from "@/services/queries";
import type { LeaveRequest, Page } from "@/types/api";

type Action = { req: LeaveRequest; kind: "cancel" | "approve" | "reject" };

export function LeaveRequestTable({
  query,
  showEmployee = true,
  decidable,
  emptyText = "No leave requests.",
}: {
  query: UseQueryResult<Page<LeaveRequest>>;
  showEmployee?: boolean;
  /** Approval ids the current user may decide (from the Approval Centre API). */
  decidable?: Set<string>;
  emptyText?: string;
}) {
  const [action, setAction] = useState<Action | null>(null);
  if (query.isLoading) return <div className="space-y-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-10" />)}</div>;
  if (query.isError) return <ErrorState message={query.error.message} onRetry={() => query.refetch()} />;
  const items = query.data?.items ?? [];
  if (!items.length) return <EmptyState icon={CalendarX} title={emptyText} className="py-8" />;

  return (
    <>
      <Table className={query.isFetching ? "opacity-70 transition-opacity" : undefined}>
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            {showEmployee && <TableHead>Employee</TableHead>}
            <TableHead>Type</TableHead>
            <TableHead>Dates</TableHead>
            <TableHead className="text-right">Days</TableHead>
            <TableHead>Status</TableHead>
            <TableHead className="hidden lg:table-cell">Note</TableHead>
            <TableHead className="text-right"><span className="sr-only">Actions</span></TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((r) => {
            const canDecide = r.status === "pending" && !!r.approval_id && !!decidable?.has(r.approval_id);
            return (
              <TableRow key={r.id}>
                {showEmployee && (
                  <TableCell>
                    <Link href={`/people/${r.employee.id}`} className="font-medium hover:underline">{r.employee.full_name}</Link>
                    <span className="text-muted-foreground block text-xs">{r.employee.employee_number}</span>
                  </TableCell>
                )}
                <TableCell>
                  <span className="flex items-center gap-2">
                    <span className="size-2 rounded-full" style={{ background: r.leave_type.colour ?? "var(--chart-1)" }} aria-hidden />
                    {r.leave_type.name}
                  </span>
                </TableCell>
                <TableCell className="tabular-nums">
                  {r.start_date === r.end_date ? formatDate(r.start_date) : <>{formatDate(r.start_date, true)} – {formatDate(r.end_date)}</>}
                  {r.half_day && <span className="text-muted-foreground"> (half day)</span>}
                </TableCell>
                <TableCell className="text-right tabular-nums">{r.days}</TableCell>
                <TableCell><LeaveStatusBadge status={r.status} /></TableCell>
                <TableCell className="text-muted-foreground hidden max-w-64 truncate whitespace-normal lg:table-cell">
                  {r.decision_note ?? r.reason ?? "—"}
                </TableCell>
                <TableCell className="text-right">
                  <div className="flex justify-end gap-1">
                    {canDecide && (
                      <>
                        <Button size="sm" variant="outline" onClick={() => setAction({ req: r, kind: "approve" })}><Check /> Approve</Button>
                        <Button size="sm" variant="ghost" onClick={() => setAction({ req: r, kind: "reject" })}><X /> Reject</Button>
                      </>
                    )}
                    {r.can_cancel && (
                      <Button size="sm" variant="ghost" onClick={() => setAction({ req: r, kind: "cancel" })}>Cancel</Button>
                    )}
                  </div>
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
      <ActionDialog action={action} onClose={() => setAction(null)} />
    </>
  );
}

function ActionDialog({ action, onClose }: { action: Action | null; onClose: () => void }) {
  return (
    <Dialog open={!!action} onOpenChange={(v) => !v && onClose()}>
      <DialogContent>{action && <ActionForm action={action} onClose={onClose} />}</DialogContent>
    </Dialog>
  );
}

function ActionForm({ action, onClose }: { action: Action; onClose: () => void }) {
  const cancel = useCancelLeave();
  const decide = useDecideLeave();
  const [note, setNote] = useState("");
  const { req, kind } = action;
  const m = kind === "cancel" ? cancel : decide;
  const period = req.start_date === req.end_date ? formatDate(req.start_date)
    : `${formatDate(req.start_date, true)} – ${formatDate(req.end_date)}`;

  function run() {
    const done = { onSuccess: onClose };
    if (kind === "cancel") cancel.mutate(req.id, done);
    else decide.mutate({ approvalId: req.approval_id!, decision: kind, note: note.trim() || undefined }, done);
  }

  const title = kind === "cancel" ? "Cancel this leave request?" : kind === "approve" ? "Approve leave" : "Reject leave";
  return (
    <div className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{title}</DialogTitle>
        <DialogDescription>
          {req.employee.full_name} · {req.leave_type.name} · {period} ({req.days} day{req.days === 1 ? "" : "s"})
        </DialogDescription>
      </DialogHeader>
      {kind === "cancel" && (
        <p className="text-muted-foreground text-sm">
          {req.status === "approved" ? "The days are returned to the balance." : "The pending approval is withdrawn."}
        </p>
      )}
      {kind !== "cancel" && (
        <FormField label={kind === "reject" ? "Reason (required)" : "Note (optional)"} htmlFor="leave-note"
                   hint="Shown to the employee.">
          <Textarea id="leave-note" rows={3} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
        </FormField>
      )}
      <FormError message={m.error?.message} />
      <DialogFooter>
        <Button variant="outline" onClick={onClose}>Back</Button>
        <Button variant={kind === "approve" ? "default" : "destructive"} onClick={run}
                disabled={m.isPending || (kind === "reject" && note.trim().length === 0)}>
          {m.isPending ? "Working…" : kind === "cancel" ? "Cancel request" : kind === "approve" ? "Approve" : "Reject"}
        </Button>
      </DialogFooter>
    </div>
  );
}
