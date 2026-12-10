"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Briefcase, ClipboardList, FilePlus2, Search, Sparkles, Users } from "lucide-react";

import { EmptyState, ErrorState, PageHeader, RestrictedState } from "@/components/common/states";
import { FormError, FormField } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { can } from "@/lib/permissions";
import { cn, formatDate, humanize, timeAgo } from "@/lib/utils";
import { useCancelRequisition, useCandidates, useMe, useRecruitmentSummary, useRequisitions, useVacancies } from "@/services/queries";
import type { Requisition } from "@/types/api";
import { CandidateDrawer } from "./candidate-drawer";
import { PIPELINE, RequisitionStatusBadge, SOURCE_LABEL, STAGE_LABEL, VacancyStatusBadge, formatSalary } from "./labels";
import { RequisitionDialog } from "./requisition-dialog";
import { VacancyDialog } from "./vacancy-dialog";

type Tab = "vacancies" | "requisitions" | "candidates";

export function RecruitmentPage() {
  const { data: me, isLoading } = useMe();
  const manage = can(me, "recruitment.manage");
  const allowed = manage || can(me, "recruitment.request");
  const [tab, setTab] = useState<Tab>("vacancies");
  const [raising, setRaising] = useState(false);
  const summary = useRecruitmentSummary(allowed);

  if (isLoading || !me) return <Skeleton className="h-96 rounded-xl" />;
  if (!allowed) return <Card><RestrictedState permission="recruitment.request" /></Card>;

  const tabs: { key: Tab; label: string; show: boolean }[] = [
    { key: "vacancies", label: "Vacancies", show: true },
    { key: "requisitions", label: "Requisitions", show: true },
    { key: "candidates", label: "Candidates", show: manage },
  ];
  const s = summary.data;
  const tiles = [
    { label: "Awaiting approval", value: s?.pending_requisitions, hint: "requisitions" },
    { label: "Open vacancies", value: s?.open_vacancies },
    { label: "Active candidates", value: s?.active_applications, hint: "in the pipeline" },
    { label: "Offers out", value: s?.offers_out },
    { label: "Hires this year", value: s?.hires_this_year },
  ];

  return (
    <div className="space-y-5">
      <PageHeader
        title="Recruitment"
        description={manage ? "Requisitions, vacancies and the candidate pipeline."
          : "Raise requisitions and follow hiring for the roles you manage."}
        actions={can(me, "recruitment.request") && <Button onClick={() => setRaising(true)}><FilePlus2 /> New requisition</Button>}
      />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        {tiles.map((t) => (
          <Card key={t.label} className="p-4">
            <p className="text-muted-foreground text-xs">{t.label}</p>
            {summary.isLoading ? <Skeleton className="mt-2 h-7 w-12" /> : (
              <p className="mt-1 text-2xl font-semibold tabular-nums">{t.value ?? "—"}</p>
            )}
            {t.hint && <p className="text-muted-foreground text-[11px]">{t.hint}</p>}
          </Card>
        ))}
      </div>
      <Card className="border-dashed">
        <CardContent className="flex items-start gap-3 py-4">
          <Sparkles className="text-muted-foreground mt-0.5 size-5 shrink-0" />
          <div>
            <p className="flex items-center gap-2 text-sm font-medium">AI screening assistance <Badge variant="muted">Phase 5</Badge></p>
            <p className="text-muted-foreground mt-1 text-xs">
              Not enabled. When it arrives, AI will only summarise job-related evidence. Rejecting a candidate and hiring
              stay with people: the backend refuses both from automated actors.
            </p>
          </div>
        </CardContent>
      </Card>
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
      {tab === "vacancies" && <VacanciesTab />}
      {tab === "requisitions" && <RequisitionsTab manage={manage} />}
      {tab === "candidates" && manage && <CandidatesTab />}
      <RequisitionDialog open={raising} onOpenChange={setRaising} />
    </div>
  );
}

