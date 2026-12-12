"use client";

import Link from "next/link";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { EyeOff } from "lucide-react";

import {
  ChartCard, ChartTooltip, MeterList, SERIES, SeriesLegend, StatTile, axis, monthFmt, monthYearFmt, toMonthDate,
} from "@/components/charts/chart-kit";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatDate, humanize } from "@/lib/utils";
import { GOAL_LABEL } from "@/features/performance/labels";
import { SOURCE_LABEL, STAGE_LABEL } from "@/features/recruitment/labels";
import type {
  Analytics, ApplicationStage, CandidateSource, GoalStatus, LeaveAnalytics, LearningAnalytics, PerformanceAnalytics,
  RecruitmentAnalytics,
} from "@/types/api";

// --- Shared pieces ---------------------------------------------------------------------------

type Row = { key: string; label: string; value: number; hint?: string };

const num = (n: number) => n.toLocaleString();

function periodMonths(an: Analytics): string[] {
  const [y, m] = an.period.start.split("-").map(Number);
  return Array.from({ length: an.period.months }, (_, i) => {
    const d = new Date(y, m - 1 + i, 1);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
  });
}

function Withheld({ title, reason }: { title: string; reason: string }) {
  return (
    <Card>
      <CardHeader><div><CardTitle>{title}</CardTitle></div></CardHeader>
      <CardContent className="text-muted-foreground flex items-start gap-2 pt-1 text-sm">
        <EyeOff className="mt-0.5 size-4 shrink-0" />
        <span>Not shown. {reason}</span>
      </CardContent>
    </Card>
  );
}

const smallGroup = (an: Analytics) =>
  `This selection has fewer than ${an.min_group} people, so a breakdown could single someone out.`;

function Nothing({ text }: { text: string }) {
  return <p className="text-muted-foreground py-12 text-center text-sm">{text}</p>;
}

/** Ranked or naturally ordered horizontal bars in one hue, the value printed at each bar's
 *  end (a zero prints too). Plain HTML so every row keeps its label and figure. */
