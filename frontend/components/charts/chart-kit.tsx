"use client";

/** Shared chart pieces. Colours come from the validated categorical tokens (--chart-1..6
 *  in globals.css, checked for colour-blind separation and contrast in light and dark).
 *  Every chart card can switch to a table, so no value is reachable only by hover. */

import { useState } from "react";
import { BarChart3, Table2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";

export const monthFmt = new Intl.DateTimeFormat("en-GB", { month: "short" });
export const monthYearFmt = new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric" });
export const toMonthDate = (ym: string) => new Date(`${ym}-01T00:00:00`);

/** Recessive axes: no axis line or ticks, muted text. */
export const axis = { stroke: "var(--muted-foreground)", fontSize: 11, tickLine: false, axisLine: false } as const;

/** Categorical slots in fixed order. Assign by a stable key, never by rank. */
export const SERIES = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)", "var(--chart-5)", "var(--chart-6)"];

export function ChartTooltip({ active, payload, label, title, unit }: {
  active?: boolean;
  payload?: { name: string; value: number; color: string; payload?: Record<string, unknown> }[];
  label?: string;
  title?: (l: string) => string;
  unit?: string;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-popover text-popover-foreground rounded-lg border px-3 py-2 text-xs shadow-lg">
      <p className="mb-1 font-medium">{title ? title(String(label)) : label}</p>
      {payload.map((p) => (
        <p key={p.name} className="flex items-center gap-2">
          <span className="size-2 rounded-full" style={{ background: p.color }} />
          <span className="text-muted-foreground">{p.name}</span>
          <span className="ml-auto pl-3 font-medium tabular-nums">{p.value}{unit ?? ""}</span>
        </p>
      ))}
    </div>
  );
}

export function ChartCard({
  title, description, table, children, className, footer,
}: {
  title: string; description: React.ReactNode; table: React.ReactNode; children: React.ReactNode;
  className?: string; footer?: React.ReactNode;
}) {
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
      <CardContent className="pt-3">
        {asTable ? <div className="max-h-72 overflow-y-auto">{table}</div> : children}
        {footer && <div className="text-muted-foreground mt-3 text-xs">{footer}</div>}
      </CardContent>
    </Card>
  );
}

/** A legend for two or more series: a swatch beside text in the text colour. */
export function SeriesLegend({ items }: { items: { label: string; color: string }[] }) {
  return (
    <div className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs" aria-hidden>
      {items.map((i) => (
        <span key={i.label} className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-sm" style={{ background: i.color }} /> {i.label}
        </span>
      ))}
    </div>
  );
}

/** A headline figure. Proportional digits at display size; the delta names its period. */
export function StatTile({ label, value, hint, className }: {
  label: string; value: React.ReactNode; hint?: React.ReactNode; className?: string;
}) {
  return (
    <Card className={cn("p-4", className)}>
      <p className="text-muted-foreground text-xs font-medium">{label}</p>
      <p className="mt-2 text-[26px] leading-none font-semibold tracking-tight">{value}</p>
      {hint && <p className="text-muted-foreground mt-2 text-xs">{hint}</p>}
    </Card>
  );
}

/** One ratio per named row: name, bar and figure, bars aligned. The track is a light step
 *  of the same hue. A withheld row says so instead of drawing a bar. */
export function MeterList({ rows, withheldNote }: {
  rows: { key: string; label: string; value: number | null; figure: React.ReactNode; withheld?: boolean }[];
  withheldNote?: string;
}) {
  return (
    <ul className="space-y-2.5">
      {rows.map((r) => (
        <li key={r.key} className="grid grid-cols-1 items-center gap-x-3 gap-y-1 text-sm sm:grid-cols-[minmax(0,10rem)_1fr_auto]">
          <span className="truncate" title={r.label}>{r.label}</span>
          {r.withheld || r.value === null ? (
            <span className="text-muted-foreground text-xs">{withheldNote ?? "Not shown"}</span>
          ) : (
            <span className="bg-chart-1/15 h-2 overflow-hidden rounded-full" role="meter" aria-valuemin={0} aria-valuemax={100}
                  aria-valuenow={r.value} aria-label={`${r.label}: ${r.value}%`}>
              <span className="bg-chart-1 block h-full rounded-full" style={{ width: `${Math.min(100, Math.max(0, r.value))}%` }} />
            </span>
          )}
          <span className="text-muted-foreground text-right text-xs tabular-nums">{r.figure}</span>
        </li>
      ))}
    </ul>
  );
}
