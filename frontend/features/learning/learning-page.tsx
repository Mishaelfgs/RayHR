"use client";

import { useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import {
  Archive, BookOpen, CheckCircle2, ClipboardCheck, ExternalLink, GraduationCap, Link2Off, Pencil, Plus, Search, ShieldCheck, UserPlus,
} from "lucide-react";

import { EmptyState, ErrorState, PageHeader, RestrictedState } from "@/components/common/states";
import type { PickedEmployee } from "@/components/forms/employee-picker";
import { FormError } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { can } from "@/lib/permissions";
import { cn, formatDate } from "@/lib/utils";
import {
  useAssignMandatory, useAssignments, useAssignmentAction, useCompliance, useCourseActive, useCourses, useDirectReports, useEnrol,
  useLearningSummary, useMe,
} from "@/services/queries";
import type { Course, CourseAssignment, CourseCompliance } from "@/types/api";
import { ActionDialog, type ActionState, AssignDialog, CourseDialog, RecordDialog } from "./dialogs";
import { AssignmentBadge, COMPLIANCE, COMPLIANCE_ORDER, DELIVERY_LABEL, formatDuration, validityLabel } from "./labels";

type Tab = "mine" | "catalogue" | "team" | "compliance";

export function LearningPage() {
  const { data: me, isLoading } = useMe();
  const manage = can(me, "learning.manage");
  const allowed = manage || can(me, "learning.participate");
  const summary = useLearningSummary(allowed);
  const reports = useDirectReports(me?.employee_id ?? "");
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const [courseDialog, setCourseDialog] = useState<Course | "new" | null>(null);
  const [assignFor, setAssignFor] = useState<Course | null>(null);
  const [action, setAction] = useState<ActionState | null>(null);
  const [recording, setRecording] = useState(false);

  if (isLoading || !me) return <Skeleton className="h-96 rounded-xl" />;
  if (!allowed) return <Card><RestrictedState permission="learning.participate" /></Card>;
  const hasTeam = (reports.data?.length ?? 0) > 0;
  const linked = !!me.employee_id;
  const tabs: { key: Tab; label: string; show: boolean }[] = [
    { key: "mine", label: "My learning", show: linked },
    { key: "catalogue", label: "Catalogue", show: true },
    { key: "team", label: manage ? "Everyone" : "My team", show: manage || hasTeam },
    { key: "compliance", label: "Compliance", show: manage || hasTeam },
  ];
  const visible = tabs.filter((t) => t.show).map((t) => t.key);
  const requested = params.get("tab") as Tab | null;
  const tab: Tab = requested && visible.includes(requested) ? requested : visible[0];
  const setTab = (t: Tab) => router.replace(`${pathname}?tab=${t}`, { scroll: false });
  const s = summary.data;
  const today = s?.today ?? "";
  const reportPicks: PickedEmployee[] = (reports.data ?? []).map((r) => ({ id: r.id, full_name: r.full_name, job_title: r.job_title }));
  const tiles = [
    ...(linked ? [
      { label: "My open courses", value: s?.open, hint: s?.awaiting_verification ? `${s.awaiting_verification} awaiting verification` : undefined },
      { label: "Overdue", value: s?.overdue, warn: !!s?.overdue },
      { label: "Completed", value: s?.completed, hint: s?.expiring_soon ? `${s.expiring_soon} expiring within 30 days` : undefined, warn: !!s?.expiring_soon },
    ] : []),
    ...(manage || hasTeam ? [
      { label: "To verify", value: s?.team_to_verify, hint: manage ? "organisation-wide" : "from your team", warn: !!s?.team_to_verify },
      { label: manage ? "Overdue, everyone" : "Overdue in your team", value: s?.team_overdue, warn: !!s?.team_overdue },
    ] : []),
  ];

  return (
    <div className="space-y-5">
      <PageHeader
        title="Learning"
        description={manage ? "The course catalogue, everyone's learning and mandatory-training compliance."
          : "Your courses and certificates" + (hasTeam ? ", and your team's." : ".")}
        actions={manage && (
          <>
            <Button variant="outline" onClick={() => setRecording(true)}><ClipboardCheck /> Record completion</Button>
            <Button onClick={() => setCourseDialog("new")}><Plus /> New course</Button>
          </>
        )}
      />
      {!linked && (
        <Card><EmptyState icon={Link2Off} title="Your account isn't linked to an employee record"
                           description="You can manage learning for others, but there's nothing to enrol you in." /></Card>
      )}
      {tiles.length > 0 && (
        <div className={cn("grid grid-cols-2 gap-3", tiles.length >= 5 ? "md:grid-cols-5" : tiles.length === 3 ? "md:grid-cols-3" : "md:grid-cols-2")}>
          {tiles.map((t) => (
            <Card key={t.label} className="p-4">
              <p className="text-muted-foreground text-xs">{t.label}</p>
              {summary.isLoading ? <Skeleton className="mt-2 h-7 w-12" /> : (
                <p className={cn("mt-1 text-2xl font-semibold tabular-nums", t.warn && "text-destructive")}>{t.value ?? "—"}</p>
              )}
              {t.hint && <p className="text-muted-foreground truncate text-[11px]">{t.hint}</p>}
            </Card>
          ))}
        </div>
      )}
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
      {tab === "mine" && <MyLearning onAction={setAction} onBrowse={() => setTab("catalogue")} />}
      {tab === "catalogue" && <Catalogue manage={manage} canAssign={manage || hasTeam} onEdit={setCourseDialog} onAssign={setAssignFor} />}
      {tab === "team" && <TeamLearning manage={manage} onAction={setAction} />}
      {tab === "compliance" && <Compliance manage={manage} />}

      <CourseDialog course={courseDialog} onClose={() => setCourseDialog(null)} />
      <AssignDialog course={assignFor} reports={reportPicks} canPickAnyone={manage} today={today} onClose={() => setAssignFor(null)} />
      <ActionDialog state={action} today={today} onClose={() => setAction(null)} />
      <RecordDialog open={recording} today={today} onClose={() => setRecording(false)} />
    </div>
  );
}

// --- Assignment rows -----------------------------------------------------------------------

function AssignmentRow({ a, showWho, onAction }: { a: CourseAssignment; showWho: boolean; onAction: (s: ActionState) => void }) {
  const act = useAssignmentAction();
  const meta = [
    DELIVERY_LABEL[a.course.delivery],
    formatDuration(a.course.duration_minutes),
    a.status === "completed" || a.status === "cancelled" ? null : a.due_date ? `Due ${formatDate(a.due_date)}` : "No due date",
    a.status === "completed" && a.completed_on ? `Completed ${formatDate(a.completed_on)}` : null,
    a.status === "completed" ? (a.expires_on ? `${a.expired ? "Expired" : "Valid until"} ${formatDate(a.expires_on)}` : "No expiry") : null,
    a.source === "self" ? "Self-enrolled" : a.assigned_by ? `Assigned by ${a.assigned_by}` : null,
  ].filter(Boolean);
  return (
    <li className="grid gap-2 px-6 py-3.5 sm:grid-cols-[1fr_auto] sm:items-start">
      <div className="min-w-0 space-y-1">
        <p className="flex flex-wrap items-center gap-2 text-sm">
          {showWho && <span className="font-medium">{a.employee.full_name}</span>}
          <span className={showWho ? "" : "font-medium"}>{a.course.title}</span>
          <span className="text-muted-foreground text-xs">{a.course.code}</span>
          <AssignmentBadge status={a.status} overdue={a.overdue} expired={a.expired} />
        </p>
        <p className="text-muted-foreground text-xs">{meta.join(" · ")}</p>
        {a.note && <p className="text-xs">“{a.note}”</p>}
        {a.status === "awaiting_verification" && a.completed_on && (
          <p className="text-xs">Reported complete {formatDate(a.completed_on)}{a.completion_note ? `: ${a.completion_note}` : ""}</p>
        )}
        {a.status === "completed" && a.verified_by && <p className="text-muted-foreground text-xs">Verified by {a.verified_by}</p>}
        {a.decision_note && a.status !== "completed" && <p className="text-xs">Not confirmed: {a.decision_note}</p>}
        {a.cancelled_reason && <p className="text-muted-foreground text-xs">Withdrawn: {a.cancelled_reason}</p>}
        <FormError message={act.error?.message} />
      </div>
      <div className="flex flex-wrap gap-2 sm:justify-end">
        {a.course.url && a.can_progress && (
          <Button size="sm" variant="ghost" asChild>
            <a href={a.course.url} target="_blank" rel="noopener noreferrer">Open course <ExternalLink /></a>
          </Button>
        )}
        {a.can_progress && a.status === "assigned" && (
          <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => act.mutate({ id: a.id, action: "start" })}>Start</Button>
        )}
        {a.can_progress && <Button size="sm" onClick={() => onAction({ kind: "complete", a })}>Mark complete</Button>}
        {a.can_verify && (
          <>
            <Button size="sm" variant="outline" onClick={() => onAction({ kind: "verify", a, decision: "reject" })}>Don&apos;t confirm</Button>
            <Button size="sm" onClick={() => onAction({ kind: "verify", a, decision: "approve" })}>Confirm</Button>
          </>
        )}
        {a.can_cancel && <Button size="sm" variant="ghost" onClick={() => onAction({ kind: "cancel", a })}>Withdraw</Button>}
      </div>
    </li>
  );
}