function HBars({ rows, name, unit = "" }: { rows: Row[]; name: string; unit?: string }) {
  const max = Math.max(0, ...rows.map((r) => r.value));
  return (
    <ul className="space-y-2" aria-label={name}>
      {rows.map((r) => (
        <li key={r.key} className="grid grid-cols-[minmax(0,8rem)_1fr] items-center gap-3"
            title={`${r.hint ?? r.label}: ${r.value}${unit}`}>
          <span className="truncate text-right text-xs">{r.label}</span>
          <span className="flex min-w-0 items-center gap-1.5">
            {r.value > 0 && (
              <span aria-hidden className="bg-chart-1 h-[18px] shrink-0 rounded-r-[4px]"
                    style={{ width: `calc((100% - 3rem) * ${max > 0 ? r.value / max : 0})` }} />
            )}
            <span className="text-muted-foreground text-xs tabular-nums">{num(r.value)}{unit}</span>
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Columns for one series over months. */
function MonthColumns({ rows, name }: { rows: { month: string; value: number }[]; name: string }) {
  return (
    <div className="h-56">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows} margin={{ top: 4, right: 8, left: -24, bottom: 0 }} barCategoryGap="30%">
          <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
          <XAxis dataKey="month" {...axis} tickFormatter={(m) => monthFmt.format(toMonthDate(m))} interval="preserveStartEnd" />
          <YAxis {...axis} allowDecimals={false} />
          <Tooltip cursor={{ fill: "var(--muted)", opacity: 0.6 }} content={<ChartTooltip title={(m) => monthYearFmt.format(toMonthDate(m))} />} />
          <Bar dataKey="value" name={name} fill="var(--chart-1)" radius={[4, 4, 0, 0]} maxBarSize={20} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function SimpleTable({ head, rows }: { head: string[]; rows: (string | number)[][] }) {
  return (
    <Table>
      <TableHeader>
        <TableRow>{head.map((h, i) => <TableHead key={h} className={i ? "text-right" : undefined}>{h}</TableHead>)}</TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((r, n) => (
          <TableRow key={n}>
            {r.map((c, i) => <TableCell key={i} className={i ? "text-right tabular-nums" : undefined}>{c}</TableCell>)}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

// --- Workforce -------------------------------------------------------------------------------

export function WorkforceTab({ an }: { an: Analytics }) {
  const wf = an.workforce;
  const trend = wf.trend;
  const small = `Fewer than ${an.min_group} people`;
  return (
    <>
      <div className="grid gap-5 lg:grid-cols-2">
        <ChartCard title="Headcount" description="People employed at each month end (this month: today)"
                   table={<SimpleTable head={["Month", "Headcount"]} rows={trend.map((p) => [monthYearFmt.format(toMonthDate(p.month)), p.headcount])} />}>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={trend} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
                <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
                <XAxis dataKey="month" {...axis} tickFormatter={(m) => monthFmt.format(toMonthDate(m))} interval="preserveStartEnd" />
                <YAxis {...axis} allowDecimals={false} domain={[0, "auto"]} />
                <Tooltip cursor={{ stroke: "var(--muted-foreground)" }} content={<ChartTooltip title={(m) => monthYearFmt.format(toMonthDate(m))} />} />
                <Area type="monotone" dataKey="headcount" name="Headcount" stroke="var(--chart-1)" strokeWidth={2}
                      fill="var(--chart-1)" fillOpacity={0.1} dot={false} isAnimationActive={false}
                      activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--card)" }} />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </ChartCard>
        <ChartCard title="Hires and exits" description="Start and termination dates in each month"
                   table={<SimpleTable head={["Month", "Hires", "Exits"]} rows={trend.map((p) => [monthYearFmt.format(toMonthDate(p.month)), p.hires, p.exits])} />}>
          <SeriesLegend items={[{ label: "Hires", color: SERIES[0] }, { label: "Exits", color: SERIES[1] }]} />
          <div className="h-48">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={trend} margin={{ top: 4, right: 8, left: -24, bottom: 0 }} barGap={2} barCategoryGap="28%">
                <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
                <XAxis dataKey="month" {...axis} tickFormatter={(m) => monthFmt.format(toMonthDate(m))} interval="preserveStartEnd" />
                <YAxis {...axis} allowDecimals={false} />
                <Tooltip cursor={{ fill: "var(--muted)", opacity: 0.6 }} content={<ChartTooltip title={(m) => monthYearFmt.format(toMonthDate(m))} />} />
                <Bar dataKey="hires" name="Hires" fill={SERIES[0]} radius={[4, 4, 0, 0]} maxBarSize={12} isAnimationActive={false} />
                <Bar dataKey="exits" name="Exits" fill={SERIES[1]} radius={[4, 4, 0, 0]} maxBarSize={12} isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </ChartCard>
      </div>

      <Card>
        <CardHeader>
          <div>
            <CardTitle>By department</CardTitle>
            <CardDescription>Over the period, by people&apos;s current department. Turnover is exits divided by average month-end headcount.</CardDescription>
          </div>
        </CardHeader>
        <CardContent className="pt-1">
          {wf.departments.length === 0 ? <Nothing text="No one employed in this period." /> : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Department</TableHead><TableHead className="text-right">Headcount now</TableHead>
                  <TableHead className="text-right">Hires</TableHead><TableHead className="text-right">Exits</TableHead>
                  <TableHead className="text-right">Average headcount</TableHead><TableHead className="text-right">Turnover</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {wf.departments.map((d) => (
                  <TableRow key={d.department_id ?? "none"}>
                    <TableCell>{d.department}</TableCell>
                    <TableCell className="text-right tabular-nums">{d.headcount}</TableCell>
                    <TableCell className="text-right tabular-nums">{d.hires}</TableCell>
                    <TableCell className="text-right tabular-nums">{d.exits}</TableCell>
                    <TableCell className="text-right tabular-nums">{d.average_headcount}</TableCell>
                    <TableCell className="text-right tabular-nums">
                      {d.turnover_rate === null ? <span className="text-muted-foreground" title={small}>Not shown</span> : `${d.turnover_rate}%`}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <div className="grid gap-5 lg:grid-cols-2">
        {wf.tenure ? (
          <ChartCard title="Length of service" description="Current employees by time since their hire date"
                     table={<SimpleTable head={["Length of service", "People"]} rows={wf.tenure.map((t) => [t.label, t.count])} />}>
            <HBars name="People" rows={wf.tenure.map((t) => ({ key: t.label, label: t.label, value: t.count }))} />
          </ChartCard>
        ) : <Withheld title="Length of service" reason={smallGroup(an)} />}
        {wf.employment_types ? (
          <ChartCard title="Employment type" description="Current employees, largest first"
                     table={<SimpleTable head={["Employment type", "People"]} rows={wf.employment_types.map((t) => [humanize(t.label), t.count])} />}>
            <HBars name="People" rows={wf.employment_types.map((t) => ({ key: t.label, label: humanize(t.label), value: t.count }))} />
          </ChartCard>
        ) : <Withheld title="Employment type" reason={smallGroup(an)} />}
      </div>
    </>
  );
}

// --- Recruitment -----------------------------------------------------------------------------

export function RecruitmentTab({ r, months }: { r: RecruitmentAnalytics; months: number }) {
  const stage = (s: string) => STAGE_LABEL[s as ApplicationStage] ?? humanize(s);
  return (
    <>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatTile label="Applications" value={num(r.applications)} hint={`${r.in_progress} still in progress`} />
        <StatTile label="Hired" value={num(r.hires)} hint={`${r.rejected} rejected · ${r.withdrawn} withdrawn`} />
        <StatTile label="Median days to hire" value={r.median_days_to_hire ?? "—"}
                  hint={r.median_days_to_hire === null ? "No hires in this period"
                    : `${r.hires_timed} hires · previous period ${r.previous_median_days_to_hire ?? "none"}`} />
        <StatTile label="Open vacancies" value={num(r.open_vacancies)} hint={`${r.vacancies_open_over_60_days} open over 60 days`} />
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        <ChartCard title="Pipeline" description={`Applications made in the last ${months} months, by the furthest stage reached`}
                   table={<SimpleTable head={["Stage", "Reached", "Of the stage before"]}
                                       rows={r.funnel.map((f) => [stage(f.stage), f.reached, f.conversion === null ? "—" : `${f.conversion}%`])} />}>
          {r.applications === 0 ? <Nothing text="No applications in this period." /> : (
            <HBars name="Reached" rows={r.funnel.map((f) => ({
              key: f.stage, label: stage(f.stage), value: f.reached,
              hint: f.conversion === null ? stage(f.stage) : `${stage(f.stage)}: ${f.conversion}% of the stage before`,
            }))} />
          )}
        </ChartCard>
        <Card>
          <CardHeader>
            <div>
              <CardTitle>Where applicants came from</CardTitle>
              <CardDescription>Applications made in the period and how many were hired</CardDescription>
            </div>
          </CardHeader>
          <CardContent className="pt-1">
            {r.sources.length === 0 ? <Nothing text="No applications in this period." /> : (
              <SimpleTable head={["Source", "Applications", "Hired"]}
                           rows={r.sources.map((s) => [SOURCE_LABEL[s.source as CandidateSource] ?? humanize(s.source), s.applications, s.hires])} />
            )}
          </CardContent>
        </Card>
      </div>
      <Card>
        <CardHeader>
          <div>
            <CardTitle>Longest-open vacancies</CardTitle>
            <CardDescription>Open now, by days since they opened</CardDescription>
          </div>
        </CardHeader>
        <CardContent className="pt-1">
          {r.oldest_vacancies.length === 0 ? <Nothing text="No open vacancies." /> : (
            <Table>
              <TableHeader>
                <TableRow><TableHead>Vacancy</TableHead><TableHead>Department</TableHead>
                  <TableHead className="text-right">Days open</TableHead><TableHead className="text-right">Applications</TableHead></TableRow>
              </TableHeader>
              <TableBody>
                {r.oldest_vacancies.map((v) => (
                  <TableRow key={v.id}>
                    <TableCell><Link href={`/recruitment/vacancies/${v.id}`} className="font-medium underline-offset-2 hover:underline">{v.title}</Link></TableCell>
                    <TableCell className="text-muted-foreground">{v.department ?? "—"}</TableCell>
                    <TableCell className="text-right tabular-nums">{v.days_open}</TableCell>
                    <TableCell className="text-right tabular-nums">{v.applications}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </>
  );
}

// --- Leave -----------------------------------------------------------------------------------

const OTHER = "Other types";

export function LeaveTab({ lv, an }: { lv: LeaveAnalytics; an: Analytics }) {
  const perHead = (v: number | null) => (v === null ? "not shown" : `${v} per employee`);
  // Up to five types by days, the rest folded into one; colours follow the type's name
  // (alphabetical slot), not its rank.
  const types = [...(lv.by_type ?? [])];
  const top = types.slice(0, types.length > 6 ? 5 : 6).map((t) => t.leave_type).sort();
  const folded = types.length > top.length;
  const keys = folded ? [...top, OTHER] : top;
  const colour = (k: string) => (k === OTHER ? SERIES[5] : SERIES[top.indexOf(k)]);
  const monthsList = periodMonths(an);
  const stacked = monthsList.map((m) => {
    const row: Record<string, string | number> = { month: m };
    for (const k of keys) row[k] = 0;
    for (const x of lv.by_month ?? []) {
      if (x.month !== m) continue;
      const k = top.includes(x.leave_type) ? x.leave_type : OTHER;
      row[k] = Math.round(((row[k] as number) + x.days) * 10) / 10;
    }
    return row;
  });
  const shown = lv.departments.filter((d) => !d.suppressed && d.days_per_employee !== null);
  const hidden = lv.departments.filter((d) => d.suppressed);

  return (
    <>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatTile label="Leave days taken" value={num(lv.days)} hint={`${lv.requests} requests · ${perHead(lv.days_per_employee)}`} />
        <StatTile label="Previous period" value={num(lv.previous_days)} hint={perHead(lv.previous_days_per_employee)} />
        <StatTile label="Awaiting a decision" value={num(lv.pending_requests)} hint="Pending requests" />
        <StatTile label="Next 30 days" value={num(lv.upcoming_days)} hint={`${lv.upcoming_requests} approved requests starting`} />
      </div>
      {lv.suppressed ? (
        <Withheld title="Leave by type" reason={smallGroup(an)} />
      ) : (
        <ChartCard title="Leave by month" description="Approved leave days, counted in the month the leave starts"
                   table={<SimpleTable head={["Month", "Leave type", "Days"]}
                                       rows={(lv.by_month ?? []).map((x) => [monthYearFmt.format(toMonthDate(x.month)), x.leave_type, x.days])} />}
                   footer={lv.by_type && lv.by_type.length > 0 && (
                     <>Totals: {lv.by_type.map((t) => `${t.leave_type} ${t.days} days (${t.requests})`).join(" · ")}</>
                   )}>
          {keys.length === 0 ? <Nothing text="No approved leave started in this period." /> : (
            <>
              <SeriesLegend items={keys.map((k) => ({ label: k, color: colour(k) }))} />
              <div className="h-56">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={stacked} margin={{ top: 4, right: 8, left: -24, bottom: 0 }} barCategoryGap="30%">
                    <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
                    <XAxis dataKey="month" {...axis} tickFormatter={(m) => monthFmt.format(toMonthDate(m))} interval="preserveStartEnd" />
                    <YAxis {...axis} />
                    <Tooltip cursor={{ fill: "var(--muted)", opacity: 0.6 }} content={<ChartTooltip title={(m) => monthYearFmt.format(toMonthDate(m))} />} />
                    {keys.map((k, i) => (
                      <Bar key={k} dataKey={k} name={k} stackId="leave" fill={colour(k)} stroke="var(--card)" strokeWidth={2}
                           radius={i === keys.length - 1 ? [4, 4, 0, 0] : 0} maxBarSize={22} isAnimationActive={false} />
                    ))}
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </>
          )}
        </ChartCard>
      )}
      <ChartCard title="Leave per employee by department" description="Approved leave days divided by average month-end headcount"
                 table={<SimpleTable head={["Department", "Days", "Per employee"]}
                                     rows={lv.departments.map((d) => [d.department, d.days ?? "Not shown", d.days_per_employee ?? "Not shown"])} />}
                 footer={hidden.length > 0 && <>Not shown for departments under {an.min_group} people: {hidden.map((d) => d.department).join(", ")}.</>}>
        {shown.length === 0 ? <Nothing text="No department is large enough to show." /> : (
          <HBars name="Days per employee" rows={shown.map((d) => ({ key: d.department_id ?? "none", label: d.department, value: d.days_per_employee ?? 0 }))} />
        )}
      </ChartCard>
    </>
  );
}

// --- Performance -----------------------------------------------------------------------------

export function PerformanceTab({ pf, an }: { pf: PerformanceAnalytics; an: Analytics }) {
  return (
    <>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatTile label="Ratings recorded" value={num(pf.ratings_recorded)} hint="Manager ratings submitted in the period" />
        <StatTile label="Average rating" value={pf.average_rating ?? "—"}
                  hint={pf.average_rating === null ? `Not shown under ${an.min_group} ratings` : "Out of 5"} />
        <StatTile label="Goals due" value={num(pf.goals_due)} hint="Due within the period" />
        <StatTile label="Overdue goals" value={num(pf.overdue_goals)} hint="Open goals past their due date" />
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        {pf.rating_distribution ? (
          <ChartCard title="Ratings" description="Manager ratings (1 to 5) submitted in the period"
                     table={<SimpleTable head={["Rating", "Reviews"]} rows={pf.rating_distribution.map((r) => [r.rating, r.count])} />}>
            <div className="h-52">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={pf.rating_distribution} margin={{ top: 16, right: 8, left: -24, bottom: 0 }} barCategoryGap="30%">
                  <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
                  <XAxis dataKey="rating" {...axis} />
                  <YAxis {...axis} allowDecimals={false} />
                  <Tooltip cursor={{ fill: "var(--muted)", opacity: 0.6 }} content={<ChartTooltip title={(l) => `Rating ${l}`} />} />
                  <Bar dataKey="count" name="Reviews" fill="var(--chart-1)" radius={[4, 4, 0, 0]} maxBarSize={24} isAnimationActive={false}>
                    <LabelList dataKey="count" position="top" fill="var(--muted-foreground)" fontSize={11} />
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </ChartCard>
        ) : pf.ratings_recorded === 0 ? (
          <Card>
            <CardHeader><div><CardTitle>Ratings</CardTitle><CardDescription>Manager ratings (1 to 5) submitted in the period</CardDescription></div></CardHeader>
            <CardContent className="pt-1"><Nothing text="No manager ratings were submitted in this period." /></CardContent>
          </Card>
        ) : (
          <Withheld title="Ratings" reason={`${pf.ratings_recorded} ${pf.ratings_recorded === 1 ? "rating was" : "ratings were"} recorded in this selection; distributions of fewer than ${an.min_group} aren't shown, so no one's rating can be inferred.`} />
        )}
        <Card>
          <CardHeader>
            <div>
              <CardTitle>Review cycles</CardTitle>
              <CardDescription>Reviews with a manager rating, for cycles running in the period</CardDescription>
            </div>
          </CardHeader>
          <CardContent className="pt-1">
            {pf.cycles.length === 0 ? <Nothing text="No review cycles in this period." /> : (
              <MeterList rows={pf.cycles.map((c) => ({
                key: c.id, label: c.name, value: c.completion_rate,
                figure: <>{c.completed} of {c.reviews}{c.manager_review_due ? ` · due ${formatDate(c.manager_review_due, true)}` : ""}</>,
              }))} withheldNote="No reviews yet" />
            )}
          </CardContent>
        </Card>
      </div>
      <ChartCard title="Goals due in the period" description="By their current status"
                 table={<SimpleTable head={["Status", "Goals"]} rows={pf.goals_by_status.map((g) => [GOAL_LABEL[g.label as GoalStatus] ?? humanize(g.label), g.count])} />}>
        {pf.goals_due === 0 ? <Nothing text="No goals fall due in this period." /> : (
          <HBars name="Goals" rows={pf.goals_by_status.map((g) => ({ key: g.label, label: GOAL_LABEL[g.label as GoalStatus] ?? humanize(g.label), value: g.count }))} />
        )}
      </ChartCard>
    </>
  );
}

// --- Learning --------------------------------------------------------------------------------

export function LearningTab({ lr, an }: { lr: LearningAnalytics; an: Analytics }) {
  return (
    <>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatTile label="Mandatory training met" value={lr.compliance_rate === null ? "—" : `${lr.compliance_rate}%`}
                  hint={`${lr.mandatory_compliant} of ${lr.mandatory_required} requirements`} />
        <StatTile label="Overdue" value={num(lr.overdue)} hint="Assignments past their due date" />
        <StatTile label="Expiring soon" value={num(lr.expiring_soon)} hint="Certifications in the next 60 days" />
        <StatTile label="Completions" value={num(lr.completions)} hint="Courses completed in the period" />
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <div>
              <CardTitle>Mandatory training by department</CardTitle>
              <CardDescription>Requirements met: complete and not expired, for current employees</CardDescription>
            </div>
          </CardHeader>
          <CardContent className="pt-1">
            {lr.departments.length === 0 ? <Nothing text="No mandatory training assigned." /> : (
              <MeterList withheldNote={`Not shown under ${an.min_group} requirements`}
                         rows={lr.departments.map((d) => ({
                           key: d.department_id ?? "none", label: d.department, value: d.compliance_rate, withheld: d.suppressed,
                           figure: `${d.compliant} of ${d.required}`,
                         }))} />
            )}
          </CardContent>
        </Card>
        <ChartCard title="Completions by month" description="Courses recorded as complete"
                   table={<SimpleTable head={["Month", "Completions"]} rows={lr.completions_by_month.map((m) => [monthYearFmt.format(toMonthDate(m.month)), m.completions])} />}>
          {lr.completions === 0 ? <Nothing text="No completions in this period." /> : (
            <MonthColumns name="Completions" rows={lr.completions_by_month.map((m) => ({ month: m.month, value: m.completions }))} />
          )}
        </ChartCard>
      </div>
    </>
  );
}
