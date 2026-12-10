"use client";

import { useState } from "react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { BarChart3, Table2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { DashboardSummary } from "@/types/api";

const monthFmt = new Intl.DateTimeFormat("en-GB", { month: "short" });
const monthYearFmt = new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric" });
const toDate = (ym: string) => new Date(`${ym}-01T00:00:00`);

const axis = { stroke: "var(--muted-foreground)", fontSize: 11, tickLine: false, axisLine: false } as const;

function ChartTooltip({ active, payload, label, title }: {
  active?: boolean; payload?: { name: string; value: number; color: string }[]; label?: string; title?: (l: string) => string;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-popover text-popover-foreground rounded-lg border px-3 py-2 text-xs shadow-lg">
      <p className="mb-1 font-medium">{title ? title(String(label)) : label}</p>
      {payload.map((p) => (
        <p key={p.name} className="flex items-center gap-2">
          <span className="size-2 rounded-full" style={{ background: p.color }} />
          <span className="text-muted-foreground">{p.name}</span>
          <span className="ml-auto pl-3 font-medium tabular-nums">{p.value}</span>
        </p>
      ))}
    </div>
  );
}

function ChartCard({
  title, description, table, children, className,
}: { title: string; description: string; table: React.ReactNode; children: React.ReactNode; className?: string }) {
  const [asTable, setAsTable] = useState(false);
  return (
    <Card className={className}>
      <CardHeader>
        <div>
          <CardTitle>{title}</CardTitle>
          <CardDescription>{description}</CardDescription>
        </div>
        <Button variant="ghost" size="icon-sm" onClick={() => setAsTable((t) => !t)}
                aria-label={asTable ? "Show chart" : "Show as table"} title={asTable ? "Show chart" : "Show as table"}>
          {asTable ? <BarChart3 /> : <Table2 />}
        </Button>
      </CardHeader>
      <CardContent className="pt-3">{asTable ? <div className="max-h-64 overflow-y-auto">{table}</div> : children}</CardContent>
    </Card>
  );
}

export function HeadcountTrend({ data }: { data?: DashboardSummary }) {
  if (!data) return <Skeleton className="h-[340px] rounded-xl" />;
  const rows = data.headcount_trend;
  return (
    <ChartCard
      title="Headcount, last 12 months"
      description="Employees on payroll at each month end (current month: today)"
      table={
        <Table>
          <TableHeader><TableRow><TableHead>Month</TableHead><TableHead className="text-right">Headcount</TableHead><TableHead className="text-right">Hires</TableHead><TableHead className="text-right">Exits</TableHead></TableRow></TableHeader>
          <TableBody>
            {rows.map((r) => (
              <TableRow key={r.month}><TableCell>{monthYearFmt.format(toDate(r.month))}</TableCell><TableCell className="text-right tabular-nums">{r.headcount}</TableCell><TableCell className="text-right tabular-nums">{r.hires}</TableCell><TableCell className="text-right tabular-nums">{r.exits}</TableCell></TableRow>
            ))}
          </TableBody>
        </Table>
      }
    >
      <div className="h-64">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={rows} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
            <defs>
              <linearGradient id="hc-fill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="var(--chart-1)" stopOpacity={0.18} />
                <stop offset="100%" stopColor="var(--chart-1)" stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
            <XAxis dataKey="month" {...axis} tickFormatter={(m) => monthFmt.format(toDate(m))} />
            <YAxis {...axis} allowDecimals={false} domain={["dataMin - 2", "dataMax + 2"]} />
            <Tooltip cursor={{ stroke: "var(--muted-foreground)", strokeDasharray: "3 3" }}
                     content={<ChartTooltip title={(m) => monthYearFmt.format(toDate(m))} />} />
            <Area type="monotone" dataKey="headcount" name="Headcount" stroke="var(--chart-1)" strokeWidth={2}
                  fill="url(#hc-fill)" dot={false} activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--card)" }} />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </ChartCard>
  );
}