function AssignmentList({ q, showWho, onAction, empty }: {
  q: ReturnType<typeof useAssignments>; showWho: boolean; onAction: (s: ActionState) => void; empty: React.ReactNode;
}) {
  if (q.isLoading) return <div className="space-y-2 px-6 pb-6">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-14" />)}</div>;
  if (q.isError) return <ErrorState message={q.error.message} onRetry={() => q.refetch()} />;
  if (!q.data!.items.length) return <>{empty}</>;
  return (
    <>
      <ul className="divide-y border-t">{q.data!.items.map((a) => <AssignmentRow key={a.id} a={a} showWho={showWho} onAction={onAction} />)}</ul>
      {q.data!.total > q.data!.items.length && (
        <p className="text-muted-foreground border-t px-6 py-3 text-xs">Showing the first {q.data!.items.length} of {q.data!.total}.</p>
      )}
    </>
  );
}

const STATES = [
  { key: "open", label: "Open" }, { key: "overdue", label: "Overdue" }, { key: "to_verify", label: "To verify" },
  { key: "completed", label: "Completed" }, { key: "cancelled", label: "Withdrawn" },
];

function MyLearning({ onAction, onBrowse }: { onAction: (s: ActionState) => void; onBrowse: () => void }) {
  const [state, setState] = useState("open");
  const q = useAssignments({ scope: "mine", state });
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <CardTitle>My learning</CardTitle>
          <CardDescription>Courses assigned to you or that you enrolled in. Completion dates and expiry are worked out from the dates you give.</CardDescription>
        </div>
        <Select value={state} onValueChange={setState}>
          <SelectTrigger className="w-36" aria-label="Show"><SelectValue /></SelectTrigger>
          <SelectContent>{STATES.filter((s) => s.key !== "to_verify").map((s) => <SelectItem key={s.key} value={s.key}>{s.label}</SelectItem>)}</SelectContent>
        </Select>
      </CardHeader>
      <AssignmentList q={q} showWho={false} onAction={onAction} empty={
        <EmptyState icon={GraduationCap} title={state === "open" ? "Nothing open" : "Nothing here"}
                    description={state === "open" ? "Browse the catalogue to enrol in a course." : "Try another filter."}>
          {state === "open" && <Button size="sm" variant="outline" onClick={onBrowse}><BookOpen /> Browse courses</Button>}
        </EmptyState>
      } />
    </Card>
  );
}

