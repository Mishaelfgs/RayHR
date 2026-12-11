"use client";

import { CalendarDays } from "lucide-react";

import { EmptyState, ErrorState } from "@/components/common/states";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDays } from "@/lib/utils";
import { useLeaveBalances } from "@/services/queries";
import type { LeaveBalance } from "@/types/api";

/** Balances come straight from the backend's deterministic calculation; nothing is computed here. */
export function BalanceCards({ employeeId, year }: { employeeId?: string; year: number }) {
  const q = useLeaveBalances(employeeId, year);
  if (q.isLoading) return <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-32 rounded-xl" />)}</div>;
  if (q.isError) return <Card><ErrorState message={q.error.message} onRetry={() => q.refetch()} /></Card>;
  if (!q.data?.length) return <Card><EmptyState icon={CalendarDays} title="No leave types configured" description="HR needs to set up leave types before balances can be shown." /></Card>;
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {q.data.map((b) => <BalanceCard key={b.leave_type.id} b={b} />)}
    </div>
  );
}

function BalanceCard({ b }: { b: LeaveBalance }) {
  const colour = b.leave_type.colour ?? "var(--chart-1)";
  if (!b.tracks_balance) {
    return (
      <Card className="p-4">
        <p className="flex items-center gap-2 text-sm font-medium">
          <span className="size-2.5 rounded-full" style={{ background: colour }} aria-hidden />{b.leave_type.name}
        </p>
        <p className="mt-3 text-2xl font-semibold tabular-nums">{formatDays(b.taken)}</p>
        <p className="text-muted-foreground text-xs">taken in {b.year}{b.pending ? ` · ${formatDays(b.pending)} pending` : ""}</p>
        <p className="text-muted-foreground mt-3 text-xs">No fixed allowance; recorded for reporting.</p>
      </Card>
    );
  }
  const monthly = b.accrual === "monthly";
  const total = (b.accrued ?? b.entitlement ?? 0) + b.adjustments;
  const pct = (n: number) => (total > 0 ? Math.min(100, (n / total) * 100) : 0);
  return (
    <Card className="p-4">
      <p className="flex items-center gap-2 text-sm font-medium">
        <span className="size-2.5 rounded-full" style={{ background: colour }} aria-hidden />{b.leave_type.name}
      </p>
      <p className="mt-3 text-2xl font-semibold tabular-nums">{formatDays(b.available)}</p>
      <p className="text-muted-foreground text-xs">available of {formatDays(total)} {monthly ? "accrued so far" : "in"} {monthly ? `in ${b.year}` : b.year}</p>
      {/* Stacked meter: taken, then pending, remainder is available. */}
      <div className="bg-muted mt-3 flex h-2 overflow-hidden rounded-full" role="img"
           aria-label={`${b.taken} taken, ${b.pending} pending, ${b.available} available of ${total}`}>
        <span style={{ width: `${pct(b.taken)}%`, background: colour }} />
        <span style={{ width: `${pct(b.pending)}%`, background: colour, opacity: 0.4 }} />
      </div>
      <dl className="text-muted-foreground mt-2 grid grid-cols-3 gap-1 text-[11px]">
        <div><dt>Taken</dt><dd className="text-foreground tabular-nums">{b.taken}</dd></div>
        <div><dt>Pending</dt><dd className="text-foreground tabular-nums">{b.pending}</dd></div>
        <div><dt>Adjusted</dt><dd className="text-foreground tabular-nums">{b.adjustments > 0 ? "+" : ""}{b.adjustments}</dd></div>
      </dl>
      {b.entitlement !== null && (
        <p className="text-muted-foreground mt-2 text-[11px]">
          {monthly
            ? <>Builds up monthly: {b.accrued} of {b.entitlement} for the year, counted to the end of this month (pro-rated to employment dates)</>
            : <>Entitlement {b.entitlement} (pro-rated to employment dates)</>}
        </p>
      )}
    </Card>
  );
}
