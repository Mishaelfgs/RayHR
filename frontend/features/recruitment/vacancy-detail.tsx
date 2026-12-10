"use client";

import { useState } from "react";
import Link from "next/link";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, Lock, Pencil, UserPlus } from "lucide-react";

import { EmptyState, ErrorState } from "@/components/common/states";
import { FormError } from "@/components/forms/form-field";
import { Avatar } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api";
import { cn, formatDate, timeAgo } from "@/lib/utils";
import { useApplications, useVacancy, useVacancyStatus } from "@/services/queries";
import type { Application, ApplicationStage } from "@/types/api";
import { AddCandidateDialog } from "./add-candidate-dialog";
import { ApplicationDrawer } from "./application-drawer";
import { CLOSED, PIPELINE, STAGE_LABEL, StageBadge, VacancyStatusBadge } from "./labels";
import { VacancyDialog } from "./vacancy-dialog";

export function VacancyDetailRoute() {
  const { id } = useParams<{ id: string }>();
  return <VacancyDetail id={id} />;
}

function VacancyDetail({ id }: { id: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const selected = params.get("application");
  const select = (appId: string | null) =>
    router.replace(appId ? `${pathname}?application=${appId}` : pathname, { scroll: false });

  const vac = useVacancy(id);
  const apps = useApplications(id);
  const status = useVacancyStatus();
  const [editing, setEditing] = useState(false);
  const [adding, setAdding] = useState(false);
  const [showClosed, setShowClosed] = useState(false);

  if (vac.isLoading) return <div className="space-y-4"><Skeleton className="h-32 rounded-xl" /><Skeleton className="h-96 rounded-xl" /></div>;
  if (vac.error) {
    return vac.error instanceof ApiError && vac.error.status === 404 ? (
      <Card><EmptyState icon={Lock} title="Vacancy not found" description="It doesn't exist or isn't one you can see.">
        <Button asChild variant="outline" size="sm"><Link href="/recruitment">Back to recruitment</Link></Button>
      </EmptyState></Card>
    ) : <Card><ErrorState message={vac.error.message} onRetry={() => vac.refetch()} /></Card>;
  }
  const v = vac.data!;
  const byStage = (s: ApplicationStage) => (apps.data ?? []).filter((a) => a.stage === s);
  const closedApps = (apps.data ?? []).filter((a) => CLOSED.includes(a.stage));
  const filled = v.hired >= v.requisition.headcount;

  return (
    <div className="space-y-4">
      <Button asChild variant="ghost" size="sm" className="-ml-2"><Link href="/recruitment"><ArrowLeft /> Recruitment</Link></Button>
      <Card className="p-5">
        <div className="flex flex-col gap-4 md:flex-row md:items-start">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-xl font-semibold tracking-tight">{v.title}</h1>
              <VacancyStatusBadge status={v.status} />
            </div>
            <p className="text-muted-foreground mt-1 text-sm">
              {v.requisition.reference} · {v.requisition.department?.name ?? "No department"}
              {v.location && <> · {v.location}</>}
              {v.requisition.hiring_manager && <> · Hiring manager {v.requisition.hiring_manager.full_name}</>}
            </p>
            <p className="text-muted-foreground mt-1 text-xs">
              Hired {v.hired} of {v.requisition.headcount}
              {v.opened_at && <> · opened {formatDate(v.opened_at)}</>}
              {v.closes_on && <> · closing date {formatDate(v.closes_on)}</>}
              {v.closed_at && <> · closed {formatDate(v.closed_at)}</>}
            </p>
          </div>
          {v.can_manage && (
            <div className="flex flex-wrap gap-2">
              {v.status !== "closed" && <Button size="sm" variant="outline" onClick={() => setEditing(true)}><Pencil /> Edit</Button>}
              {v.status === "open" && <Button size="sm" onClick={() => setAdding(true)}><UserPlus /> Add candidate</Button>}
              {v.status === "open" ? (
                <Button size="sm" variant="outline" disabled={status.isPending} onClick={() => status.mutate({ id: v.id, action: "close" })}>Close vacancy</Button>
              ) : !filled && v.requisition.status === "approved" ? (
                <Button size="sm" disabled={status.isPending} onClick={() => status.mutate({ id: v.id, action: "open" })}>
                  {v.status === "draft" ? "Open vacancy" : "Reopen vacancy"}
                </Button>
              ) : null}
            </div>
          )}
        </div>
        <FormError message={status.error?.message} />
        {v.status === "draft" && v.can_manage && (
          <p className="bg-muted/60 text-muted-foreground mt-4 rounded-md px-3 py-2 text-xs">
            Draft: open the vacancy to start adding candidates. Opening records it as open in RayHR; publishing to job boards
            is not built yet.
          </p>
        )}
        {filled && closedApps.length + (apps.data ?? []).filter((a) => a.stage !== "hired" && !CLOSED.includes(a.stage)).length > 0 && v.can_manage && (
          <p className="bg-muted/60 text-muted-foreground mt-4 rounded-md px-3 py-2 text-xs">
            All positions are filled. Remaining candidates were not rejected automatically: close out each application
            with a reason so candidates hear back.
          </p>
        )}
      </Card>

      <div className="overflow-x-auto pb-2">
        <div className="grid min-w-[60rem] grid-cols-5 gap-3">
          {PIPELINE.map((stage) => {
            const items = byStage(stage);
            return (
              <section key={stage} aria-label={`${STAGE_LABEL[stage]} column`} className="bg-muted/40 flex flex-col rounded-xl border">
                <header className="flex items-center justify-between px-3 py-2.5">
                  <h2 className="text-sm font-medium">{STAGE_LABEL[stage]}</h2>
                  <span className="text-muted-foreground text-xs tabular-nums">{items.length}</span>
                </header>
                <div className="flex flex-1 flex-col gap-2 px-2 pb-2">
                  {apps.isLoading ? <Skeleton className="h-16" /> : items.length === 0 ? (
                    <p className="text-muted-foreground px-1 py-4 text-center text-xs">No one here</p>
                  ) : items.map((a) => <AppCard key={a.id} a={a} active={a.id === selected} onClick={() => select(a.id)} />)}
                </div>
              </section>
            );
          })}
        </div>
      </div>
      {apps.isError && <Card><ErrorState message={apps.error.message} onRetry={() => apps.refetch()} /></Card>}

      <Card>
        <CardHeader className={cn("items-center", !showClosed && "pb-5")}>
          <CardTitle>Closed applications ({closedApps.length})</CardTitle>
          {closedApps.length > 0 && <Button size="sm" variant="ghost" onClick={() => setShowClosed(!showClosed)}>{showClosed ? "Hide" : "Show"}</Button>}
        </CardHeader>
        {showClosed && (
          <CardContent>
            <ul className="divide-y">
              {closedApps.map((a) => (
                <li key={a.id}>
                  <button type="button" onClick={() => select(a.id)} className="hover:bg-muted/40 flex w-full items-center gap-3 px-1 py-2.5 text-left">
                    <span className="min-w-0 flex-1">
                      <span className="block text-sm font-medium">{a.candidate.full_name}</span>
                      {a.rejection_reason && <span className="text-muted-foreground block truncate text-xs">{a.rejection_reason}</span>}
                    </span>
                    <StageBadge stage={a.stage} />
                  </button>
                </li>
              ))}
            </ul>
          </CardContent>
        )}
      </Card>

      <Card>
        <CardHeader><CardTitle>Job description</CardTitle></CardHeader>
        <CardContent className="space-y-4 text-sm">
          <p className="whitespace-pre-wrap">{v.description}</p>
          {v.requirements && <div><h3 className="mb-1 font-medium">Requirements</h3><p className="whitespace-pre-wrap">{v.requirements}</p></div>}
        </CardContent>
      </Card>

      <ApplicationDrawer applicationId={selected} vacancy={v} onClose={() => select(null)} />
      {v.can_manage && <VacancyDialog vacancy={editing ? v : null} onClose={() => setEditing(false)} />}
      {v.can_manage && <AddCandidateDialog vacancyId={v.id} open={adding} onOpenChange={setAdding} onAdded={(appId) => select(appId)} />}
    </div>
  );
}

function AppCard({ a, active, onClick }: { a: Application; active: boolean; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick}
            className={cn("bg-card hover:border-primary/50 flex items-center gap-2.5 rounded-lg border p-2.5 text-left shadow-xs transition-colors",
              active && "border-primary ring-primary/20 ring-2")}>
      <Avatar name={a.candidate.full_name} className="size-7 text-[10px]" />
      <span className="min-w-0">
        <span className="block truncate text-sm font-medium">{a.candidate.full_name}</span>
        <span className="text-muted-foreground block truncate text-xs">{timeAgo(a.stage_changed_at)}</span>
      </span>
    </button>
  );
}