function TeamLearning({ manage, onAction }: { manage: boolean; onAction: (s: ActionState) => void }) {
  const [state, setState] = useState("to_verify");
  const q = useAssignments({ scope: manage ? "all" : "team", state });
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <CardTitle>{manage ? "Everyone's learning" : "My team's learning"}</CardTitle>
          <CardDescription>{manage ? "Every assignment in the organisation." : "Your direct reports' courses. You confirm completions for courses that need verification."}</CardDescription>
        </div>
        <Select value={state} onValueChange={setState}>
          <SelectTrigger className="w-36" aria-label="Show"><SelectValue /></SelectTrigger>
          <SelectContent>{STATES.map((s) => <SelectItem key={s.key} value={s.key}>{s.label}</SelectItem>)}</SelectContent>
        </Select>
      </CardHeader>
      <AssignmentList q={q} showWho onAction={onAction} empty={
        <EmptyState icon={CheckCircle2} title="Nothing here" description={state === "to_verify" ? "No completions are waiting for you to confirm." : "Try another filter."} />
      } />
    </Card>
  );
}

// --- Catalogue -----------------------------------------------------------------------------

function Catalogue({ manage, canAssign, onEdit, onAssign }: {
  manage: boolean; canAssign: boolean; onEdit: (c: Course) => void; onAssign: (c: Course) => void;
}) {
  const [q, setQ] = useState("");
  const [archived, setArchived] = useState(false);
  const courses = useCourses({ q, include_archived: archived });
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative w-full max-w-sm">
          <Search className="text-muted-foreground absolute top-2.5 left-2.5 size-4" />
          <Input aria-label="Search courses" placeholder="Search courses" className="pl-8" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        {manage && (
          <label className="text-muted-foreground flex items-center gap-2 text-sm">
            <input type="checkbox" className="accent-primary size-4" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> Show archived
          </label>
        )}
      </div>
      {courses.isLoading ? <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-44 rounded-xl" />)}</div>
        : courses.isError ? <Card><ErrorState message={courses.error.message} onRetry={() => courses.refetch()} /></Card>
        : !courses.data!.length ? (
          <Card><EmptyState icon={BookOpen} title={q ? "No matching courses" : "No courses yet"}
                            description={q ? "Try another search." : manage ? "Add the first course with New course." : "HR hasn't published any courses yet."} /></Card>
        ) : (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {courses.data!.map((c) => <CourseCard key={c.id} c={c} manage={manage} canAssign={canAssign} onEdit={onEdit} onAssign={onAssign} />)}
          </div>
        )}
    </div>
  );
}

