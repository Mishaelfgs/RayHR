import { Badge } from "@/components/ui/badge";
import { formatDate } from "@/lib/utils";
import type { ReportCell, ReportColumn, ReportDefinition, ReportParams, ReportRunStatus, ReportSchedule, ScheduleInput } from "@/types/api";
import { WEEKDAYS, ordinal } from "@/features/automation/labels";

export { WEEKDAYS, ordinal };

export const FORMAT_LABEL = { csv: "CSV", xlsx: "Excel" } as const;

const STATUS: Record<ReportRunStatus, { label: string; variant: "success" | "destructive" | "muted" }> = {
  succeeded: { label: "Ready", variant: "success" },
  failed: { label: "Failed", variant: "destructive" },
  expired: { label: "Deleted", variant: "muted" },
};

export function RunStatusBadge({ status }: { status: ReportRunStatus }) {
  const s = STATUS[status];
  return <Badge variant={s.variant}>{s.label}</Badge>;
}

const numberFmt = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 2 });

/** A preview cell as text: dates in the house style, numbers grouped, blanks as a dash. */
export function formatCell(value: ReportCell, column: ReportColumn): string {
  if (value === null || value === "") return "—";
  if (column.kind === "date" && typeof value === "string") return formatDate(value);
  if (typeof value === "number") return numberFmt.format(value);
  return String(value);
}

export function periodLabel(report: ReportDefinition | undefined, params: ReportParams): string | null {
  if (!report?.default_period) return null;
  const key = params.period ?? report.default_period;
  if (key === "custom" && params.start && params.end) return `${formatDate(params.start)} to ${formatDate(params.end)}`;
  return report.periods.find((p) => p.key === key)?.label ?? key;
}

export const hourLabel = (h: number) => `${String(h).padStart(2, "0")}:00`;

export function describeWhen(s: Pick<ScheduleInput, "frequency" | "weekday" | "day_of_month" | "hour">) {
  const when = s.frequency === "weekly" ? `Every ${WEEKDAYS[s.weekday ?? 0]}` : `On the ${ordinal(s.day_of_month ?? 1)} of every month`;
  return `${when} at ${hourLabel(s.hour)}`;
}

export function toInput(s: ReportSchedule): ScheduleInput {
  return {
    name: s.name, report_key: s.report_key, format: s.format, params: s.params, frequency: s.frequency,
    weekday: s.weekday, day_of_month: s.day_of_month, hour: s.hour,
    recipient_user_ids: s.recipients.map((r) => r.id), is_active: s.is_active,
    custom_report_id: s.custom_report?.id ?? null,
  };
}

export function formatBytes(n: number) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}
