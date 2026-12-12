"use client";

import { useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Archive, CheckCheck, Download, FilePlus2, FileText, Link2Off, Pencil, Plus, Search, Trash2, Upload, Users, Wand2 } from "lucide-react";

import { EmptyState, ErrorState, PageHeader, RestrictedState } from "@/components/common/states";
import { EmployeePicker, type PickedEmployee } from "@/components/forms/employee-picker";
import { FormError } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { downloadUrl } from "@/lib/api";
import { can } from "@/lib/permissions";
import { cn, formatDate } from "@/lib/utils";
import {
  useAcknowledge, useDirectReports, useDocTemplates, useDocuments, useDocumentsSummary, useMe, useTemplateActive,
} from "@/services/queries";
import type { DocTemplate, HRDocument } from "@/types/api";
import { AckDialog, DeleteDialog, GenerateDialog, TemplateDialog, UploadDialog, type UploadTarget } from "./dialogs";
import { CATEGORIES, CATEGORY_LABEL, VisibilityBadge, formatBytes } from "./labels";
import { PolicyLibrary } from "./library";

type Tab = "mine" | "company" | "library" | "employees" | "templates";

export function DocumentsPage() {
  const { data: me, isLoading } = useMe();
  const manage = can(me, "documents.manage");
  const allowed = manage || can(me, "documents.access");
  const summary = useDocumentsSummary(allowed);
  const reports = useDirectReports(me?.employee_id ?? "");
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const [upload, setUpload] = useState<UploadTarget | null>(null);
  const [deleting, setDeleting] = useState<HRDocument | null>(null);
  const [acks, setAcks] = useState<HRDocument | null>(null);

  if (isLoading || !me) return <Skeleton className="h-96 rounded-xl" />;
  if (!allowed) return <Card><RestrictedState permission="documents.access" /></Card>;
  const linked = !!me.employee_id;
  const hasTeam = (reports.data?.length ?? 0) > 0;
  const tabs: { key: Tab; label: string; show: boolean }[] = [
    { key: "mine", label: "My documents", show: linked },
    { key: "company", label: "Company", show: true },
    { key: "library", label: "Policy library", show: true },
    { key: "employees", label: manage ? "Employee records" : "My team", show: manage || hasTeam },
    { key: "templates", label: "Letter templates", show: manage },
  ];
  const visible = tabs.filter((t) => t.show).map((t) => t.key);
  const requested = params.get("tab") as Tab | null;
  const tab: Tab = requested && visible.includes(requested) ? requested : visible[0];
  const setTab = (t: Tab) => router.replace(`${pathname}?tab=${t}`, { scroll: false });
  const s = summary.data;
  const rowProps = { manage, onDelete: setDeleting, onAcks: setAcks };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Documents"
        description={manage ? "Employee records, company documents, the policy library and letter templates." : "Your documents, the company's, and a search of company policies."}
        actions={
          <>
            {linked && <Button variant="outline" onClick={() => setUpload({ kind: "mine" })}><Upload /> Upload to my record</Button>}
            {manage && <Button onClick={() => setUpload({ kind: "employee", employee: null })}><FilePlus2 /> Upload for an employee</Button>}
          </>
        }
      />
      {!linked && (
        <Card><EmptyState icon={Link2Off} title="Your account isn't linked to an employee record"
                           description="You can see company documents and manage others', but you have no record of your own." /></Card>
      )}
      <div className="grid grid-cols-3 gap-3">
        {[
          { label: "My documents", value: s?.my_documents, show: linked },
          { label: "To acknowledge", value: s?.to_acknowledge, warn: !!s?.to_acknowledge, show: linked, onClick: () => setTab(linked ? "mine" : "company") },
          { label: manage ? "Expiring within 60 days" : "Mine expiring within 60 days", value: s?.expiring_soon, warn: !!s?.expiring_soon, show: true },
        ].filter((t) => t.show).map((t) => (
          <Card key={t.label} className="p-4">
            <p className="text-muted-foreground text-xs">{t.label}</p>
            {summary.isLoading ? <Skeleton className="mt-2 h-7 w-12" /> : (
              <p className={cn("mt-1 text-2xl font-semibold tabular-nums", t.warn && "text-destructive")}>{t.value ?? "—"}</p>
            )}
          </Card>
        ))}
      </div>
      <div className="border-b" role="tablist">
        <div className="-mb-px flex gap-1 overflow-x-auto">
          {tabs.filter((t) => t.show).map((t) => (
            <button key={t.key} role="tab" aria-selected={tab === t.key} onClick={() => setTab(t.key)}
                    className={cn("border-b-2 px-3 py-2 text-sm whitespace-nowrap transition-colors",
                      tab === t.key ? "border-primary text-foreground font-medium" : "text-muted-foreground hover:text-foreground border-transparent")}>
              {t.label}
            </button>
          ))}
        </div>
      </div>
      {tab === "mine" && <MyDocuments {...rowProps} />}
      {tab === "company" && <CompanyDocuments {...rowProps} onPublish={() => setUpload({ kind: "company" })} />}
      {tab === "library" && <PolicyLibrary manage={manage} />}
      {tab === "employees" && (
        <EmployeeDocuments {...rowProps} reports={(reports.data ?? []).map((r) => ({ id: r.id, full_name: r.full_name, job_title: r.job_title }))}
                           initialEmployee={params.get("employee")}
                           onUpload={(employee) => setUpload({ kind: "employee", employee })} />
      )}
      {tab === "templates" && manage && <Templates />}

      <UploadDialog target={upload} manage={manage} onClose={() => setUpload(null)} />
      <DeleteDialog doc={deleting} onClose={() => setDeleting(null)} />
      <AckDialog doc={acks} onClose={() => setAcks(null)} />
    </div>
  );
}

