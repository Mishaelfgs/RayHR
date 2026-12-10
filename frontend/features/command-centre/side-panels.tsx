"use client";

import Link from "next/link";
import { Bot, CalendarClock, Cake, PartyPopper, Workflow } from "lucide-react";

import { EmptyState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDate } from "@/lib/utils";
import { useCapabilities } from "@/services/queries";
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

/** Agent activity and automation overview: shows real status from the capability registry. */
export function OperationsReadiness() {
  const { data } = useCapabilities();
  const mod = (k: string) => data?.modules.find((m) => m.key === k);
  const items = [
    { key: "agents", icon: Bot, title: "AI agent activity", metrics: ["Active agents", "Completed tasks", "Awaiting approval", "Failed tasks"], href: "/agents" },
    { key: "automation", icon: Workflow, title: "Automation overview", metrics: ["Active workflows", "Recent runs", "Scheduled tasks", "Failed runs"], href: "/automation" },
  ];
  return (
    <div className="grid gap-4 md:grid-cols-2">
      {items.map((it) => {
        const m = mod(it.key);
        return (
          <Card key={it.key}>
            <CardHeader>
              <div>
                <CardTitle>{it.title}</CardTitle>
                <CardDescription>{m?.detail ?? "Loading…"}</CardDescription>
              </div>
              {m && <Badge variant="muted">Phase {m.phase}</Badge>}
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-2 gap-2">
                {it.metrics.map((label) => (
                  <div key={label} className="rounded-lg border border-dashed px-3 py-2.5">
                    <p className="text-muted-foreground text-[11px]">{label}</p>
                    <p className="text-muted-foreground mt-1 text-sm">Not enabled</p>
                  </div>
                ))}
              </div>
              <p className="text-muted-foreground mt-3 flex items-center gap-1.5 text-xs">
                <it.icon className="size-3.5" />
                No {it.key === "agents" ? "agents" : "workflows"} run in this deployment yet, so there is nothing to report.{" "}
                <Link href={it.href} className="text-primary hover:underline">Learn more</Link>
              </p>
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}

