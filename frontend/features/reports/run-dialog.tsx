"use client";

import { useState } from "react";
import { CalendarClock, Download, Eye, Info, Loader2, Play } from "lucide-react";

import { FormError } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { downloadUrl } from "@/lib/api";
import { cn, formatDate } from "@/lib/utils";
import { useReportPreview, useRunReport } from "@/services/queries";
import type { CustomReport, ReportDefinition, ReportFormat, ReportParams, ReportPreview, ReportRun } from "@/types/api";
import { FORMAT_LABEL, formatCell } from "./labels";
import { FormatPicker, ReportOptions, cleanParams, missingDates } from "./options";

/** A standard report, or a custom report together with the standard report it's built on. */
export type RunTarget = { report: ReportDefinition; custom?: CustomReport };

export function RunDialog({ target, onClose, onSchedule, onHistory }: {
  target: RunTarget | null;
  onClose: () => void;
  onSchedule: (target: RunTarget, params: ReportParams, format: ReportFormat) => void;
  onHistory: (runId: string) => void;
}) {
  return (
    <Dialog open={!!target} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-4xl">
        {target && <RunForm key={target.custom?.id ?? target.report.key} target={target} onSchedule={onSchedule} onHistory={onHistory} />}
      </DialogContent>
    </Dialog>
  );
}

function RunForm({ target, onSchedule, onHistory }: {
  target: RunTarget;
  onSchedule: (target: RunTarget, params: ReportParams, format: ReportFormat) => void;
  onHistory: (runId: string) => void;
}) {
  const { report, custom } = target;
  const [params, setParams] = useState<ReportParams>(custom ? { period: report.default_period, ...custom.params } : { period: report.default_period });
  const [format, setFormat] = useState<ReportFormat>("xlsx");
  const preview = useReportPreview();
  const run = useRunReport();
  const incomplete = missingDates(report, params);
  const body = { report_key: report.key, format, params: cleanParams(report, params), custom_report_id: custom?.id ?? null };

  const change = (p: ReportParams) => { setParams(p); preview.reset(); run.reset(); };

  return (
    <form className="grid gap-5" onSubmit={(e) => {
      e.preventDefault();
      run.mutate(body, { onSuccess: (r) => { if (r.can_download) startDownload(r); } });
    }}>
      <DialogHeader>
        <DialogTitle>{custom?.name ?? report.name}</DialogTitle>
        <DialogDescription>
          {custom ? <>{custom.description ?? "A custom report."} Built on the {report.name.toLowerCase()} report, so it shows only what that report shows.</> : report.description}
        </DialogDescription>
      </DialogHeader>
      <ReportOptions report={report} params={params} onChange={change} idPrefix="run" />
      <FormatPicker value={format} onChange={(f) => { setFormat(f); run.reset(); }} idPrefix="run" />
      <ul className="text-muted-foreground grid gap-1 text-xs">
        {report.notes.map((n) => <li key={n} className="flex gap-1.5"><Info className="mt-px size-3.5 shrink-0" />{n}</li>)}
        <li className="flex gap-1.5"><Info className="mt-px size-3.5 shrink-0" />
          Running it keeps the file for 30 days in the report history, where anyone who could run {custom ? `the ${report.name.toLowerCase()} report` : "this report"} can download it. Each download is recorded.
        </li>
      </ul>
      <FormError message={preview.error?.message ?? run.error?.message} />
      {run.data && <Produced run={run.data} onHistory={onHistory} />}
      {preview.data && <PreviewTable key={preview.submittedAt} data={preview.data} />}
      <DialogFooter className="gap-2 sm:justify-between">
        <Button type="button" variant="ghost" onClick={() => onSchedule(target, cleanParams(report, params), format)}>
          <CalendarClock /> Schedule it
        </Button>
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="outline" disabled={incomplete || preview.isPending} onClick={() => preview.mutate(body)}>
            {preview.isPending ? <Loader2 className="animate-spin" /> : <Eye />} Preview
          </Button>
          <Button type="submit" disabled={incomplete || run.isPending}>
            {run.isPending ? <Loader2 className="animate-spin" /> : <Play />} Run and download {FORMAT_LABEL[format]}
          </Button>
        </div>
      </DialogFooter>
    </form>
  );
}

function startDownload(run: ReportRun) {
  const a = document.createElement("a");
  a.href = downloadUrl(`/reports/runs/${run.id}/download`);
  a.download = run.filename ?? "";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

function Produced({ run, onHistory }: { run: ReportRun; onHistory: (id: string) => void }) {
  const ok = run.status === "succeeded";
  return (
    <div role="status" className={cn("flex flex-wrap items-center gap-x-3 gap-y-2 rounded-md border px-3 py-2 text-sm",
      ok ? "border-success/40 bg-success/8" : "border-destructive/30 bg-destructive/8 text-destructive")}>
      <span className="flex-1">
        {ok ? <>Done: {run.row_count.toLocaleString("en-GB")} row{run.row_count === 1 ? "" : "s"}. Your download should start now.</>
          : <>The report failed: {run.error}</>}
      </span>
      {ok && <Button asChild size="sm" variant="outline"><a href={downloadUrl(`/reports/runs/${run.id}/download`)} download><Download /> Download again</a></Button>}
      <Button type="button" size="sm" variant="ghost" onClick={() => onHistory(run.id)}>View in history</Button>
    </div>
  );
}

export function PreviewTable({ data }: { data: ReportPreview }) {
  const [wide, setWide] = useState(false);
  const shown = data.rows.length;
  const period = data.period_start && data.period_end ? `${formatDate(data.period_start)} to ${formatDate(data.period_end)}` : `As of ${formatDate(data.as_of)}`;
  return (
    <section className="grid gap-2" aria-label="Preview">
      <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
        <p><span className="font-medium">{data.title}</span> <span className="text-muted-foreground">· {period}</span></p>
        <p className="text-muted-foreground text-xs">
          {data.total_rows === 0 ? "No rows" : shown < data.total_rows
            ? `Showing the first ${shown} of ${data.total_rows.toLocaleString("en-GB")} rows; the file has them all`
            : `${data.total_rows.toLocaleString("en-GB")} row${data.total_rows === 1 ? "" : "s"}`}
        </p>
      </div>
      {data.total_rows === 0 ? (
        <p className="text-muted-foreground rounded-md border border-dashed px-3 py-6 text-center text-sm">Nothing to report for these choices.</p>
      ) : (
        <div className={cn("overflow-auto rounded-md border", wide ? "max-h-none" : "max-h-80")}>
          <Table className="text-xs">
            <TableHeader className="bg-muted/60 sticky top-0">
              <TableRow>{data.columns.map((c) => (
                <TableHead key={c.key} className={cn("h-8 whitespace-nowrap", c.kind === "integer" || c.kind === "number" ? "text-right" : "")}>{c.label}</TableHead>
              ))}</TableRow>
            </TableHeader>
            <TableBody>
              {data.rows.map((row, i) => (
                <TableRow key={i}>
                  {data.columns.map((c, j) => (
                    <TableCell key={c.key} className={cn("py-1.5 whitespace-nowrap", c.kind === "integer" || c.kind === "number" ? "text-right tabular-nums" : "")}>
                      {formatCell(row[j] ?? null, c)}
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
      {data.total_rows > 8 && (
        <button type="button" className="text-muted-foreground hover:text-foreground justify-self-start text-xs underline-offset-2 hover:underline" onClick={() => setWide(!wide)}>
          {wide ? "Show less" : "Show all preview rows"}
        </button>
      )}
    </section>
  );
}