export function HiresExits({ data }: { data?: DashboardSummary }) {
  if (!data) return <Skeleton className="h-[340px] rounded-xl" />;
  const rows = data.headcount_trend;
  return (
    <ChartCard
      title="Hires and exits by month"
      description="Start dates and termination dates within each month"
      table={
        <Table>
          <TableHeader><TableRow><TableHead>Month</TableHead><TableHead className="text-right">Hires</TableHead><TableHead className="text-right">Exits</TableHead></TableRow></TableHeader>
          <TableBody>{rows.map((r) => (<TableRow key={r.month}><TableCell>{monthYearFmt.format(toDate(r.month))}</TableCell><TableCell className="text-right tabular-nums">{r.hires}</TableCell><TableCell className="text-right tabular-nums">{r.exits}</TableCell></TableRow>))}</TableBody>
        </Table>
      }
    >
      <div className="mb-2 flex gap-4 text-xs" aria-hidden>
        <span className="flex items-center gap-1.5"><span className="bg-chart-1 size-2.5 rounded-sm" /> Hires</span>
        <span className="flex items-center gap-1.5"><span className="bg-chart-2 size-2.5 rounded-sm" /> Exits</span>
      </div>
      <div className="h-56">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={rows} margin={{ top: 4, right: 8, left: -24, bottom: 0 }} barGap={2} barCategoryGap="28%">
            <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
            <XAxis dataKey="month" {...axis} tickFormatter={(m) => monthFmt.format(toDate(m))} />
            <YAxis {...axis} allowDecimals={false} />
            <Tooltip cursor={{ fill: "var(--muted)", opacity: 0.6 }} content={<ChartTooltip title={(m) => monthYearFmt.format(toDate(m))} />} />
            <Bar dataKey="hires" name="Hires" fill="var(--chart-1)" radius={[4, 4, 0, 0]} maxBarSize={14} />
            <Bar dataKey="exits" name="Exits" fill="var(--chart-2)" radius={[4, 4, 0, 0]} maxBarSize={14} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </ChartCard>
  );
}

export function DepartmentDistribution({ data }: { data?: DashboardSummary }) {
  if (!data) return <Skeleton className="h-[340px] rounded-xl" />;
  const rows = data.departments;
  const total = rows.reduce((s, r) => s + r.count, 0);
  return (
    <ChartCard
      title="Headcount by department"
      description={`${total} current employees, including new starters`}
      table={
        <Table>
          <TableHeader><TableRow><TableHead>Department</TableHead><TableHead className="text-right">Employees</TableHead><TableHead className="text-right">Share</TableHead></TableRow></TableHeader>
          <TableBody>{rows.map((r) => (<TableRow key={r.department}><TableCell>{r.department}</TableCell><TableCell className="text-right tabular-nums">{r.count}</TableCell><TableCell className="text-right tabular-nums">{total ? Math.round((r.count / total) * 100) : 0}%</TableCell></TableRow>))}</TableBody>
        </Table>
      }
    >
      {rows.length === 0 ? (
        <p className="text-muted-foreground py-16 text-center text-sm">No employees recorded yet.</p>
      ) : (
        <div style={{ height: Math.max(160, rows.length * 34) }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={rows} layout="vertical" margin={{ top: 0, right: 36, left: 0, bottom: 0 }} barCategoryGap={6}>
              <XAxis type="number" hide />
              <YAxis type="category" dataKey="department" {...axis} width={120} tick={{ fill: "var(--foreground)", fontSize: 12 }} />
              <Tooltip cursor={{ fill: "var(--muted)", opacity: 0.6 }} content={<ChartTooltip />} />
              <Bar dataKey="count" name="Employees" fill="var(--chart-1)" radius={[0, 4, 4, 0]} maxBarSize={18}
                   label={{ position: "right", fill: "var(--muted-foreground)", fontSize: 11 }}>
                {rows.map((r) => <Cell key={r.department} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </ChartCard>
  );
}