// --- Rows ----------------------------------------------------------------------------------

type RowProps = { manage: boolean; onDelete: (d: HRDocument) => void; onAcks: (d: HRDocument) => void };

function DocumentRow({ d, showWho, manage, onDelete, onAcks }: RowProps & { d: HRDocument; showWho: boolean }) {
  const ack = useAcknowledge();
  const meta = [
    CATEGORY_LABEL[d.category],
    `${d.filename} · ${formatBytes(d.size_bytes)}`,
    d.template_name ? `Generated from ${d.template_name}` : null,
    `${d.uploaded_by ? `Added by ${d.uploaded_by}` : "Added"} ${formatDate(d.created_at)}`,
  ].filter(Boolean);
  return (
    <li className="grid gap-2 px-6 py-3.5 sm:grid-cols-[1fr_auto] sm:items-start">
      <div className="flex min-w-0 gap-3">
        <FileText className="text-muted-foreground mt-0.5 size-5 shrink-0" />
        <div className="min-w-0 space-y-1">
          <p className="flex flex-wrap items-center gap-2 text-sm">
            {showWho && d.employee && <span className="font-medium">{d.employee.full_name}</span>}
            <span className={showWho && d.employee ? "" : "font-medium"}>{d.title}</span>
            <VisibilityBadge v={d.visibility} />
            {d.expires_on && (
              <Badge variant={d.expired ? "destructive" : "outline"}>{d.expired ? "Expired" : "Expires"} {formatDate(d.expires_on)}</Badge>
            )}
            {d.requires_acknowledgement && d.acknowledged_at && <Badge variant="success">Acknowledged {formatDate(d.acknowledged_at)}</Badge>}
            {d.can_acknowledge && <Badge variant="warning">Please acknowledge</Badge>}
            {d.in_library && <Badge variant="muted">In policy library</Badge>}
          </p>
          <p className="text-muted-foreground text-xs">{meta.join(" · ")}</p>
          {d.description && <p className="text-xs">{d.description}</p>}
          <FormError message={ack.error?.message} />
        </div>
      </div>
      <div className="flex flex-wrap gap-2 sm:justify-end">
        <Button size="sm" variant="outline" asChild>
          <a href={downloadUrl(`/documents/${d.id}/download`)} download><Download /> Download</a>
        </Button>
        {d.can_acknowledge && (
          <Button size="sm" disabled={ack.isPending} onClick={() => ack.mutate(d.id)}><CheckCheck /> I&apos;ve read it</Button>
        )}
        {manage && d.requires_acknowledgement && (
          <Button size="sm" variant="ghost" onClick={() => onAcks(d)}><Users /> Who&apos;s read it</Button>
        )}
        {d.can_delete && <Button size="icon-sm" variant="ghost" aria-label={`Delete ${d.title}`} onClick={() => onDelete(d)}><Trash2 /></Button>}
      </div>
    </li>
  );
}

