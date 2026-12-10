"use client";

import { ErrorState, PageHeader, RestrictedState } from "@/components/common/states";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { can } from "@/lib/permissions";
import { formatDate } from "@/lib/utils";
import { useDashboard, useMe } from "@/services/queries";

import { ActivityFeed } from "./activity-feed";
import { ApprovalCentre } from "./approval-centre";
import { DepartmentDistribution, HeadcountTrend, HiresExits } from "./charts";
import { CommandConsole } from "./command-console";
import { KpiTiles } from "./kpi-tiles";
import { OperationsReadiness, UpcomingEvents } from "./side-panels";

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

export function CommandCentre() {
  const { data: me } = useMe();
  const canAnalytics = can(me, "analytics.read");
  const dashboard = useDashboard(canAnalytics);
  const data = dashboard.data;

  if (!me) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-8 w-72" />
        <Skeleton className="h-40 rounded-xl" />
        <KpiTiles />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={`${greeting()}, ${me.full_name.split(" ")[0] ?? ""}`}
        description={
          <>
            Command Centre for <span className="text-foreground font-medium">{me.organisation.name}</span>
            {data && <> · figures as of {formatDate(data.as_of)}</>}
          </>
        }
      />

      <CommandConsole canUse={can(me, "agents.use")} />

      {!canAnalytics ? (
        <Card><RestrictedState permission="analytics.read" /></Card>
      ) : dashboard.isError ? (
        <Card><ErrorState message={dashboard.error.message} onRetry={() => dashboard.refetch()} /></Card>
      ) : (
        <>
          <section aria-label="Organisation overview"><KpiTiles data={data} /></section>
          <section aria-label="Workforce insights" className="grid gap-4 xl:grid-cols-5">
            <div className="xl:col-span-3"><HeadcountTrend data={data} /></div>
            <div className="xl:col-span-2"><DepartmentDistribution data={data} /></div>
          </section>
        </>
      )}

      <section className="grid gap-4 xl:grid-cols-5">
        <div className="xl:col-span-3"><ApprovalCentre canRead={can(me, "approvals.read")} /></div>
        <div className="xl:col-span-2"><ActivityFeed canRead={can(me, "audit.read")} /></div>
      </section>

      {canAnalytics && (
        <section className="grid gap-4 xl:grid-cols-5">
          <div className="xl:col-span-3"><HiresExits data={data} /></div>
          <div className="xl:col-span-2"><UpcomingEvents data={data} /></div>
        </section>
      )}

      <section aria-label="Agents and automation"><OperationsReadiness /></section>
    </div>
  );
}
