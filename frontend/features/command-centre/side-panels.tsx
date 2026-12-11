"use client";

import Link from "next/link";
import { Bot, CalendarClock, Cake, Mail, PartyPopper, Workflow } from "lucide-react";

import { EmptyState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDate } from "@/lib/utils";
import { can } from "@/lib/permissions";
import { LEVEL_LABEL } from "@/features/agents/parts";
import { useAgentStatus, useAgentSummary, useAutomationSummary, useMe } from "@/services/queries";
import type { DashboardSummary } from "@/types/api";

export function UpcomingEvents({ data }: { data?: DashboardSummary }) {
  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>Upcoming events</CardTitle>
          <CardDescription>Start dates and work anniversaries, next 30 days</CardDescription>
        </div>
        <CalendarClock className="text-muted-foreground size-4" />
      </CardHeader>
      <div className="mt-3">
        {!data ? (
          <div className="space-y-2 px-5 pb-5">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-10" />)}</div>
        ) : data.upcoming_events.length === 0 ? (
          <EmptyState icon={CalendarClock} title="Nothing in the next 30 days" />
        ) : (
          <ul className="divide-y border-t">
            {data.upcoming_events.map((ev) => (
              <li key={`${ev.kind}-${ev.employee_id}`}>
                <Link href={`/people/${ev.employee_id}`} className="hover:bg-muted/40 flex items-center gap-3 px-5 py-2.5">
                  <span className="bg-muted flex w-11 shrink-0 flex-col items-center rounded-md py-1 leading-none">
                    <span className="text-muted-foreground text-[10px] uppercase">{formatDate(ev.date, true).split(" ")[1]}</span>
                    <span className="mt-0.5 text-sm font-semibold">{new Date(ev.date).getDate()}</span>
                  </span>
                  <div className="min-w-0 flex-1 text-sm">
                    <p className="truncate font-medium">{ev.employee_name}</p>
                    <p className="text-muted-foreground truncate text-xs">{ev.detail}</p>
                  </div>
                  {ev.kind === "start_date" ? (
                    <Badge variant="default"><PartyPopper /> New starter</Badge>
                  ) : (
                    <Badge variant="secondary"><Cake /> Anniversary</Badge>
                  )}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

/** Assistant activity and the live automation overview. */
export function OperationsReadiness() {
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <AgentActivity />
      <AutomationOverview />
    </div>
  );
}

function AgentActivity() {
  const { data: me } = useMe();
  const manage = can(me, "agents.manage");
  const { data: status } = useAgentStatus();
  const { data: s, isLoading } = useAgentSummary(manage);
  const tiles = manage && s ? [
    { label: "Requests in 7 days", value: s.runs_7d },
    { label: "People using it", value: s.people_7d },
    { label: "Changes made", value: s.actions_executed_7d },
    { label: "Failed or blocked", value: s.failed_7d },
  ] : null;
  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>AI assistant</CardTitle>
          <CardDescription>
            {!status ? "Loading…" : !status.configured ? "Not set up: the server has no AI provider key." : !status.enabled
              ? "Switched off for your organisation." : `Working at the ${LEVEL_LABEL[status.level]} level for you.`}
          </CardDescription>
        </div>
        <Bot className="text-muted-foreground size-5" />
      </CardHeader>
      <CardContent>
        {manage && isLoading && <Skeleton className="h-24" />}
        {tiles && (
          <div className="grid grid-cols-2 gap-2">
            {tiles.map((t) => (
              <div key={t.label} className="rounded-lg border px-3 py-2.5">
                <p className="text-muted-foreground text-[11px]">{t.label}</p>
                <p className="mt-1 text-lg font-semibold tabular-nums">{t.value}</p>
              </div>
            ))}
          </div>
        )}
        {!manage && status && (
          <p className="text-muted-foreground text-sm">
            {status.configured && status.enabled
              ? `${Math.max(status.daily_run_limit - status.runs_today, 0)} of ${status.daily_run_limit} requests left today.`
              : "Nothing to report."}
          </p>
        )}
        <Link href={manage ? "/agents?tab=oversight" : "/agents"} className="text-primary mt-3 inline-block text-xs hover:underline">
          {manage ? "Open oversight" : "Open the assistant"}
        </Link>
      </CardContent>
    </Card>
  );
}

function AutomationOverview() {
  const { data: me } = useMe();
  const allowed = can(me, "workflows.read") || can(me, "workflows.manage");
  const { data: s, isLoading } = useAutomationSummary(allowed);
  const tiles = s ? [
    { label: "Workflows switched on", value: s.active_workflows },
    { label: "Runs in the last 7 days", value: s.runs_7d },
    { label: "Waiting for a person or timer", value: s.waiting },
    { label: "Failed in the last 7 days", value: s.failed_7d, warn: s.failed_7d > 0 },
  ] : [];
  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>Automation overview</CardTitle>
          <CardDescription>Workflow runs from the Automation Studio.</CardDescription>
        </div>
      </CardHeader>
      <CardContent>
        {!allowed ? (
          <p className="text-muted-foreground flex items-center gap-1.5 text-sm">
            <Workflow className="size-4" /> Automation figures are shown to HR.
          </p>
        ) : isLoading || !s ? <Skeleton className="h-32" /> : (
          <>
            <div className="grid grid-cols-2 gap-2">
              {tiles.map((t) => (
                <div key={t.label} className="rounded-lg border px-3 py-2.5">
                  <p className="text-muted-foreground text-[11px]">{t.label}</p>
                  <p className={"mt-1 text-lg font-semibold tabular-nums" + (t.warn ? " text-destructive" : "")}>{t.value}</p>
                </div>
              ))}
            </div>
            <p className="text-muted-foreground mt-3 flex items-center gap-1.5 text-xs">
              <Workflow className="size-3.5" />
              {s.stalled ? `${s.stalled} due run(s) are waiting for the automation worker to start.`
                : s.next_scheduled_at ? `Next scheduled run ${formatDate(s.next_scheduled_at)}.` : "No scheduled workflows."}{" "}
              <Link href="/automation" className="text-primary hover:underline">Open the Studio</Link>
            </p>
            {!!s.jobs_failed && (
              <p className="text-destructive mt-1.5 flex items-center gap-1.5 text-xs">
                <CalendarClock className="size-3.5" />
                {s.jobs_failed} scheduled job run{s.jobs_failed === 1 ? "" : "s"} failed.
                <Link href="/automation?tab=jobs" className="text-primary hover:underline">Review</Link>
              </p>
            )}
            <p className="text-muted-foreground mt-1.5 flex items-center gap-1.5 text-xs">
              <Mail className="size-3.5" />
              {s.email_mode === "not_configured" ? "Email delivery isn't set up: notifications stay in RayHR."
                : `${s.emails_sent_7d} email${s.emails_sent_7d === 1 ? "" : "s"} ${s.email_mode === "log" ? "logged (development, not sent)" : "sent"} in 7 days`
                  + (s.emails_failed_7d ? `, ${s.emails_failed_7d} failed.` : ".")}
              {!!s.emails_failed_7d && <Link href="/automation?tab=email" className="text-primary hover:underline">Review</Link>}
            </p>
          </>
        )}
      </CardContent>
    </Card>
  );
}
