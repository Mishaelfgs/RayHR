"use client";

import { useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { CalendarRange, ClipboardCheck, Plus, Sparkles, Target } from "lucide-react";

import { EmptyState, ErrorState, PageHeader, RestrictedState } from "@/components/common/states";
import { FormError } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { can } from "@/lib/permissions";
import { cn, formatDate, timeAgo } from "@/lib/utils";
import { useCycleAction, useCycles, useDirectReports, useGoals, useMe, usePerformanceSummary, useReviews } from "@/services/queries";
import type { CurrentUser, GoalStatus, PerformanceCycle } from "@/types/api";
import { CycleDialog } from "./cycle-dialog";
import { GoalDialog } from "./goal-dialog";
import { GoalDrawer } from "./goal-drawer";
import {
  CycleStatusBadge, GOAL_LABEL, GOAL_STATUSES, GoalStatusBadge, ProgressBar, RATINGS, REVIEW_LABEL, REVIEW_STEPS, ReviewStatusBadge,
} from "./labels";

type Tab = "goals" | "reviews" | "cycles";

function Segments<T extends string>({ value, options, onChange, label }: {
  value: T; options: { key: T; label: string }[]; onChange: (v: T) => void; label: string;
}) {
  return (
    <div className="bg-muted inline-flex w-fit rounded-lg p-1 text-sm" role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <button key={o.key} type="button" role="radio" aria-checked={value === o.key} onClick={() => onChange(o.key)}
                className={cn("rounded-md px-3 py-1", value === o.key ? "bg-card font-medium shadow-xs" : "text-muted-foreground")}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function PerformancePage() {
  const { data: me, isLoading } = useMe();
  const manage = can(me, "performance.manage");
  const allowed = manage || can(me, "performance.participate");
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const requested = params.get("tab") as Tab | null;
  const tab: Tab = requested === "reviews" || (requested === "cycles" && manage) ? requested : "goals";
  const setTab = (t: Tab, extra = "") => router.replace(`${pathname}?tab=${t}${extra}`, { scroll: false });
  const summary = usePerformanceSummary(allowed);
  const reports = useDirectReports(me?.employee_id ?? "");
  const [newGoal, setNewGoal] = useState(false);

  if (isLoading || !me) return <Skeleton className="h-96 rounded-xl" />;
  if (!allowed) return <Card><RestrictedState permission="performance.participate" /></Card>;
  const s = summary.data;
  const canSetGoals = !!me.employee_id || manage;

  const tiles = [
    { label: "Active cycle", value: s?.active_cycle?.name ?? "None", small: true,
      hint: s?.active_cycle ? `${formatDate(s.active_cycle.starts_on)} – ${formatDate(s.active_cycle.ends_on)}` : undefined },
    { label: "My review", value: s?.my_review ? REVIEW_LABEL[s.my_review.status] : "—", small: true,
      href: s?.my_review ? `/performance/reviews/${s.my_review.id}` : undefined,
      hint: s?.reviews_to_acknowledge ? "Ready for you to read" : undefined },
    { label: "Reviews to write", value: s?.reviews_to_write, hint: "as a reviewer" },
    { label: "My open goals", value: s?.open_goals, hint: s?.team_open_goals ? `${s.team_open_goals} across your team` : undefined },
    { label: "Goals at risk", value: s?.goals_at_risk, hint: manage ? "organisation-wide" : "yours and your team's" },
  ];

  return (
    <div className="space-y-5">
      <PageHeader
        title="Performance"
        description={manage ? "Review cycles, every review and goal across the organisation." : "Your goals and reviews, and your team's."}
        actions={canSetGoals && <Button onClick={() => setNewGoal(true)}><Plus /> New goal</Button>}
      />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        {tiles.map((t) => {
          const body = (
            <>
              <p className="text-muted-foreground text-xs">{t.label}</p>
              {summary.isLoading ? <Skeleton className="mt-2 h-7 w-16" /> : (
                <p className={cn("mt-1 font-semibold", t.small ? "truncate text-base leading-7" : "text-2xl tabular-nums")}>{t.value ?? "—"}</p>
              )}
              {t.hint && <p className="text-muted-foreground truncate text-[11px]">{t.hint}</p>}
            </>
          );
          return t.href ? (
            <Card key={t.label} className="hover:border-primary/50 p-4 transition-colors"><Link href={t.href} className="block">{body}</Link></Card>
          ) : <Card key={t.label} className="p-4">{body}</Card>;
        })}
      </div>
      <Card className="border-dashed">
        <CardContent className="flex items-start gap-3 py-4">
          <Sparkles className="text-muted-foreground mt-0.5 size-5 shrink-0" />
          <div>
            <p className="flex items-center gap-2 text-sm font-medium">AI drafting assistance <Badge variant="muted">Phase 5</Badge></p>
            <p className="text-muted-foreground mt-1 text-xs">
              Not enabled. When it arrives, AI may help summarise documented evidence. Ratings stay a human judgement:
              RayHR never calculates or suggests one, and the backend refuses ratings from automated actors.
            </p>
          </div>
        </CardContent>
      </Card>
      <div className="border-b" role="tablist">
        <div className="-mb-px flex gap-1 overflow-x-auto">
          {([["goals", "Goals"], ["reviews", "Reviews"], ...(manage ? [["cycles", "Cycles"]] : [])] as [Tab, string][]).map(([key, label]) => (
            <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
                    className={cn("border-b-2 px-3 py-2 text-sm whitespace-nowrap transition-colors",
                      tab === key ? "border-primary text-foreground font-medium" : "text-muted-foreground hover:text-foreground border-transparent")}>
              {label}
            </button>
          ))}
        </div>
      </div>
      {tab === "goals" && <GoalsTab me={me} manage={manage} />}
      {tab === "reviews" && <ReviewsTab manage={manage} initialCycle={params.get("cycle")} />}
      {tab === "cycles" && manage && <CyclesTab onShowReviews={(id) => setTab("reviews", `&cycle=${id}`)} />}
      <GoalDialog open={newGoal} canChooseOwner={manage || (reports.data?.length ?? 0) > 0} defaultCycleId={s?.active_cycle?.id ?? null}
                  onClose={() => setNewGoal(false)} />
    </div>
  );
}

// --- Goals ---------------------------------------------------------------------------------

function GoalsTab({ me, manage }: { me: CurrentUser; manage: boolean }) {
  type Who = "mine" | "team" | "everyone";
  const [who, setWho] = useState<Who>(me.employee_id ? "mine" : "everyone");
  const [status, setStatus] = useState<GoalStatus | undefined>(undefined);
  const [selected, setSelected] = useState<string | null>(null);
  const q = useGoals({ mine: who === "mine" || undefined, status });
  const goals = (q.data ?? []).filter((g) => who !== "team" || g.employee.id !== me.employee_id);
  const options: { key: Who; label: string }[] = [
    ...(me.employee_id ? [{ key: "mine" as Who, label: "Mine" }, { key: "team" as Who, label: "My team" }] : []),
    ...(manage ? [{ key: "everyone" as Who, label: "Everyone" }] : []),
  ];

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-3">
        <div>
          <CardTitle>Goals</CardTitle>
          <CardDescription>Progress is updated through check-ins, which are kept as history.</CardDescription>
        </div>
        <div className="flex flex-wrap gap-2">
          {options.length > 1 && <Segments label="Whose goals" value={who} options={options} onChange={setWho} />}
          <Select value={status ?? "all"} onValueChange={(x) => setStatus(x === "all" ? undefined : (x as GoalStatus))}>
            <SelectTrigger className="w-36" aria-label="Status"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">Any status</SelectItem>
              {GOAL_STATUSES.map((g) => <SelectItem key={g} value={g}>{GOAL_LABEL[g]}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
      </CardHeader>
      {q.isLoading ? <div className="space-y-2 px-6 pb-6">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-14" />)}</div>
        : q.isError ? <ErrorState message={q.error.message} onRetry={() => q.refetch()} />
        : goals.length === 0 ? (
          <EmptyState icon={Target} title="No goals here yet"
                      description={who === "team" ? "Goals you or your direct reports set for them show here." : "Add a goal to start tracking progress."} />
        ) : (
          <ul className="divide-y border-t">
            {goals.map((g) => (
              <li key={g.id}>
                <button type="button" onClick={() => setSelected(g.id)} className="hover:bg-muted/40 grid w-full gap-2 px-6 py-3.5 text-left sm:grid-cols-[1fr_14rem] sm:items-center">
                  <span className="min-w-0">
                    <span className="block truncate text-sm font-medium">{g.title}</span>
                    <span className="text-muted-foreground block truncate text-xs">
                      {who !== "mine" && <>{g.employee.full_name} · </>}
                      {g.cycle?.name ?? "No cycle"}{g.due_date && <> · due {formatDate(g.due_date)}</>}
                    </span>
                  </span>
                  <span className="flex items-center gap-3">
                    <ProgressBar value={g.progress} status={g.status} className="flex-1" />
                    <span className="w-9 text-right text-xs tabular-nums">{g.progress}%</span>
                    <GoalStatusBadge status={g.status} />
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      <GoalDrawer goal={(q.data ?? []).find((g) => g.id === selected) ?? null} canChooseOwner={false} onClose={() => setSelected(null)} />
    </Card>
  );
}

// --- Reviews -------------------------------------------------------------------------------

function ReviewsTab({ manage, initialCycle }: { manage: boolean; initialCycle: string | null }) {
  type Scope = "mine" | "team" | "all";
  const [scope, setScope] = useState<Scope>(initialCycle && manage ? "all" : "mine");
  const [cycle, setCycle] = useState<string | undefined>(initialCycle ?? undefined);
  const [status, setStatus] = useState<string | undefined>(undefined);
  const [page, setPage] = useState(1);
  const cycles = useCycles();
  const q = useReviews({ scope, cycle_id: cycle, status, page });
  const pages = q.data ? Math.max(1, Math.ceil(q.data.total / q.data.page_size)) : 1;
  const options: { key: Scope; label: string }[] = [
    { key: "mine", label: "Mine" }, { key: "team", label: "I review" }, ...(manage ? [{ key: "all" as Scope, label: "All" }] : []),
  ];

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-3">
        <div>
          <CardTitle>Reviews</CardTitle>
          <CardDescription>Self-assessment, then the manager&apos;s review, then the employee acknowledges it.</CardDescription>
        </div>
        <div className="flex flex-wrap gap-2">
          <Segments label="Which reviews" value={scope} options={options} onChange={(v) => { setScope(v); setPage(1); }} />
          <Select value={cycle ?? "all"} onValueChange={(x) => { setCycle(x === "all" ? undefined : x); setPage(1); }}>
            <SelectTrigger className="w-48" aria-label="Cycle"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All cycles</SelectItem>
              {(cycles.data ?? []).filter((c) => c.status !== "draft").map((c) => <SelectItem key={c.id} value={c.id}>{c.name}</SelectItem>)}
            </SelectContent>
          </Select>
          <Select value={status ?? "all"} onValueChange={(x) => { setStatus(x === "all" ? undefined : x); setPage(1); }}>
            <SelectTrigger className="w-52" aria-label="Status"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">Any stage</SelectItem>
              {REVIEW_STEPS.map((x) => <SelectItem key={x} value={x}>{REVIEW_LABEL[x]}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
      </CardHeader>
      {q.isLoading ? <div className="space-y-2 px-6 pb-6">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-12" />)}</div>
        : q.isError ? <ErrorState message={q.error.message} onRetry={() => q.refetch()} />
        : q.data!.items.length === 0 ? (
          <EmptyState icon={ClipboardCheck} title="No reviews"
                      description={scope === "team" ? "Reviews where you are the reviewer show here." : "Reviews appear when HR starts a review cycle."} />
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="pl-6">Employee</TableHead>
                <TableHead className="hidden md:table-cell">Cycle</TableHead>
                <TableHead className="hidden md:table-cell">Reviewer</TableHead>
                <TableHead>Stage</TableHead>
                <TableHead className="hidden pr-6 lg:table-cell">Updated</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {q.data!.items.map((r) => (
                <TableRow key={r.id}>
                  <TableCell className="pl-6">
                    <Link href={`/performance/reviews/${r.id}`} className="font-medium hover:underline">{r.employee.full_name}</Link>
                    <span className="text-muted-foreground block text-xs">{r.employee.job_title}</span>
                  </TableCell>
                  <TableCell className="text-muted-foreground hidden md:table-cell">{r.cycle.name}</TableCell>
                  <TableCell className="text-muted-foreground hidden md:table-cell">{r.reviewer?.full_name ?? "No reviewer"}</TableCell>
                  <TableCell><ReviewStatusBadge status={r.status} /></TableCell>
                  <TableCell className="text-muted-foreground hidden pr-6 lg:table-cell">{timeAgo(r.updated_at)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      {pages > 1 && (
        <div className="flex items-center justify-end gap-2 border-t px-6 py-3 text-sm">
          <span className="text-muted-foreground mr-auto">{q.data!.total} reviews</span>
          <Button size="sm" variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button>
          <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</Button>
        </div>
      )}
    </Card>
  );
}

// --- Cycles (HR) ---------------------------------------------------------------------------

function CyclesTab({ onShowReviews }: { onShowReviews: (cycleId: string) => void }) {
  const q = useCycles();
  const action = useCycleAction();
  const [editing, setEditing] = useState<PerformanceCycle | null | "new">(null);
  const [confirm, setConfirm] = useState<{ cycle: PerformanceCycle; action: "activate" | "close" } | null>(null);
  const [synced, setSynced] = useState<string | null>(null);

  return (
    <div className="space-y-3">
      <div className="flex justify-end"><Button variant="outline" onClick={() => setEditing("new")}><Plus /> New cycle</Button></div>
      {q.isLoading ? <Skeleton className="h-40 rounded-xl" /> : q.isError ? <Card><ErrorState message={q.error.message} onRetry={() => q.refetch()} /></Card>
        : q.data!.length === 0 ? (
          <Card><EmptyState icon={CalendarRange} title="No review cycles yet" description="Create a draft cycle, then start it when you are ready." /></Card>
        ) : q.data!.map((c) => {
          const done = c.by_status.completed ?? 0;
          const rated = c.ratings ? Object.values(c.ratings).reduce((a, b) => a + b, 0) : 0;
          return (
            <Card key={c.id} className="p-5">
              <div className="flex flex-col gap-3 md:flex-row md:items-start">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="font-semibold">{c.name}</h3>
                    <CycleStatusBadge status={c.status} />
                  </div>
                  <p className="text-muted-foreground mt-1 text-xs">
                    {formatDate(c.starts_on)} – {formatDate(c.ends_on)}
                    {c.self_review_due && <> · self-assessments due {formatDate(c.self_review_due)}</>}
                    {c.manager_review_due && <> · manager reviews due {formatDate(c.manager_review_due)}</>}
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  {c.status !== "closed" && <Button size="sm" variant="outline" onClick={() => setEditing(c)}>Edit</Button>}
                  {c.status === "draft" && <Button size="sm" onClick={() => setConfirm({ cycle: c, action: "activate" })}>Start cycle</Button>}
                  {c.status === "active" && (
                    <Button size="sm" variant="outline" disabled={action.isPending} onClick={() => action.mutate({ id: c.id, action: "sync" }, {
                      onSuccess: (r) => setSynced(`${"created" in r ? r.created : 0} new reviews added to ${c.name}.`),
                    })}>Add new joiners</Button>
                  )}
                  {c.status === "active" && <Button size="sm" variant="outline" onClick={() => setConfirm({ cycle: c, action: "close" })}>Close cycle</Button>}
                  {c.status !== "draft" && <Button size="sm" variant="ghost" onClick={() => onShowReviews(c.id)}>View reviews</Button>}
                </div>
              </div>
              {c.status !== "draft" && (
                <div className="mt-4 grid gap-4 md:grid-cols-2">
                  <div>
                    <p className="mb-2 text-xs font-medium">Progress · {done} of {c.reviews_total} completed</p>
                    <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
                      {REVIEW_STEPS.map((st) => (
                        <div key={st} className="flex justify-between gap-2">
                          <dt className="text-muted-foreground">{REVIEW_LABEL[st]}</dt>
                          <dd className="tabular-nums">{c.by_status[st] ?? 0}</dd>
                        </div>
                      ))}
                    </dl>
                  </div>
                  {c.ratings && (
                    <div>
                      <p className="mb-2 text-xs font-medium">Shared ratings · {rated}</p>
                      <dl className="space-y-1 text-xs">
                        {RATINGS.map((r) => {
                          const n = c.ratings![String(r.value) as "1"];
                          return (
                            <div key={r.value} className="grid grid-cols-[9.5rem_1fr_2rem] items-center gap-2">
                              <dt className="text-muted-foreground">{r.value} · {r.label}</dt>
                              <dd aria-hidden><ProgressBar value={rated ? (n / rated) * 100 : 0} /></dd>
                              <dd className="text-right tabular-nums">{n}</dd>
                            </div>
                          );
                        })}
                      </dl>
                    </div>
                  )}
                </div>
              )}
            </Card>
          );
        })}
      {synced && <p className="text-muted-foreground text-sm" role="status">{synced}</p>}
      <CycleDialog open={editing !== null} cycle={editing === "new" ? null : editing} onClose={() => setEditing(null)} />
      <Dialog open={!!confirm} onOpenChange={(v) => { if (!v) { setConfirm(null); action.reset(); } }}>
        <DialogContent className="sm:max-w-md">
          {confirm && (
            <>
              <DialogHeader>
                <DialogTitle>{confirm.action === "activate" ? `Start ${confirm.cycle.name}?` : `Close ${confirm.cycle.name}?`}</DialogTitle>
                <DialogDescription>
                  {confirm.action === "activate"
                    ? "This creates a review for every active or on-leave employee hired by the end of the period, with their current line manager as reviewer, and tells those with RayHR accounts that their self-assessment is open."
                    : `Every review becomes read-only. ${confirm.cycle.reviews_total - (confirm.cycle.by_status.completed ?? 0)} of ${confirm.cycle.reviews_total} reviews are not completed and will stay as they are.`}
                </DialogDescription>
              </DialogHeader>
              <FormError message={action.error?.message} />
              <DialogFooter>
                <Button variant="outline" onClick={() => setConfirm(null)}>Cancel</Button>
                <Button variant={confirm.action === "close" ? "destructive" : "default"} disabled={action.isPending}
                        onClick={() => action.mutate({ id: confirm.cycle.id, action: confirm.action }, { onSuccess: () => setConfirm(null) })}>
                  {action.isPending ? "Working…" : confirm.action === "activate" ? "Start cycle" : "Close cycle"}
                </Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