function CourseCard({ c, manage, canAssign, onEdit, onAssign }: {
  c: Course; manage: boolean; canAssign: boolean; onEdit: (c: Course) => void; onAssign: (c: Course) => void;
}) {
  const enrol = useEnrol();
  const active = useCourseActive();
  const facts = [DELIVERY_LABEL[c.delivery], formatDuration(c.duration_minutes), c.provider, validityLabel(c.validity_months)].filter(Boolean);
  return (
    <Card className={cn("flex flex-col gap-3 p-5", !c.is_active && "opacity-70")}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-muted-foreground text-xs">{c.code}{c.category ? ` · ${c.category}` : ""}</p>
          <h3 className="mt-0.5 font-medium">{c.title}</h3>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1">
          {c.mandatory && <Badge variant="warning">Mandatory</Badge>}
          {!c.is_active && <Badge variant="muted">Archived</Badge>}
        </div>
      </div>
      {c.description && <p className="text-muted-foreground line-clamp-3 text-sm">{c.description}</p>}
      <p className="text-muted-foreground text-xs">{facts.join(" · ")}</p>
      <div className="flex flex-wrap gap-1.5">
        {c.verification_required && <Badge variant="outline"><ShieldCheck className="size-3" /> Verified completion</Badge>}
        {!c.self_enrol && <Badge variant="outline">By assignment</Badge>}
        {c.my_status && <AssignmentBadge status={c.my_status} />}
      </div>
      {manage && <p className="text-muted-foreground text-xs">{c.open_assignments} open · {c.completions} completed</p>}
      <FormError message={enrol.error?.message ?? active.error?.message} />
      <div className="mt-auto flex flex-wrap gap-2 pt-1">
        {c.can_enrol && (
          <Button size="sm" variant={c.my_status === "completed" ? "outline" : "default"} disabled={enrol.isPending}
                  onClick={() => enrol.mutate({ courseId: c.id })}>
            {enrol.isPending ? "Enrolling…" : c.my_status === "completed" ? "Take again" : "Enrol"}
          </Button>
        )}
        {c.url && <Button size="sm" variant="ghost" asChild><a href={c.url} target="_blank" rel="noopener noreferrer">Open <ExternalLink /></a></Button>}
        {canAssign && c.is_active && <Button size="sm" variant="outline" onClick={() => onAssign(c)}><UserPlus /> Assign</Button>}
        {manage && <Button size="icon-sm" variant="ghost" aria-label={`Edit ${c.code}`} onClick={() => onEdit(c)}><Pencil /></Button>}
        {manage && (
          <Button size="icon-sm" variant="ghost" aria-label={`${c.is_active ? "Archive" : "Restore"} ${c.code}`} disabled={active.isPending}
                  onClick={() => active.mutate({ id: c.id, active: !c.is_active })}><Archive /></Button>
        )}
      </div>
    </Card>
  );
}

// --- Compliance ----------------------------------------------------------------------------