function DocumentList({ q, showWho, empty, ...rowProps }: RowProps & { q: ReturnType<typeof useDocuments>; showWho: boolean; empty: React.ReactNode }) {
  if (q.isLoading) return <div className="space-y-2 px-6 pb-6">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-14" />)}</div>;
  if (q.isError) return <ErrorState message={q.error.message} onRetry={() => q.refetch()} />;
  if (!q.data!.items.length) return <>{empty}</>;
  return (
    <>
      <ul className="divide-y border-t">{q.data!.items.map((d) => <DocumentRow key={d.id} d={d} showWho={showWho} {...rowProps} />)}</ul>
      {q.data!.total > q.data!.items.length && (
        <p className="text-muted-foreground border-t px-6 py-3 text-xs">Showing the newest {q.data!.items.length} of {q.data!.total}. Search to narrow it down.</p>
      )}
    </>
  );
}

function Filters({ q, setQ, category, setCategory, children }: {
  q: string; setQ: (v: string) => void; category: string; setCategory: (v: string) => void; children?: React.ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <div className="relative w-56">
        <Search className="text-muted-foreground absolute top-2.5 left-2.5 size-4" />
        <Input aria-label="Search documents" placeholder="Search" className="pl-8" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <Select value={category} onValueChange={setCategory}>
        <SelectTrigger className="w-44" aria-label="Category"><SelectValue /></SelectTrigger>
        <SelectContent>
          <SelectItem value="all">All categories</SelectItem>
          {CATEGORIES.map((c) => <SelectItem key={c} value={c}>{CATEGORY_LABEL[c]}</SelectItem>)}
        </SelectContent>
      </Select>
      {children}
    </div>
  );
}

function MyDocuments(props: RowProps) {
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("all");
  const docs = useDocuments({ scope: "mine", q, category: category === "all" ? undefined : category });
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div className="min-w-64 flex-1">
          <CardTitle>My documents</CardTitle>
          <CardDescription>Documents on your employee record that you can see. HR may also hold HR-only notes.</CardDescription>
        </div>
        <Filters q={q} setQ={setQ} category={category} setCategory={setCategory} />
      </CardHeader>
      <DocumentList q={docs} showWho={false} {...props}
                    empty={<EmptyState icon={FileText} title="No documents" description="Contracts, letters and certificates on your record appear here." />} />
    </Card>
  );
}

function CompanyDocuments({ onPublish, ...props }: RowProps & { onPublish: () => void }) {
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("all");
  const docs = useDocuments({ scope: "company", q, category: category === "all" ? undefined : category });
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div className="min-w-64 flex-1">
          <CardTitle>Company documents</CardTitle>
          <CardDescription>Policies and information for everyone. Some ask you to confirm you&apos;ve read them.</CardDescription>
        </div>
        <Filters q={q} setQ={setQ} category={category} setCategory={setCategory}>
          {props.manage && <Button size="sm" onClick={onPublish}><Plus /> Publish</Button>}
        </Filters>
      </CardHeader>
      <DocumentList q={docs} showWho={false} {...props}
                    empty={<EmptyState icon={FileText} title="No company documents" description={props.manage ? "Publish the handbook or a policy." : "HR hasn't published any yet."} />} />
    </Card>
  );
}

