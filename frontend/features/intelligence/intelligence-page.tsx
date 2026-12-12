"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { AlertOctagon, AlertTriangle, ChevronRight, Info, ShieldCheck } from "lucide-react";

import { StatTile } from "@/components/charts/chart-kit";
import { EmptyState, ErrorState, PageHeader, RestrictedState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { can } from "@/lib/permissions";
import { cn, formatDate } from "@/lib/utils";
import { useAnalytics, useDepartments, useMe, type AnalyticsView } from "@/services/queries";
import type { Analytics, AnalyticsSection, Insight, InsightSeverity } from "@/types/api";
import { BriefingPanel } from "./briefing";
import { LearningTab, LeaveTab, PerformanceTab, RecruitmentTab, WorkforceTab } from "./sections";

const PERIODS = [3, 6, 12, 24];
type Tab = "overview" | AnalyticsSection;
const TAB_LABEL: Record<Tab, string> = {
  overview: "Overview", workforce: "Workforce", recruitment: "Recruitment", leave: "Leave",
  performance: "Performance", learning: "Learning",
};
export const SECTION_LABEL: Record<AnalyticsSection, string> = {
  workforce: "Workforce", recruitment: "Recruitment", leave: "Leave", performance: "Performance", learning: "Learning",
};

const ALL = "all";

export function IntelligencePage() {
  const { data: me, isLoading } = useMe();
  const allowed = can(me, "analytics.read");
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();

  const monthsParam = Number(params.get("months"));
  const months = PERIODS.includes(monthsParam) ? monthsParam : 12;
  const department = params.get("department") || undefined;
  const view: AnalyticsView = department ? { months, department_id: department } : { months };
  const q = useAnalytics(view, allowed);
  const departments = useDepartments();

  const set = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(patch)) {
      if (v === null) next.delete(k); else next.set(k, v);
    }
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  };

  if (isLoading || !me) return <Skeleton className="h-96 rounded-xl" />;
  if (!allowed) return <Card><RestrictedState permission="analytics.read" /></Card>;

  const an = q.data;
  const tabs: Tab[] = ["overview", ...(an?.sections ?? ["workforce"])];
  const requested = params.get("tab") as Tab | null;
  const tab: Tab = requested && tabs.includes(requested) ? requested : "overview";

  return (
    <div className="space-y-5">
      <PageHeader
        title="Workforce Intelligence"
        description="Figures worked out from RayHR's records. Insights come from fixed rules and show the figures behind them."
      />

      {/* One filter row scopes every figure on the page. */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <Select value={String(months)} onValueChange={(v) => set({ months: v })}>
          <SelectTrigger className="w-full sm:w-44" aria-label="Period"><SelectValue /></SelectTrigger>
          <SelectContent>
            {PERIODS.map((p) => <SelectItem key={p} value={String(p)}>Last {p} months</SelectItem>)}
          </SelectContent>
        </Select>
        {departments.data && departments.data.length > 0 && (
          <Select value={department ?? ALL} onValueChange={(v) => set({ department: v === ALL ? null : v })}>
            <SelectTrigger className="w-full sm:w-56" aria-label="Department"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL}>All departments</SelectItem>
              {departments.data.map((d) => <SelectItem key={d.id} value={d.id}>{d.name}</SelectItem>)}
            </SelectContent>
          </Select>
        )}
        {an && (
          <p className="text-muted-foreground text-xs sm:ml-auto sm:text-right">
            {formatDate(an.period.start)} to {formatDate(an.period.end)}
            <span className="hidden sm:inline"><br /></span><span className="sm:hidden"> · </span>
            compared with {formatDate(an.period.previous_start)} to {formatDate(an.period.previous_end)}
          </p>
        )}
      </div>

      {q.isError ? (
        <ErrorState message={q.error.message} onRetry={() => q.refetch()} />
      ) : !an ? (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            {Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-[104px] rounded-xl" />)}
          </div>
          <Skeleton className="h-80 rounded-xl" />
        </div>
      ) : (
        <>
          <div className="border-b" role="tablist">
            <div className="-mb-px flex gap-1 overflow-x-auto">
              {tabs.map((t) => (
                <button key={t} role="tab" aria-selected={tab === t} onClick={() => set({ tab: t === "overview" ? null : t })}
                        className={cn("border-b-2 px-3 py-2 text-sm whitespace-nowrap transition-colors",
                          tab === t ? "border-primary text-foreground font-medium" : "text-muted-foreground hover:text-foreground border-transparent")}>
                  {TAB_LABEL[t]}
                </button>
              ))}
            </div>
          </div>
          {/* Hold the previous figures, dimmed, while a new view loads: no layout jump. */}
          <div className={cn("space-y-5 transition-opacity", q.isPlaceholderData && "opacity-60")} aria-busy={q.isFetching}>
            {tab === "overview" && <Overview an={an} view={view} onOpen={(s) => set({ tab: s })} />}
            {tab === "workforce" && <WorkforceTab an={an} />}
            {tab === "recruitment" && an.recruitment && <RecruitmentTab r={an.recruitment} months={an.period.months} />}
            {tab === "leave" && an.leave && <LeaveTab lv={an.leave} an={an} />}
            {tab === "performance" && an.performance && <PerformanceTab pf={an.performance} an={an} />}
            {tab === "learning" && an.learning && <LearningTab lr={an.learning} an={an} />}
            <MethodNote an={an} />
          </div>
        </>
      )}
    </div>
  );
}

