"use client";

import { Checkbox, FormField } from "@/components/forms/form-field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useDepartments } from "@/services/queries";
import type { ReportDefinition, ReportFormat, ReportParams } from "@/types/api";
import { FORMAT_LABEL } from "./labels";

const ALL = "all";

/** The parameters a report takes: its period, a department and former employees. */
export function ReportOptions({ report, params, onChange, idPrefix, scheduled = false }: {
  report: ReportDefinition; params: ReportParams; onChange: (p: ReportParams) => void; idPrefix: string; scheduled?: boolean;
}) {
  const departments = useDepartments();
  const period = params.period ?? report.default_period;
  // A schedule moves with the calendar, so fixed dates make no sense there.
  const periods = scheduled ? report.periods.filter((p) => p.key !== "custom") : report.periods;
  const custom = period === "custom";

  return (
    <div className="grid gap-4 sm:grid-cols-2">
      {report.default_period ? (
        <FormField className="content-start" label="Period" htmlFor={`${idPrefix}-period`}
                   hint={report.max_days ? `Up to ${report.max_days} days.` : scheduled ? "Worked out afresh each time it runs." : undefined}>
          <Select value={period ?? undefined} onValueChange={(v) => onChange({ ...params, period: v, start: null, end: null })}>
            <SelectTrigger id={`${idPrefix}-period`} className="w-full"><SelectValue /></SelectTrigger>
            <SelectContent>
              {periods.map((p) => <SelectItem key={p.key} value={p.key}>{p.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </FormField>
      ) : (
        <div className="grid gap-1.5">
          <p className="text-sm font-medium">Period</p>
          <p className="text-muted-foreground text-sm">As of the day it runs.</p>
        </div>
      )}
      {report.department && (
        <FormField className="content-start" label="Department" htmlFor={`${idPrefix}-dept`}>
          <Select value={params.department_id ?? ALL} onValueChange={(v) => onChange({ ...params, department_id: v === ALL ? null : v })}>
            <SelectTrigger id={`${idPrefix}-dept`} className="w-full"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL}>All departments</SelectItem>
              {departments.data?.filter((d) => d.is_active).map((d) => <SelectItem key={d.id} value={d.id}>{d.name}</SelectItem>)}
            </SelectContent>
          </Select>
        </FormField>
      )}
      {custom && (
        <>
          <FormField label="From" htmlFor={`${idPrefix}-start`} required>
            <Input id={`${idPrefix}-start`} type="date" required value={params.start ?? ""} max={params.end ?? undefined}
                   onChange={(e) => onChange({ ...params, start: e.target.value || null })} />
          </FormField>
          <FormField label="To" htmlFor={`${idPrefix}-end`} required>
            <Input id={`${idPrefix}-end`} type="date" required value={params.end ?? ""} min={params.start ?? undefined}
                   onChange={(e) => onChange({ ...params, end: e.target.value || null })} />
          </FormField>
        </>
      )}
      {report.former && (
        <div className="sm:col-span-2">
          <Checkbox id={`${idPrefix}-former`} checked={!!params.include_former} onChange={(v) => onChange({ ...params, include_former: v })}
                    label="Include people who have left" description="Adds former employees; their last day is in the file." />
        </div>
      )}
    </div>
  );
}

export function FormatPicker({ value, onChange, idPrefix }: { value: ReportFormat; onChange: (f: ReportFormat) => void; idPrefix: string }) {
  return (
    <fieldset className="grid gap-1.5">
      <legend className="mb-1.5 text-sm font-medium">File</legend>
      <div className="flex gap-2">
        {(["xlsx", "csv"] as const).map((f) => (
          <label key={f} htmlFor={`${idPrefix}-fmt-${f}`}
                 className="has-checked:border-primary has-checked:bg-primary/5 flex cursor-pointer items-center gap-2 rounded-md border px-3 py-1.5 text-sm">
            <input id={`${idPrefix}-fmt-${f}`} type="radio" name={`${idPrefix}-fmt`} className="accent-primary" checked={value === f} onChange={() => onChange(f)} />
            {FORMAT_LABEL[f]}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** What the API needs: the period only for reports that take one, dates only for "custom". */
export function cleanParams(report: ReportDefinition, p: ReportParams): ReportParams {
  const out: ReportParams = {};
  if (report.default_period) {
    out.period = p.period ?? report.default_period;
    if (out.period === "custom") { out.start = p.start; out.end = p.end; }
  }
  if (report.department && p.department_id) out.department_id = p.department_id;
  if (report.former && p.include_former) out.include_former = true;
  return out;
}

export function missingDates(report: ReportDefinition, p: ReportParams) {
  const c = cleanParams(report, p);
  return c.period === "custom" && (!c.start || !c.end);
}