function Compliance({ manage }: { manage: boolean }) {
  const q = useCompliance();
  if (q.isLoading) return <Skeleton className="h-64 rounded-xl" />;
  if (q.isError) return <Card><ErrorState message={q.error.message} onRetry={() => q.refetch()} /></Card>;
  const r = q.data!;
  if (!r.courses.length) {
    return <Card><EmptyState icon={ShieldCheck} title="No mandatory courses"
                             description={manage ? "Mark a course as mandatory to track it here." : "HR hasn't marked any course as mandatory."} /></Card>;
  }
  return (
    <div className="space-y-4">
      <p className="text-muted-foreground text-sm">
        Active and onboarding {manage ? "staff" : "direct reports"} in each course&apos;s audience. &ldquo;Expiring soon&rdquo; means within {r.expiring_within_days} days.
      </p>
      {r.courses.map((c) => <ComplianceCard key={c.course.id} c={c} manage={manage} />)}
    </div>
  );
}

function ComplianceCard({ c, manage }: { c: CourseCompliance; manage: boolean }) {
  const assign = useAssignMandatory();
  const [open, setOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const todo = c.counts.missing + c.counts.expired + c.counts.expiring;
  const pct = c.audience ? Math.round((c.counts.compliant / c.audience) * 100) : 100;
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <CardTitle>{c.course.title} <span className="text-muted-foreground text-xs font-normal">{c.course.code}</span></CardTitle>
          <CardDescription>{c.counts.compliant} of {c.audience} up to date ({pct}%){c.course.validity_months ? ` · ${validityLabel(c.course.validity_months)!.toLowerCase()}` : ""}</CardDescription>
        </div>
        {manage && todo > 0 && (confirming ? (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span>Assign and notify {todo} {todo === 1 ? "person" : "people"}?</span>
            <Button size="sm" variant="outline" onClick={() => setConfirming(false)}>Cancel</Button>
            <Button size="sm" disabled={assign.isPending}
                    onClick={() => assign.mutate(c.course.id, { onSettled: () => setConfirming(false) })}>
              {assign.isPending ? "Assigning…" : "Assign"}
            </Button>
          </div>
        ) : (
          <Button size="sm" variant="outline" onClick={() => setConfirming(true)}>
            <UserPlus /> Assign to {todo} who need it
          </Button>
        ))}
      </CardHeader>
      <div className="space-y-3 px-6 pb-5">
        <div className="bg-muted flex h-2.5 overflow-hidden rounded-full" role="img"
             aria-label={COMPLIANCE_ORDER.map((k) => `${COMPLIANCE[k].label} ${c.counts[k]}`).join(", ")}>
          {COMPLIANCE_ORDER.map((k) => c.counts[k] > 0 && (
            <div key={k} className={COMPLIANCE[k].bar} style={{ width: `${(c.counts[k] / Math.max(c.audience, 1)) * 100}%` }} />
          ))}
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
          {COMPLIANCE_ORDER.map((k) => (
            <span key={k} className="flex items-center gap-1.5">
              <span className={cn("size-2 rounded-full", COMPLIANCE[k].bar)} />
              {COMPLIANCE[k].label} <span className="tabular-nums font-medium">{c.counts[k]}</span>
            </span>
          ))}
        </div>
        {assign.data && (
          <p className="text-xs" role="status">
            Assigned to {assign.data.created.length}{assign.data.skipped.length ? `; skipped ${assign.data.skipped.length}` : ""}.
          </p>
        )}
        <FormError message={assign.error?.message} />
        {c.items.length > 0 && (
          <Button size="sm" variant="link" className="h-auto px-0" onClick={() => setOpen(!open)}>
            {open ? "Hide" : "Show"} the {c.items.length} not up to date
          </Button>
        )}
      </div>
      {open && (
        <ul className="divide-y border-t">
          {c.items.map((i) => (
            <li key={i.employee.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-6 py-2.5 text-sm">
              <span className="min-w-48 font-medium">{i.employee.full_name}</span>
              <span className="text-muted-foreground min-w-40 text-xs">{i.employee.job_title}</span>
              <Badge variant={COMPLIANCE[i.state].variant}>{COMPLIANCE[i.state].label}</Badge>
              <span className="text-muted-foreground text-xs">
                {i.due_date ? `Due ${formatDate(i.due_date)}` : i.expires_on ? `${i.state === "expired" ? "Expired" : "Expires"} ${formatDate(i.expires_on)}` : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