// --- Overview --------------------------------------------------------------------------------

function signed(n: number) {
  return n > 0 ? `+${n}` : String(n);
}

function Overview({ an, view, onOpen }: { an: Analytics; view: AnalyticsView; onOpen: (s: AnalyticsSection) => void }) {
  const w = an.workforce.summary;
  const small = `Not shown: fewer than ${an.min_group} people`;
  return (
    <>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatTile label="Headcount" value={w.headcount.toLocaleString()}
                  hint={`${signed(w.net_change)} since ${formatDate(an.period.start, true)} (${w.headcount_at_start})`} />
        <StatTile label="Turnover" value={w.turnover_rate === null ? "—" : `${w.turnover_rate}%`}
                  hint={w.turnover_rate === null ? small
                    : `Previous period ${w.previous_turnover_rate === null ? "not shown" : `${w.previous_turnover_rate}%`}`} />
        <StatTile label="Hires" value={w.hires.toLocaleString()} hint={`Previous period ${w.previous_hires}`} />
        <StatTile label="Exits" value={w.exits.toLocaleString()}
                  hint={`${w.first_year_exits} in their first year · previous period ${w.previous_exits}`} />
      </div>
      <div className="grid gap-5 xl:grid-cols-5">
        <InsightList insights={an.insights} onOpen={onOpen} className="xl:col-span-3" />
        <BriefingPanel view={view} className="xl:col-span-2 xl:self-start" />
      </div>
    </>
  );
}

export const SEVERITY: Record<InsightSeverity, { label: string; variant: "destructive" | "warning" | "muted"; icon: typeof Info }> = {
  concern: { label: "Concern", variant: "destructive", icon: AlertOctagon },
  watch: { label: "Watch", variant: "warning", icon: AlertTriangle },
  info: { label: "Note", variant: "muted", icon: Info },
};

function InsightList({ insights, onOpen, className }: {
  insights: Insight[]; onOpen: (s: AnalyticsSection) => void; className?: string;
}) {
  return (
    <Card className={className}>
      <CardHeader>
        <div>
          <CardTitle>Insights</CardTitle>
          <CardDescription>Raised by fixed rules with stated thresholds, never by AI. Each shows the figures it rests on.</CardDescription>
        </div>
      </CardHeader>
      <CardContent className="pt-3">
        {insights.length === 0 ? (
          <EmptyState icon={ShieldCheck} title="Nothing flagged for this view"
                      description="None of the rules' thresholds was met by the figures you can see for this period and department." />
        ) : (
          <ul className="divide-y">
            {insights.map((i) => <InsightRow key={i.ref} i={i} onOpen={onOpen} />)}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

export function RefChip({ r, className }: { r: string; className?: string }) {
  return <span className={cn("bg-muted text-muted-foreground rounded px-1.5 py-0.5 font-mono text-[11px]", className)}>{r}</span>;
}

function InsightRow({ i, onOpen }: { i: Insight; onOpen: (s: AnalyticsSection) => void }) {
  const sev = SEVERITY[i.severity];
  return (
    <li className="py-3 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant={sev.variant}><sev.icon /> {sev.label}</Badge>
        <RefChip r={i.ref} />
        <button type="button" onClick={() => onOpen(i.section)}
                className="text-muted-foreground hover:text-foreground flex items-center text-xs underline-offset-2 hover:underline">
          {SECTION_LABEL[i.section]} <ChevronRight className="size-3" />
        </button>
      </div>
      <p className="mt-1.5 text-sm font-medium">{i.title}</p>
      <p className="text-muted-foreground mt-0.5 text-sm">{i.detail}</p>
      <dl className="mt-2 flex flex-wrap gap-1.5">
        {i.evidence.map((e) => (
          <div key={e.label} className="bg-muted/60 rounded-md px-2 py-1 text-xs">
            <dt className="text-muted-foreground inline">{e.label}: </dt>
            <dd className="inline font-medium tabular-nums">
              {typeof e.value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(e.value) ? formatDate(e.value) : e.value}
              {e.unit === "%" ? "%" : e.unit ? ` ${e.unit}` : ""}
            </dd>
          </div>
        ))}
      </dl>
      <details className="mt-2 text-xs">
        <summary className="text-muted-foreground hover:text-foreground cursor-pointer select-none">How it&apos;s worked out</summary>
        <p className="text-muted-foreground mt-1">{i.basis}</p>
      </details>
    </li>
  );
}

function MethodNote({ an }: { an: Analytics }) {
  return (
    <p className="text-muted-foreground flex gap-2 text-xs">
      <Info className="mt-0.5 size-3.5 shrink-0" />
      <span>
        Every figure is computed from RayHR&apos;s records as of {formatDate(an.as_of)}. Rates and breakdowns for groups of fewer
        than {an.min_group} people aren&apos;t shown, so no one can be singled out. People are counted in their current
        department. Turnover is exits divided by the average month-end headcount.
      </span>
    </p>
  );
}