function EmployeeDocuments({ reports, initialEmployee, onUpload, ...props }: RowProps & {
  reports: PickedEmployee[]; initialEmployee: string | null; onUpload: (e: PickedEmployee | null) => void;
}) {
  const [picked, setPicked] = useState<PickedEmployee | null>(null);
  const [reportId, setReportId] = useState(initialEmployee ?? reports[0]?.id ?? "");
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("all");
  const [expiring, setExpiring] = useState(false);
  const employeeId = props.manage ? picked?.id ?? initialEmployee ?? undefined : reportId;
  const docs = useDocuments({
    scope: employeeId ? "employee" : "all", employee_id: employeeId, q, expiring: expiring || undefined,
    category: category === "all" ? undefined : category,
  }, props.manage || !!employeeId);
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div className="min-w-64 flex-1">
          <CardTitle>{props.manage ? "Employee records" : "My team"}</CardTitle>
          <CardDescription>
            {props.manage ? "Every employee's documents. Downloads are recorded in the audit trail."
              : "Documents your direct reports' records share with their manager."}
          </CardDescription>
        </div>
        <Filters q={q} setQ={setQ} category={category} setCategory={setCategory}>
          {props.manage ? (
            <div className="w-56"><EmployeePicker id="ed-person" value={picked} onChange={setPicked} placeholder="All employees" /></div>
          ) : (
            <Select value={reportId} onValueChange={setReportId}>
              <SelectTrigger className="w-52" aria-label="Team member"><SelectValue placeholder="Choose a person" /></SelectTrigger>
              <SelectContent>{reports.map((r) => <SelectItem key={r.id} value={r.id}>{r.full_name}</SelectItem>)}</SelectContent>
            </Select>
          )}
          <label className="text-muted-foreground flex items-center gap-2 text-sm">
            <input type="checkbox" className="accent-primary size-4" checked={expiring} onChange={(e) => setExpiring(e.target.checked)} /> Expiring within 60 days
          </label>
          {props.manage && <Button size="sm" onClick={() => onUpload(picked)}><Upload /> Upload</Button>}
        </Filters>
      </CardHeader>
      <DocumentList q={docs} showWho={!employeeId} {...props}
                    empty={<EmptyState icon={FileText} title="No documents" description={expiring ? "Nothing expires within 60 days." : "Nothing matches."} />} />
    </Card>
  );
}

// --- Templates -----------------------------------------------------------------------------

function Templates() {
  const [archived, setArchived] = useState(false);
  const q = useDocTemplates(archived);
  const active = useTemplateActive();
  const [editing, setEditing] = useState<DocTemplate | "new" | null>(null);
  const [generating, setGenerating] = useState<DocTemplate | null>(null);
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div className="min-w-64 flex-1">
          <CardTitle>Letter templates</CardTitle>
          <CardDescription>Generate employment letters as PDFs from an employee&apos;s record. A person in HR checks the preview and generates each one.</CardDescription>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <label className="text-muted-foreground flex items-center gap-2 text-sm">
            <input type="checkbox" className="accent-primary size-4" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> Show archived
          </label>
          <Button size="sm" onClick={() => setEditing("new")}><Plus /> New template</Button>
        </div>
      </CardHeader>
      {q.isLoading ? <Skeleton className="mx-6 mb-6 h-24" /> : q.isError ? <ErrorState message={q.error.message} onRetry={() => q.refetch()} />
        : !q.data!.length ? <EmptyState icon={Wand2} title="No templates" description="Add one for letters you write often." />
        : (
          <ul className="divide-y border-t">
            {q.data!.map((t) => (
              <li key={t.id} className={cn("grid gap-2 px-6 py-3.5 sm:grid-cols-[1fr_auto] sm:items-start", !t.is_active && "opacity-70")}>
                <div className="min-w-0 space-y-1">
                  <p className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="font-medium">{t.name}</span>
                    <Badge variant="outline">{CATEGORY_LABEL[t.category]}</Badge>
                    {!t.is_active && <Badge variant="muted">Archived</Badge>}
                  </p>
                  {t.description && <p className="text-muted-foreground text-xs">{t.description}</p>}
                  <p className="text-muted-foreground text-xs">Uses {t.placeholders.length ? t.placeholders.join(", ") : "no placeholders"} · updated {formatDate(t.updated_at)}</p>
                </div>
                <div className="flex flex-wrap gap-2 sm:justify-end">
                  {t.is_active && <Button size="sm" onClick={() => setGenerating(t)}><Wand2 /> Generate</Button>}
                  <Button size="icon-sm" variant="ghost" aria-label={`Edit ${t.name}`} onClick={() => setEditing(t)}><Pencil /></Button>
                  <Button size="icon-sm" variant="ghost" aria-label={`${t.is_active ? "Archive" : "Restore"} ${t.name}`} disabled={active.isPending}
                          onClick={() => active.mutate({ id: t.id, active: !t.is_active })}><Archive /></Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      <FormError message={active.error?.message} />
      <TemplateDialog template={editing} onClose={() => setEditing(null)} />
      <GenerateDialog template={generating} onClose={() => setGenerating(null)} />
    </Card>
  );
}
