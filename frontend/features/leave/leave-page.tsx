"use client";

import { useMemo, useState } from "react";
import { CalendarPlus, Clock, Link2Off } from "lucide-react";

import { EmptyState, PageHeader } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { can } from "@/lib/permissions";
import { cn, humanize } from "@/lib/utils";
import { useApprovals, useDirectReports, useLeaveRequests, useMe } from "@/services/queries";
import { BalanceCards } from "./balance-cards";
import { AdjustmentsAdmin, HolidayList, LeaveTypesAdmin } from "./leave-admin";
import { LeaveRequestDialog } from "./request-dialog";
import { LeaveRequestTable } from "./request-table";

type Tab = "mine" | "team" | "all" | "holidays" | "settings";
const STATUSES = ["pending", "approved", "rejected", "cancelled"];

export function LeavePage() {
  const { data: me, isLoading } = useMe();
  const [tab, setTab] = useState<Tab>("mine");
  const [open, setOpen] = useState(false);
  const [year, setYear] = useState(() => new Date().getFullYear());
  const linked = !!me?.employee_id;
  const reports = useDirectReports(me?.employee_id ?? "");
  const hasTeam = linked && (reports.data?.length ?? 0) > 0;
  const readAll = can(me, "leave.read_all");
  const manage = can(me, "leave.manage");
  // Approval ids this user may decide; used to show Approve/Reject on leave rows.
  const approvals = useApprovals("pending", can(me, "approvals.read"));
  const decidable = useMemo(
    () => new Set((approvals.data?.items ?? []).filter((a) => a.can_decide).map((a) => a.id)),
    [approvals.data],
  );

  if (isLoading || !me) return <Skeleton className="h-96 rounded-xl" />;

  const tabs: { key: Tab; label: string; show: boolean }[] = [
    { key: "mine", label: "My leave", show: true },
    { key: "team", label: "My team", show: hasTeam },
    { key: "all", label: "All requests", show: readAll },
    { key: "holidays", label: "Public holidays", show: true },
    { key: "settings", label: "Leave settings", show: manage },
  ];
  const canRequest = can(me, "leave.request") && (linked || manage);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Leave & Attendance"
        description="Balances and working days are calculated by deterministic rules in the backend, never by AI."
        actions={canRequest && <Button onClick={() => setOpen(true)}><CalendarPlus /> Request leave</Button>}
      />
      <div className="border-b" role="tablist">
        <div className="-mb-px flex gap-1 overflow-x-auto">
          {tabs.filter((t) => t.show).map((t) => (
            <button key={t.key} role="tab" aria-selected={tab === t.key} onClick={() => setTab(t.key)}
                    className={cn("border-b-2 px-3 py-2 text-sm whitespace-nowrap transition-colors",
                      tab === t.key ? "border-primary text-foreground font-medium" : "text-muted-foreground hover:text-foreground border-transparent")}>
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {tab === "mine" && (linked ? <MyLeave year={year} setYear={setYear} /> : (
        <Card><EmptyState icon={Link2Off} title="Your account isn't linked to an employee record"
                          description="Balances and self-service requests need a linked employee record. Ask an administrator to link your account." /></Card>
      ))}
      {tab === "team" && hasTeam && <RequestsCard title="Team requests" description="Leave for people who report to you. Pending requests assigned to you can be decided here or in the Approval Centre."
                                                  scope="team" decidable={decidable} />}
      {tab === "all" && readAll && <RequestsCard title="All leave requests" description="Every request in the organisation." scope="all" decidable={decidable} />}
      {tab === "holidays" && <HolidayList year={year} canManage={manage} />}
      {tab === "settings" && manage && (
        <div className="grid gap-5 xl:grid-cols-2">
          <div className="xl:col-span-2"><LeaveTypesAdmin /></div>
          <AdjustmentsAdmin year={year} />
          <AttendancePlanned />
        </div>
      )}
      {tab !== "settings" && <AttendancePlanned compact />}

      <LeaveRequestDialog open={open} onOpenChange={setOpen} onBehalf={manage} />
    </div>
  );
}

function MyLeave({ year, setYear }: { year: number; setYear: (y: number) => void }) {
  const { data: me } = useMe();
  const [now] = useState(() => new Date().getFullYear());
  const requests = useLeaveRequests({ employee_id: me?.employee_id ?? undefined, page_size: 50 }, !!me?.employee_id);
  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold">Balances</h2>
        <Select value={String(year)} onValueChange={(v) => setYear(Number(v))}>
          <SelectTrigger className="w-28" aria-label="Year"><SelectValue /></SelectTrigger>
          <SelectContent>{[now - 1, now, now + 1].map((y) => <SelectItem key={y} value={String(y)}>{y}</SelectItem>)}</SelectContent>
        </Select>
      </div>
      <BalanceCards year={year} />
      <Card>
        <CardHeader><CardTitle>My requests</CardTitle></CardHeader>
        <CardContent className="px-0 sm:px-0"><LeaveRequestTable query={requests} showEmployee={false} emptyText="You haven't requested any leave yet." /></CardContent>
      </Card>
    </div>
  );
}

function RequestsCard({ title, description, scope, decidable }: {
  title: string; description: string; scope: "team" | "all"; decidable: Set<string>;
}) {
  const { data: me } = useMe();
  const [status, setStatus] = useState<string | undefined>("pending");
  const [page, setPage] = useState(1);
  const query = useLeaveRequests({ status, page, page_size: 25 });
  // The backend already limits a line manager to their own and their reports' requests;
  // on the team tab hide the manager's own rows, which live under "My leave".
  const filtered = useMemo(() => {
    if (scope !== "team" || !query.data) return query;
    return { ...query, data: { ...query.data, items: query.data.items.filter((r) => r.employee.id !== me?.employee_id) } } as typeof query;
  }, [query, scope, me?.employee_id]);
  const pages = query.data ? Math.max(1, Math.ceil(query.data.total / 25)) : 1;

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div>
          <CardTitle>{title}</CardTitle>
          <CardDescription>{description}</CardDescription>
        </div>
        <Select value={status ?? "all"} onValueChange={(v) => { setStatus(v === "all" ? undefined : v); setPage(1); }}>
          <SelectTrigger className="w-36" aria-label="Status"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All statuses</SelectItem>
            {STATUSES.map((s) => <SelectItem key={s} value={s}>{humanize(s)}</SelectItem>)}
          </SelectContent>
        </Select>
      </CardHeader>
      <CardContent className="px-0">
        <LeaveRequestTable query={filtered} decidable={decidable}
                           emptyText={status ? `No ${status} requests.` : "No leave requests."} />
        {pages > 1 && (
          <div className="flex items-center justify-between border-t px-4 pt-3 text-sm">
            <span className="text-muted-foreground">Page {page} of {pages}</span>
            <div className="flex gap-2">
              <Button size="sm" variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button>
              <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</Button>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function AttendancePlanned({ compact = false }: { compact?: boolean }) {
  return (
    <Card className={compact ? "border-dashed" : undefined}>
      <CardContent className={cn("flex items-start gap-3", compact ? "py-4" : "py-6")}>
        <Clock className="text-muted-foreground mt-0.5 size-5 shrink-0" />
        <div>
          <p className="flex items-center gap-2 text-sm font-medium">Attendance tracking <Badge variant="muted">Planned</Badge></p>
          <p className="text-muted-foreground mt-1 text-xs">
            Clock-in records, absence tracking and attendance reports are not built yet. Leave above is live.
          </p>
        </div>
      </CardContent>
    </Card>
  );
}
