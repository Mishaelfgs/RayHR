"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowDown, ArrowLeft, ArrowUp, Info, Loader2, Plus, Save, X } from "lucide-react";

import { ErrorState, PageHeader, RestrictedState } from "@/components/common/states";
import { Checkbox, FormError, FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { can } from "@/lib/permissions";
import { cn } from "@/lib/utils";
import { useCustomReport, useLiveReportPreview, useMe, useReportCatalogue, useSaveCustomReport } from "@/services/queries";
import type {
  CustomReport, CustomSpec, FilterOp, ReportColumn, ReportDefinition, ReportGroup, ReportParams, ReportSort, ReportTotal, RunInput,
} from "@/types/api";
import { ReportOptions, cleanParams, missingDates } from "./options";
import { PreviewTable } from "./run-dialog";

// --- The building blocks, as the API checks them (backend: services/report_builder.py) ----

type Kind = ReportColumn["kind"];

const OPS: Record<Kind, FilterOp[]> = {
  text: ["is", "is_not", "contains", "empty", "not_empty"],
  integer: ["eq", "ne", "gt", "ge", "lt", "le", "empty", "not_empty"],
  number: ["eq", "ne", "gt", "ge", "lt", "le", "empty", "not_empty"],
  date: ["on_or_after", "on_or_before", "last_days", "next_days", "empty", "not_empty"],
};

const OP_LABEL: Record<FilterOp, string> = {
  is: "is one of", is_not: "is none of", contains: "contains", eq: "equals", ne: "isn't equal to",
  gt: "is more than", ge: "is at least", lt: "is less than", le: "is at most",
  on_or_after: "is on or after", on_or_before: "is on or before", last_days: "is in the last", next_days: "is in the next",
  empty: "is empty", not_empty: "isn't empty",
};

const NO_VALUE: FilterOp[] = ["empty", "not_empty"];
const MAX = { filters: 10, sort: 3, group_by: 2, totals: 10 };

type Fn = ReportTotal["fn"];
const FN_WORD: Record<Fn, string> = { sum: "Total", avg: "Average", min: "Lowest", max: "Highest" };

function fnLabel(fn: Fn, kind: Kind) {
  if (kind === "date") return fn === "min" ? "Earliest" : "Latest";
  return FN_WORD[fn];
}

const fnsFor = (kind: Kind): Fn[] => (kind === "date" ? ["min", "max"] : kind === "text" ? [] : ["sum", "avg", "min", "max"]);
const lowerFirst = (s: string) => s.charAt(0).toLowerCase() + s.slice(1);

/** The columns the report will have, labelled as the file will label them. */
function outputColumns(report: ReportDefinition, draft: Draft): ReportColumn[] {
  const cols = new Map(report.columns.map((c) => [c.key, c]));
  if (draft.mode === "rows") return draft.spec.columns.map((k) => cols.get(k)).filter((c): c is ReportColumn => !!c);
  const out: ReportColumn[] = draft.spec.group_by.map((g) => {
    const c = cols.get(g.column)!;
    if (g.by === "month") return { key: c.key, label: `${c.label} (month)`, kind: "text" };
    if (g.by === "year") return { key: c.key, label: `${c.label} (year)`, kind: "integer" };
    return c;
  });
  out.push({ key: "rows", label: "Rows", kind: "integer" });
  for (const t of draft.spec.totals) {
    const c = cols.get(t.column);
    if (c) out.push({ key: `${t.fn}_${t.column}`, label: `${fnLabel(t.fn, c.kind)} ${lowerFirst(c.label)}`, kind: t.fn === "avg" ? "number" : c.kind });
  }
  return out;
}

function sortWords(kind: Kind): [string, string] {
  if (kind === "date") return ["Oldest first", "Newest first"];
  if (kind === "text") return ["A to Z", "Z to A"];
  return ["Smallest first", "Largest first"];
}

// --- The draft: what's on screen, turned into the API's definition on the way out --------

type Mode = "rows" | "summary";
/** A filter as typed: lists are comma-separated text until they're sent. */
interface DraftFilter { column: string; op: FilterOp; text: string }

interface Draft {
  name: string;
  description: string;
  report_key: string;
  shared: boolean;
  mode: Mode;
  spec: { columns: string[]; filters: DraftFilter[]; sort: ReportSort[]; group_by: ReportGroup[]; totals: ReportTotal[] };
  params: ReportParams;
}

function fresh(report: ReportDefinition): Draft {
  return {
    name: "", description: "", report_key: report.key, shared: false, mode: "rows", params: { period: report.default_period },
    spec: { columns: report.columns.map((c) => c.key), filters: [], sort: [], group_by: [], totals: [] },
  };
}

function fromSaved(c: CustomReport, copy: boolean): Draft {
  const summary = c.spec.group_by.length > 0 || c.spec.totals.length > 0;
  return {
    name: copy ? `Copy of ${c.name}`.slice(0, 120) : c.name, description: c.description ?? "", report_key: c.report_key,
    shared: copy ? false : c.shared, mode: summary ? "summary" : "rows", params: c.params,
    spec: {
      ...c.spec,
      filters: c.spec.filters.map((f) => ({
        column: f.column, op: f.op, text: Array.isArray(f.value) ? f.value.join(", ") : f.value == null ? "" : String(f.value),
      })),
    },
  };
}

function filterValue(f: DraftFilter, kind: Kind): CustomSpec["filters"][number]["value"] {
  if (NO_VALUE.includes(f.op)) return null;
  if (f.op === "is" || f.op === "is_not") return f.text.split(",").map((v) => v.trim()).filter(Boolean);
  if (f.op === "contains" || (kind === "date" && !["last_days", "next_days"].includes(f.op))) return f.text.trim();
  return f.text.trim() === "" ? null : Number(f.text);
}

function missingValue(f: DraftFilter, kind: Kind) {
  const v = filterValue(f, kind);
  if (NO_VALUE.includes(f.op)) return false;
  if (Array.isArray(v)) return v.length === 0;
  if (typeof v === "number") return Number.isNaN(v);
  return !v;
}

function toSpec(report: ReportDefinition, d: Draft): CustomSpec {
  const kinds = new Map(report.columns.map((c) => [c.key, c.kind]));
  const summary = d.mode === "summary";
  return {
    columns: d.spec.columns,
    filters: d.spec.filters.map((f) => ({ column: f.column, op: f.op, value: filterValue(f, kinds.get(f.column) ?? "text") })),
    sort: d.spec.sort,
    group_by: summary ? d.spec.group_by : [],
    totals: summary ? d.spec.totals : [],
  };
}

/** What still stops the report being previewed or saved, in words. */
function problem(report: ReportDefinition, d: Draft): string | null {
  const kinds = new Map(report.columns.map((c) => [c.key, c.kind]));
  if (d.mode === "rows" && !d.spec.columns.length) return "Choose at least one column.";
  if (d.mode === "summary" && !d.spec.group_by.length && !d.spec.totals.length) return "Choose something to group by, or a total.";
  if (d.spec.filters.some((f) => missingValue(f, kinds.get(f.column) ?? "text"))) return "Give each filter a value.";
  if (missingDates(report, d.params)) return "Choose the dates for the period.";
  return null;
}

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

// --- The page ------------------------------------------------------------------------------

export function ReportBuilder() {
  const search = useSearchParams();
  const id = search.get("id");
  const copyOf = search.get("copy");
  const { data: me, isLoading } = useMe();
  const allowed = can(me, "reports.run");
  const catalogue = useReportCatalogue(allowed);
  const saved = useCustomReport(allowed ? id ?? copyOf : null);

  if (isLoading || !me) return <Skeleton className="h-96 rounded-xl" />;
  if (!allowed) return <Card><RestrictedState permission="reports.run" /></Card>;
  if (catalogue.isError) return <Card><ErrorState message={catalogue.error.message} onRetry={() => catalogue.refetch()} /></Card>;
  if ((id || copyOf) && saved.isError) {
    return (
      <Card>
        <ErrorState message={`This custom report isn't available to you: ${saved.error.message}`} />
        <div className="flex justify-center pb-6"><Button asChild variant="outline"><Link href="/reports"><ArrowLeft /> Back to reports</Link></Button></div>
      </Card>
    );
  }
  if (catalogue.isLoading || ((id || copyOf) && saved.isLoading)) return <Skeleton className="h-96 rounded-xl" />;
  const reports = catalogue.data ?? [];
  if (!reports.length) {
    return <Card><ErrorState message="Your role can't run any standard reports, so there's nothing to build a custom report from." /></Card>;
  }
  const existing = saved.data ?? null;
  const editing = id && existing?.can_edit ? existing : null;
  const base = search.get("base");
  const seed = existing ? fromSaved(existing, !editing) : fresh(reports.find((r) => r.key === base) ?? reports[0]);
  return (
    <BuilderForm key={`${editing ? "edit" : existing ? "copy" : "new"}:${existing?.id ?? base ?? ""}`} seed={seed} reports={reports}
                 editing={editing} source={editing ? null : existing} notYours={!!id && !editing} />
  );
}

/** `source` is the report being copied; `notYours` says the copy is because someone else owns it. */
function BuilderForm({ seed, reports, editing, source, notYours }: {
  seed: Draft; reports: ReportDefinition[]; editing: CustomReport | null; source: CustomReport | null; notYours: boolean;
}) {
  const router = useRouter();
  const [d, setD] = useState<Draft>(seed);
  const save = useSaveCustomReport();
  const report = reports.find((r) => r.key === d.report_key)!;
  const outputs = outputColumns(report, d);
  const blocked = problem(report, d);

  const body: RunInput | null = blocked ? null : {
    report_key: report.key, format: "csv", params: cleanParams(report, d.params), spec: toSpec(report, d),
  };
  const debounced = useDebounced(JSON.stringify(body), 450);
  const parsed = useMemo(() => JSON.parse(debounced) as RunInput | null, [debounced]);
  const preview = useLiveReportPreview(parsed);

  const spec = (patch: Partial<Draft["spec"]>) => setD({ ...d, spec: { ...d.spec, ...patch } });
  const setBase = (key: string) => {
    const next = reports.find((r) => r.key === key)!;
    setD({ ...fresh(next), name: d.name, description: d.description, shared: d.shared });
  };
  const setMode = (mode: Mode) => {
    // Start a summary with something to count by, so the preview shows what it does at once.
    const first = report.columns.find((c) => c.key === "department") ?? report.columns.find((c) => c.kind === "text");
    const group_by = mode === "summary" && !d.spec.group_by.length && !d.spec.totals.length && first ? [{ column: first.key, by: "value" as const }] : d.spec.group_by;
    // A report saved as a summary has no columns: start a list with all of them.
    const columns = mode === "rows" && !d.spec.columns.length ? report.columns.map((c) => c.key) : d.spec.columns;
    setD({ ...d, mode, spec: { ...d.spec, columns, group_by, sort: [] } });
  };

  const title = editing ? `Edit ${editing.name}` : source ? `Copy ${source.name}` : "Build a custom report";

  return (
    <form className="space-y-5" onSubmit={(e) => {
      e.preventDefault();
      if (blocked) return;
      save.mutate({
        id: editing?.id, name: d.name, description: d.description.trim() || null, report_key: report.key,
        spec: toSpec(report, d), params: cleanParams(report, d.params), shared: d.shared,
      }, { onSuccess: () => router.push("/reports") });
    }}>
      <PageHeader
        title={title}
        description="Start from a standard report and keep only what you need. A custom report never shows more than its standard report: the same people can run it, and it only leaves out, filters, sorts or counts that report's rows."
        actions={<Button asChild variant="ghost"><Link href="/reports"><ArrowLeft /> Back to reports</Link></Button>}
      />
      {notYours && source && (
        <p className="border-warning/50 bg-warning/8 rounded-md border px-3 py-2 text-sm">
          Only {source.owner?.name ?? "its owner"} can change {source.name}. Saving makes a copy of your own.
        </p>
      )}

      <Card className="gap-4 p-5">
        <div className="grid gap-4 md:grid-cols-2">
          <FormField label="Name" htmlFor="cb-name" required>
            <Input id="cb-name" required maxLength={120} value={d.name} placeholder="For example: Annual leave still to take"
                   onChange={(e) => setD({ ...d, name: e.target.value })} />
          </FormField>
          <FormField label="Built on" htmlFor="cb-base" hint={editing || source ? "A custom report keeps the standard report it was built on." : report.description}>
            <Select value={d.report_key} onValueChange={setBase} disabled={!!editing || !!source}>
              <SelectTrigger id="cb-base" className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>{reports.map((r) => <SelectItem key={r.key} value={r.key}>{r.name}</SelectItem>)}</SelectContent>
            </Select>
          </FormField>
          <FormField className="md:col-span-2" label="Description" htmlFor="cb-desc" hint="Optional. Shown to people you share it with.">
            <Textarea id="cb-desc" rows={2} maxLength={500} value={d.description} onChange={(e) => setD({ ...d, description: e.target.value })} />
          </FormField>
        </div>
        <Checkbox id="cb-shared" checked={d.shared} onChange={(shared) => setD({ ...d, shared })}
                  label={`Share it with everyone who can run the ${report.name.toLowerCase()} report`}
                  description="They can run, schedule and copy it. Only you can change or delete it." />
      </Card>

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <Card className="gap-4 p-5">
          <fieldset className="grid gap-2">
            <legend className="mb-1.5 text-sm font-medium">What it shows</legend>
            <div className="grid gap-2 sm:grid-cols-2">
              {([["rows", "A row for each record", "Choose the columns and their order."],
                 ["summary", "Counts and totals", "Group the rows and count or add them up."]] as const).map(([m, label, hint]) => (
                <label key={m} htmlFor={`cb-mode-${m}`}
                       className="has-checked:border-primary has-checked:bg-primary/5 flex cursor-pointer gap-2 rounded-md border px-3 py-2 text-sm">
                  <input id={`cb-mode-${m}`} type="radio" name="cb-mode" className="accent-primary mt-0.5" checked={d.mode === m} onChange={() => setMode(m)} />
                  <span><span className="font-medium">{label}</span><span className="text-muted-foreground block text-xs">{hint}</span></span>
                </label>
              ))}
            </div>
          </fieldset>
          {d.mode === "rows" ? (
            <ColumnPicker report={report} chosen={d.spec.columns} onChange={(cols) => spec({ columns: cols, sort: d.spec.sort.filter((s) => cols.includes(s.column)) })} />
          ) : (
            <Summary report={report} draft={d} onChange={(patch) => {
              const next = { ...d, spec: { ...d.spec, ...patch } };
              const keys = new Set(outputColumns(report, next).map((c) => c.key));
              setD({ ...next, spec: { ...next.spec, sort: next.spec.sort.filter((s) => keys.has(s.column)) } });
            }} />
          )}
          <SortPicker outputs={outputs} sort={d.spec.sort} onChange={(sort) => spec({ sort })} />
        </Card>

        <div className="space-y-5">
          <Card className="gap-4 p-5">
            <Filters report={report} filters={d.spec.filters} onChange={(filters) => spec({ filters })} />
          </Card>
          <Card className="gap-4 p-5">
            <div>
              <p className="text-sm font-medium">Period and department</p>
              <p className="text-muted-foreground text-xs">Saved with the report as its starting point. You can change them each time you run it.</p>
            </div>
            <ReportOptions report={report} params={d.params} onChange={(params) => setD({ ...d, params })} idPrefix="cb" />
          </Card>
        </div>
      </div>

      <Card className="gap-3 p-5">
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-sm font-medium">Preview</p>
          {preview.isFetching && <Loader2 className="text-muted-foreground size-4 animate-spin" aria-label="Updating the preview" />}
          <p className="text-muted-foreground ml-auto text-xs">Your data, as you&apos;d see it now. Nothing is saved or recorded until you run it.</p>
        </div>
        {blocked ? <p className="text-muted-foreground rounded-md border border-dashed px-3 py-6 text-center text-sm">{blocked}</p>
          : preview.isError ? <FormError message={preview.error.message} />
          : preview.data ? <PreviewTable data={preview.data} />
          : <Skeleton className="h-40" />}
      </Card>

      <FormError message={save.error?.message} />
      <div className="flex flex-wrap items-center justify-end gap-2">
        <p className="text-muted-foreground mr-auto flex items-center gap-1.5 text-xs">
          <Info className="size-3.5" /> Saving is recorded in the audit trail, with exactly what the report keeps.
        </p>
        <Button asChild type="button" variant="ghost"><Link href="/reports">Cancel</Link></Button>
        <Button type="submit" disabled={!!blocked || !d.name.trim() || save.isPending}>
          {save.isPending ? <Loader2 className="animate-spin" /> : <Save />} {editing ? "Save changes" : source ? "Save the copy" : "Save report"}
        </Button>
      </div>
    </form>
  );
}

// --- Columns -------------------------------------------------------------------------------

function ColumnPicker({ report, chosen, onChange }: { report: ReportDefinition; chosen: string[]; onChange: (cols: string[]) => void }) {
  const byKey = new Map(report.columns.map((c) => [c.key, c]));
  const rest = report.columns.filter((c) => !chosen.includes(c.key));
  const move = (i: number, by: number) => {
    const next = [...chosen];
    [next[i], next[i + by]] = [next[i + by], next[i]];
    onChange(next);
  };
  return (
    <fieldset className="grid gap-2">
      <legend className="mb-1 text-sm font-medium">Columns</legend>
      <p className="text-muted-foreground -mt-1 text-xs">{chosen.length} of {report.columns.length} chosen, in this order. Untick what you don&apos;t need.</p>
      <ol className="divide-y rounded-md border">
        {chosen.map((key, i) => {
          const c = byKey.get(key);
          if (!c) return null;
          return (
            <li key={key} className="flex items-center gap-2 px-3 py-1.5">
              <span className="text-muted-foreground w-5 text-right text-xs tabular-nums">{i + 1}</span>
              <Checkbox id={`cb-col-${key}`} checked onChange={() => onChange(chosen.filter((k) => k !== key))} label={c.label} />
              <span className="ml-auto flex">
                <Button type="button" size="icon-sm" variant="ghost" aria-label={`Move ${c.label} up`} disabled={i === 0} onClick={() => move(i, -1)}><ArrowUp /></Button>
                <Button type="button" size="icon-sm" variant="ghost" aria-label={`Move ${c.label} down`} disabled={i === chosen.length - 1} onClick={() => move(i, 1)}><ArrowDown /></Button>
              </span>
            </li>
          );
        })}
        {rest.map((c) => (
          <li key={c.key} className="bg-muted/30 flex items-center gap-2 px-3 py-1.5">
            <span className="w-5" />
            <Checkbox id={`cb-col-${c.key}`} checked={false} onChange={() => onChange([...chosen, c.key])} label={c.label} />
          </li>
        ))}
      </ol>
    </fieldset>
  );
}

// --- Counts and totals ---------------------------------------------------------------------

function Summary({ report, draft, onChange }: {
  report: ReportDefinition; draft: Draft; onChange: (patch: Partial<Draft["spec"]>) => void;
}) {
  const { group_by: groups, totals } = draft.spec;
  const kind = (key: string) => report.columns.find((c) => c.key === key)?.kind ?? "text";
  const unused = report.columns.filter((c) => !groups.some((g) => g.column === c.key));
  // Amounts first, so a new total starts on days or hours rather than on a year or a count.
  const totalable = ["number", "integer", "date"].flatMap((k) => report.columns.filter((c) => c.kind === k));
  const setGroup = (i: number, g: ReportGroup) => onChange({ group_by: groups.map((x, j) => (j === i ? g : x)) });
  const setTotal = (i: number, t: ReportTotal) => onChange({ totals: totals.map((x, j) => (j === i ? t : x)) });

  return (
    <div className="grid gap-4">
      <fieldset className="grid gap-2">
        <legend className="mb-1 text-sm font-medium">Group by</legend>
        <p className="text-muted-foreground -mt-1 text-xs">Each group is a row with how many records it has. Leave it empty for one row for the whole report.</p>
        {groups.map((g, i) => (
          <div key={i} className="flex flex-wrap items-center gap-2">
            <Select value={g.column} onValueChange={(column) => setGroup(i, { column, by: kind(column) === "date" ? "month" : "value" })}>
              <SelectTrigger className="w-56" aria-label={`Group ${i + 1}`}><SelectValue /></SelectTrigger>
              <SelectContent>
                {report.columns.filter((c) => c.key === g.column || unused.includes(c)).map((c) => <SelectItem key={c.key} value={c.key}>{c.label}</SelectItem>)}
              </SelectContent>
            </Select>
            {kind(g.column) === "date" && (
              <Select value={g.by} onValueChange={(by) => setGroup(i, { ...g, by: by as ReportGroup["by"] })}>
                <SelectTrigger className="w-36" aria-label={`Group ${i + 1} by`}><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="month">by month</SelectItem>
                  <SelectItem value="year">by year</SelectItem>
                  <SelectItem value="value">by day</SelectItem>
                </SelectContent>
              </Select>
            )}
            <Button type="button" size="icon-sm" variant="ghost" aria-label={`Remove group ${i + 1}`} onClick={() => onChange({ group_by: groups.filter((_, j) => j !== i) })}><X /></Button>
          </div>
        ))}
        {groups.length < MAX.group_by && unused.length > 0 && (
          <Button type="button" size="sm" variant="outline" className="justify-self-start"
                  onClick={() => onChange({ group_by: [...groups, { column: unused[0].key, by: unused[0].kind === "date" ? "month" : "value" }] })}>
            <Plus /> {groups.length ? "Then by" : "Group by a column"}
          </Button>
        )}
      </fieldset>
      <fieldset className="grid gap-2">
        <legend className="mb-1 text-sm font-medium">Totals</legend>
        <p className="text-muted-foreground -mt-1 text-xs">
          {totalable.length ? "Worked out from the rows in each group. Averages are rounded to two decimal places." : "This report has no numbers or dates to total; the row count is still shown."}
        </p>
        {totals.map((t, i) => (
          <div key={i} className="flex flex-wrap items-center gap-2">
            <Select value={t.fn} onValueChange={(fn) => setTotal(i, { ...t, fn: fn as Fn })}>
              <SelectTrigger className="w-32" aria-label={`Total ${i + 1}: what`}><SelectValue /></SelectTrigger>
              <SelectContent>{fnsFor(kind(t.column)).map((fn) => <SelectItem key={fn} value={fn}>{fnLabel(fn, kind(t.column))}</SelectItem>)}</SelectContent>
            </Select>
            <span className="text-muted-foreground text-sm">of</span>
            <Select value={t.column} onValueChange={(column) => setTotal(i, { column, fn: fnsFor(kind(column)).includes(t.fn) ? t.fn : fnsFor(kind(column))[0] })}>
              <SelectTrigger className="w-56" aria-label={`Total ${i + 1}: of`}><SelectValue /></SelectTrigger>
              <SelectContent>{totalable.map((c) => <SelectItem key={c.key} value={c.key}>{c.label}</SelectItem>)}</SelectContent>
            </Select>
            <Button type="button" size="icon-sm" variant="ghost" aria-label={`Remove total ${i + 1}`} onClick={() => onChange({ totals: totals.filter((_, j) => j !== i) })}><X /></Button>
          </div>
        ))}
        {totals.length < MAX.totals && totalable.length > 0 && (
          <Button type="button" size="sm" variant="outline" className="justify-self-start"
                  onClick={() => onChange({ totals: [...totals, { column: totalable[0].key, fn: fnsFor(totalable[0].kind)[0] }] })}>
            <Plus /> Add a total
          </Button>
        )}
      </fieldset>
    </div>
  );
}

// --- Sorting -------------------------------------------------------------------------------

function SortPicker({ outputs, sort, onChange }: { outputs: ReportColumn[]; sort: ReportSort[]; onChange: (s: ReportSort[]) => void }) {
  const byKey = new Map(outputs.map((c) => [c.key, c]));
  const unused = outputs.filter((c) => !sort.some((s) => s.column === c.key));
  const set = (i: number, s: ReportSort) => onChange(sort.map((x, j) => (j === i ? s : x)));
  return (
    <fieldset className="grid gap-2">
      <legend className="mb-1 text-sm font-medium">Sort</legend>
      <p className="text-muted-foreground -mt-1 text-xs">
        {sort.length ? "Blank values always come last." : "In the standard report's order unless you choose one."}
      </p>
      {sort.map((s, i) => {
        const kind = byKey.get(s.column)?.kind ?? "text";
        const [up, down] = sortWords(kind);
        return (
          <div key={i} className="flex flex-wrap items-center gap-2">
            <span className="text-muted-foreground w-10 text-sm">{i ? "then" : "by"}</span>
            <Select value={s.column} onValueChange={(column) => set(i, { ...s, column })}>
              <SelectTrigger className="w-56" aria-label={`Sort ${i + 1}`}><SelectValue /></SelectTrigger>
              <SelectContent>
                {outputs.filter((c) => c.key === s.column || unused.includes(c)).map((c) => <SelectItem key={c.key} value={c.key}>{c.label}</SelectItem>)}
              </SelectContent>
            </Select>
            <Select value={s.descending ? "desc" : "asc"} onValueChange={(v) => set(i, { ...s, descending: v === "desc" })}>
              <SelectTrigger className="w-40" aria-label={`Sort ${i + 1} direction`}><SelectValue /></SelectTrigger>
              <SelectContent><SelectItem value="asc">{up}</SelectItem><SelectItem value="desc">{down}</SelectItem></SelectContent>
            </Select>
            <Button type="button" size="icon-sm" variant="ghost" aria-label={`Remove sort ${i + 1}`} onClick={() => onChange(sort.filter((_, j) => j !== i))}><X /></Button>
          </div>
        );
      })}
      {sort.length < MAX.sort && unused.length > 0 && (
        <Button type="button" size="sm" variant="outline" className="justify-self-start"
                onClick={() => onChange([...sort, { column: unused[0].key, descending: false }])}>
          <Plus /> {sort.length ? "Then sort by" : "Sort by a column"}
        </Button>
      )}
    </fieldset>
  );
}

// --- Filters -------------------------------------------------------------------------------

function Filters({ report, filters, onChange }: { report: ReportDefinition; filters: DraftFilter[]; onChange: (f: DraftFilter[]) => void }) {
  const kind = (key: string): Kind => report.columns.find((c) => c.key === key)?.kind ?? "text";
  const set = (i: number, f: DraftFilter) => onChange(filters.map((x, j) => (j === i ? f : x)));
  return (
    <fieldset className="grid gap-3">
      <legend className="mb-1 text-sm font-medium">Filters</legend>
      <p className="text-muted-foreground -mt-2 text-xs">
        Keep only the rows that match every filter. Text ignores capitals; separate several values with commas.
      </p>
      {filters.map((f, i) => {
        const k = kind(f.column);
        const missing = missingValue(f, k);
        return (
          <div key={i} className="grid gap-2 rounded-md border p-3 sm:grid-cols-[1fr_1fr_auto]">
            <Select value={f.column} onValueChange={(column) => set(i, { column, op: OPS[kind(column)][0], text: "" })}>
              <SelectTrigger className="w-full" aria-label={`Filter ${i + 1}: column`}><SelectValue /></SelectTrigger>
              <SelectContent>{report.columns.map((c) => <SelectItem key={c.key} value={c.key}>{c.label}</SelectItem>)}</SelectContent>
            </Select>
            <Select value={f.op} onValueChange={(op) => set(i, { ...f, op: op as FilterOp })}>
              <SelectTrigger className="w-full" aria-label={`Filter ${i + 1}: test`}><SelectValue /></SelectTrigger>
              <SelectContent>{OPS[k].map((op) => <SelectItem key={op} value={op}>{OP_LABEL[op]}</SelectItem>)}</SelectContent>
            </Select>
            <Button type="button" size="icon-sm" variant="ghost" className="justify-self-end" aria-label={`Remove filter ${i + 1}`}
                    onClick={() => onChange(filters.filter((_, j) => j !== i))}><X /></Button>
            {!NO_VALUE.includes(f.op) && (
              <div className="flex items-center gap-2 sm:col-span-2">
                <FilterInput f={f} kind={k} index={i} invalid={missing} onChange={(text) => set(i, { ...f, text })} />
                {(f.op === "last_days" || f.op === "next_days") && <span className="text-muted-foreground text-sm">days</span>}
              </div>
            )}
          </div>
        );
      })}
      {filters.length < MAX.filters && (
        <Button type="button" size="sm" variant="outline" className="justify-self-start"
                onClick={() => onChange([...filters, { column: report.columns[0].key, op: OPS[report.columns[0].kind][0], text: "" }])}>
          <Plus /> Add a filter
        </Button>
      )}
    </fieldset>
  );
}

function FilterInput({ f, kind, index, invalid, onChange }: {
  f: DraftFilter; kind: Kind; index: number; invalid: boolean; onChange: (text: string) => void;
}) {
  const label = `Filter ${index + 1}: value`;
  const cls = cn("h-8", invalid && "border-warning");
  if (f.op === "last_days" || f.op === "next_days") {
    return <Input aria-label={label} className={cn(cls, "w-28")} type="number" min={1} max={3660} step={1} value={f.text} onChange={(e) => onChange(e.target.value)} />;
  }
  if (kind === "date") return <Input aria-label={label} className={cn(cls, "w-44")} type="date" value={f.text} onChange={(e) => onChange(e.target.value)} />;
  if (kind === "integer" || kind === "number") {
    return <Input aria-label={label} className={cn(cls, "w-36")} type="number" step="any" value={f.text} onChange={(e) => onChange(e.target.value)} />;
  }
  return (
    <Input aria-label={label} className={cls} maxLength={2000} value={f.text}
           placeholder={f.op === "contains" ? "Some text" : "One value, or several separated by commas"}
           onChange={(e) => onChange(e.target.value)} />
  );
}