function VacanciesTab() {
  const [status, setStatus] = useState<string | undefined>(undefined);
  const q = useVacancies(status);
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div>
          <CardTitle>Vacancies</CardTitle>
          <CardDescription>Each vacancy belongs to an approved requisition.</CardDescription>
        </div>
        <Select value={status ?? "all"} onValueChange={(v) => setStatus(v === "all" ? undefined : v)}>
          <SelectTrigger className="w-32" aria-label="Status"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All</SelectItem>
            {["draft", "open", "closed"].map((x) => <SelectItem key={x} value={x}>{humanize(x)}</SelectItem>)}
          </SelectContent>
        </Select>
      </CardHeader>
      <CardContent className="px-0">
        {q.isLoading ? <Skeleton className="mx-6 h-32" /> : q.isError ? <ErrorState message={q.error.message} onRetry={() => q.refetch()} /> :
          !q.data?.length ? (
            <EmptyState icon={Briefcase} title="No vacancies yet"
                        description="Vacancies are created from approved requisitions on the Requisitions tab." />
          ) : (
          <ul className="divide-y">
            {q.data.map((v) => {
              const active = PIPELINE.slice(0, 4).reduce((n, s) => n + (v.stage_counts[s] ?? 0), 0);
              return (
                <li key={v.id}>
                  <Link href={`/recruitment/vacancies/${v.id}`} className="hover:bg-muted/40 flex flex-col gap-3 px-6 py-4 transition-colors md:flex-row md:items-center">
                    <div className="min-w-0 flex-1">
                      <p className="flex flex-wrap items-center gap-2 font-medium">{v.title} <VacancyStatusBadge status={v.status} /></p>
                      <p className="text-muted-foreground mt-0.5 text-xs">
                        {v.requisition.reference} · {v.requisition.department?.name ?? "No department"}
                        {v.location && <> · {v.location}</>}
                        {v.requisition.hiring_manager && <> · Hiring manager {v.requisition.hiring_manager.full_name}</>}
                      </p>
                    </div>
                    <div className="flex items-center gap-4 text-xs">
                      {PIPELINE.slice(0, 4).map((s) => (
                        <span key={s} className="text-center">
                          <span className="block text-sm font-semibold tabular-nums">{v.stage_counts[s] ?? 0}</span>
                          <span className="text-muted-foreground">{STAGE_LABEL[s]}</span>
                        </span>
                      ))}
                      <span className="text-center">
                        <span className="block text-sm font-semibold tabular-nums">{v.hired}/{v.requisition.headcount}</span>
                        <span className="text-muted-foreground">Hired</span>
                      </span>
                      <span className="sr-only">{active} active candidates</span>
                    </div>
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

function RequisitionsTab({ manage }: { manage: boolean }) {
  const [status, setStatus] = useState<string | undefined>(undefined);
  const [page, setPage] = useState(1);
  const q = useRequisitions({ status, page });
  const [open, setOpen] = useState<Requisition | null>(null);
  const [vacancyFor, setVacancyFor] = useState<Requisition | null>(null);
  const pages = q.data ? Math.max(1, Math.ceil(q.data.total / 25)) : 1;
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div>
          <CardTitle>Requisitions</CardTitle>
          <CardDescription>{manage ? "All requests to hire." : "Requisitions you raised or are the hiring manager for."}</CardDescription>
        </div>
        <Select value={status ?? "all"} onValueChange={(v) => { setStatus(v === "all" ? undefined : v); setPage(1); }}>
          <SelectTrigger className="w-44" aria-label="Status"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All statuses</SelectItem>
            {["pending_approval", "approved", "filled", "rejected", "cancelled"].map((x) => (
              <SelectItem key={x} value={x}>{x === "pending_approval" ? "Awaiting approval" : humanize(x)}</SelectItem>
            ))}
          </SelectContent>
        </Select>
      </CardHeader>
      <CardContent className="px-0">
        {q.isLoading ? <Skeleton className="mx-6 h-32" /> : q.isError ? <ErrorState message={q.error.message} onRetry={() => q.refetch()} /> :
          !q.data?.items.length ? <EmptyState icon={ClipboardList} title="No requisitions" /> : (
          <Table className={q.isFetching ? "opacity-70 transition-opacity" : undefined}>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead className="pl-6">Requisition</TableHead>
                <TableHead className="hidden md:table-cell">Hiring manager</TableHead>
                <TableHead className="text-right">Hired</TableHead>
                <TableHead>Status</TableHead>
                <TableHead className="hidden lg:table-cell">Raised</TableHead>
                <TableHead className="pr-6 text-right"><span className="sr-only">Actions</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {q.data.items.map((r) => (
                <TableRow key={r.id}>
                  <TableCell className="pl-6">
                    <button type="button" onClick={() => setOpen(r)} className="text-left">
                      <span className="block font-medium hover:underline">{r.headcount} × {r.title}</span>
                      <span className="text-muted-foreground block text-xs">{r.reference} · {r.department?.name ?? "No department"}</span>
                    </button>
                  </TableCell>
                  <TableCell className="text-muted-foreground hidden md:table-cell">{r.hiring_manager?.full_name ?? "—"}</TableCell>
                  <TableCell className="text-right tabular-nums">{r.hired}/{r.headcount}</TableCell>
                  <TableCell><RequisitionStatusBadge status={r.status} /></TableCell>
                  <TableCell className="text-muted-foreground hidden lg:table-cell">
                    {r.requested_by?.full_name ?? "—"}, {timeAgo(r.created_at)}
                  </TableCell>
                  <TableCell className="pr-6 text-right">
                    {r.vacancy_id ? (
                      <Button asChild size="sm" variant="ghost"><Link href={`/recruitment/vacancies/${r.vacancy_id}`}>View vacancy</Link></Button>
                    ) : manage && r.status === "approved" ? (
                      <Button size="sm" variant="outline" onClick={() => setVacancyFor(r)}>Create vacancy</Button>
                    ) : null}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
        {pages > 1 && (
          <div className="flex items-center justify-between border-t px-4 pt-3 text-sm">
            <span className="text-muted-foreground">Page {page} of {pages}</span>
            <div className="flex gap-2">
              <Button size="sm" variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button>
              <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</Button>
            </div>
          </div>
        )}
      </CardContent>
      <RequisitionDetail req={open} onClose={() => setOpen(null)} />
      <VacancyDialog requisition={vacancyFor} onClose={() => setVacancyFor(null)} />
    </Card>
  );
}

function RequisitionDetail({ req, onClose }: { req: Requisition | null; onClose: () => void }) {
  const cancel = useCancelRequisition();
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const close = () => { setCancelling(false); setReason(""); cancel.reset(); onClose(); };
  const salary = req ? formatSalary(req.salary_min, req.salary_max, req.salary_currency) : null;
  return (
    <Dialog open={!!req} onOpenChange={(v) => !v && close()}>
      <DialogContent className="sm:max-w-xl">
        {req && (
          <div className="grid gap-4">
            <DialogHeader>
              <DialogTitle className="flex flex-wrap items-center gap-2">{req.reference}: {req.headcount} × {req.title} <RequisitionStatusBadge status={req.status} /></DialogTitle>
              <DialogDescription>Raised by {req.requested_by?.full_name ?? "—"} on {formatDate(req.created_at)}</DialogDescription>
            </DialogHeader>
            <dl className="grid grid-cols-2 gap-3 text-sm">
              <div><dt className="text-muted-foreground text-xs">Department</dt><dd>{req.department?.name ?? "—"}</dd></div>
              <div><dt className="text-muted-foreground text-xs">Hiring manager</dt><dd>{req.hiring_manager?.full_name ?? "—"}</dd></div>
              <div><dt className="text-muted-foreground text-xs">Employment type</dt><dd>{humanize(req.employment_type)}</dd></div>
              <div><dt className="text-muted-foreground text-xs">Location</dt><dd>{req.location ?? "—"}</dd></div>
              <div><dt className="text-muted-foreground text-xs">Salary range</dt><dd>{salary ?? "—"}</dd></div>
              <div><dt className="text-muted-foreground text-xs">Target start</dt><dd>{req.target_start_date ? formatDate(req.target_start_date) : "—"}</dd></div>
              <div><dt className="text-muted-foreground text-xs">Hired</dt><dd className="tabular-nums">{req.hired} of {req.headcount}</dd></div>
            </dl>
            <div>
              <p className="text-muted-foreground text-xs">Justification</p>
              <p className="mt-1 text-sm whitespace-pre-wrap">{req.justification}</p>
            </div>
            {req.decision_note && (
              <div className="bg-muted/60 rounded-md px-3 py-2 text-sm">
                <span className="text-muted-foreground text-xs">Decision note: </span>{req.decision_note}
              </div>
            )}
            {req.status === "pending_approval" && (
              <p className="text-muted-foreground text-xs">Waiting for a decision in the <Link className="text-primary hover:underline" href="/command-centre#approvals">Approval Centre</Link>.</p>
            )}
            {cancelling && (
              <form id="cancel-req" onSubmit={(e) => { e.preventDefault(); cancel.mutate({ id: req.id, reason: reason.trim() }, { onSuccess: close }); }}>
                <FormField label="Reason for cancelling" htmlFor="rq-cancel" required>
                  <Input id="rq-cancel" required minLength={3} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} />
                </FormField>
              </form>
            )}
            <FormError message={cancel.error?.message} />
            <DialogFooter>
              {req.can_cancel && !cancelling && <Button variant="outline" className="mr-auto" onClick={() => setCancelling(true)}>Cancel requisition…</Button>}
              {cancelling && <Button type="submit" form="cancel-req" variant="destructive" disabled={cancel.isPending}>{cancel.isPending ? "Cancelling…" : "Confirm cancellation"}</Button>}
              <Button variant={cancelling ? "outline" : "default"} onClick={close}>Close</Button>
            </DialogFooter>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

function CandidatesTab() {
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<string | null>(null);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(q), 250);
    return () => clearTimeout(t);
  }, [q]);
  const list = useCandidates(debounced, page);
  const pages = list.data ? Math.max(1, Math.ceil(list.data.total / 25)) : 1;
  return (
    <Card>
      <CardHeader className="flex-col items-stretch gap-3 sm:flex-row sm:items-start">
        <div className="flex-1">
          <CardTitle>Candidates</CardTitle>
          <CardDescription>Everyone who has applied, across all vacancies. Contact details are visible to recruiters only.</CardDescription>
        </div>
        <div className="relative sm:w-72">
          <Search className="text-muted-foreground absolute top-1/2 left-3 size-4 -translate-y-1/2" />
          <Input value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} placeholder="Search name, email or location"
                 className="pl-9" aria-label="Search candidates" />
        </div>
      </CardHeader>
      <CardContent className="px-0">
        {list.isLoading ? <Skeleton className="mx-6 h-32" /> : list.isError ? <ErrorState message={list.error.message} onRetry={() => list.refetch()} /> :
          !list.data?.items.length ? <EmptyState icon={Users} title={debounced ? "No matching candidates" : "No candidates yet"}
                                                  description={debounced ? undefined : "Candidates are added from a vacancy's pipeline."} /> : (
          <Table className={list.isFetching ? "opacity-70 transition-opacity" : undefined}>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead className="pl-6">Candidate</TableHead>
                <TableHead className="hidden md:table-cell">Location</TableHead>
                <TableHead>Source</TableHead>
                <TableHead className="hidden sm:table-cell pr-6">Added</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {list.data.items.map((c) => (
                <TableRow key={c.id} className="cursor-pointer" onClick={() => setSelected(c.id)}>
                  <TableCell className="pl-6">
                    <button type="button" className="text-left" onClick={() => setSelected(c.id)}>
                      <span className="block font-medium">{c.full_name}</span>
                      <span className="text-muted-foreground block text-xs">{c.email}</span>
                    </button>
                  </TableCell>
                  <TableCell className="text-muted-foreground hidden md:table-cell">{c.location ?? "—"}</TableCell>
                  <TableCell>{SOURCE_LABEL[c.source]}</TableCell>
                  <TableCell className="text-muted-foreground hidden pr-6 sm:table-cell">{formatDate(c.created_at)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
        {pages > 1 && (
          <div className="flex items-center justify-between border-t px-4 pt-3 text-sm">
            <span className="text-muted-foreground">Page {page} of {pages}</span>
            <div className="flex gap-2">
              <Button size="sm" variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button>
              <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</Button>
            </div>
          </div>
        )}
      </CardContent>
      <CandidateDrawer candidateId={selected} onClose={() => setSelected(null)} />
    </Card>
  );
}
