"use client";

import { useState } from "react";
import Link from "next/link";
import {
  ArrowRight, Ban, BookOpen, CalendarMinus, CalendarPlus, Check, CheckCircle2, ChevronDown, CircleAlert,
  Loader2, Lock, ShieldAlert, Wrench, X, type LucideIcon,
} from "lucide-react";

import { FormError } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { useActionDecision } from "@/services/queries";
import type { AgentAction, AgentActionStatus, AgentRunStatus, AgentStep, AutonomyLevel } from "@/types/api";

export const AGENT_LABEL: Record<string, string> = {
  assistant: "RayHR Assistant", people: "People", time_off: "Time off", learning: "Learning",
  performance: "Performance", recruitment: "Recruitment", policies: "Policies",
};

export const LEVEL_LABEL: Record<AutonomyLevel, string> = {
  assist: "Assist", recommend: "Recommend", execute_with_approval: "Execute with approval",
  controlled_autonomy: "Controlled autonomy",
};

export const LEVEL_HINT: Record<AutonomyLevel, string> = {
  assist: "The assistant answers questions. It doesn't prepare changes.",
  recommend: "The assistant can suggest changes; you make them yourself.",
  execute_with_approval: "The assistant can prepare changes; nothing happens until you confirm.",
  controlled_autonomy: "Low-risk changes to your own records (like enrolling in a course) happen at once; others wait for you to confirm.",
};

export const RUN_STATUS: Record<AgentRunStatus, { label: string; variant: "success" | "destructive" | "warning" | "secondary" }> = {
  completed: { label: "Answered", variant: "success" },
  failed: { label: "Failed", variant: "destructive" },
  blocked: { label: "Blocked", variant: "warning" },
  running: { label: "Working", variant: "secondary" },
};

const ACTION_STATUS: Record<AgentActionStatus, { label: string; variant: "success" | "destructive" | "warning" | "secondary" | "muted" }> = {
  proposed: { label: "Waiting for you", variant: "warning" },
  suggested: { label: "Suggestion", variant: "secondary" },
  executed: { label: "Done", variant: "success" },
  dismissed: { label: "Dismissed", variant: "muted" },
  failed: { label: "Failed", variant: "destructive" },
};

const ACTION_ICON: Record<string, LucideIcon> = {
  request_leave: CalendarPlus, cancel_leave: CalendarMinus, enrol_course: BookOpen,
};

const TOOL_LABEL: Record<string, string> = {
  about_me: "Looked up who you are", my_pending_approvals: "Checked your approvals",
  search_people: "Searched people", get_person: "Looked up a colleague", my_team: "Listed your team",
  headcount_by_department: "Counted headcount", leave_types: "Read leave types",
  my_leave_balances: "Read your leave balances", my_leave_requests: "Read your leave requests",
  team_leave: "Checked who is off", public_holidays: "Read public holidays",
  my_attendance_today: "Checked your attendance", propose_leave_request: "Prepared a leave request",
  propose_cancel_leave: "Prepared a cancellation", my_learning: "Read your courses",
  search_courses: "Searched courses", propose_course_enrolment: "Prepared an enrolment",
  my_goals: "Read your goals", my_reviews: "Read your reviews", open_vacancies: "Read open vacancies",
  no_secrets: "Safety check",
};

export function toolLabel(name: string) {
  return TOOL_LABEL[name] ?? name.replaceAll("_", " ");
}

function fmtDate(v: unknown) {
  if (typeof v !== "string") return "";
  return new Date(`${v}T00:00:00`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" });
}

function n(v: unknown) {
  return typeof v === "number" ? `${v}` : "—";
}

/** The facts on a card come from RayHR's own calculation, not from the model. */
function ActionFacts({ action }: { action: AgentAction }) {
  const d = action.details;
  const rows: [string, React.ReactNode][] = [];
  if (action.action === "request_leave") {
    rows.push(["Type", String(d.leave_type)]);
    rows.push(["Dates", d.start_date === d.end_date ? `${fmtDate(d.start_date)}${d.half_day ? " (half day)" : ""}` : `${fmtDate(d.start_date)} – ${fmtDate(d.end_date)}`]);
    rows.push(["Working days", n(d.days)]);
    if (d.balance_before !== null && d.balance_before !== undefined) rows.push(["Balance", `${n(d.balance_before)} → ${n(d.balance_after)} days`]);
    rows.push(["Approval", d.requires_approval ? (d.approver ? `Goes to ${String(d.approver)}` : "Goes to HR") : "Not needed"]);
    if (d.reason) rows.push(["Note", String(d.reason)]);
  } else if (action.action === "cancel_leave") {
    rows.push(["Type", String(d.leave_type)]);
    rows.push(["Dates", d.start_date === d.end_date ? fmtDate(d.start_date) : `${fmtDate(d.start_date)} – ${fmtDate(d.end_date)}`]);
    rows.push(["Working days", n(d.days)]);
    rows.push(["Current status", String(d.status)]);
  } else if (action.action === "enrol_course") {
    rows.push(["Course", `${String(d.course)} (${String(d.code)})`]);
    if (d.provider) rows.push(["Provider", String(d.provider)]);
    if (typeof d.duration_minutes === "number") rows.push(["Length", `${d.duration_minutes} minutes`]);
    if (d.verification_required) rows.push(["Completion", "Checked by HR before it counts"]);
  }
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted-foreground">{k}</dt>
          <dd className="min-w-0 break-words">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

function doneText(action: AgentAction) {
  if (action.action === "request_leave") {
    return action.result?.status === "pending" ? "Sent for approval." : "Leave booked.";
  }
  if (action.action === "cancel_leave") return "Leave cancelled.";
  if (action.action === "enrol_course") return "Enrolled.";
  return "Done.";
}

export function agentPath(name: string) {
  return name.split(" → ").map((a) => AGENT_LABEL[a] ?? a).join(" → ");
}

export function ActionCard({ action }: { action: AgentAction }) {
  const decide = useActionDecision();
  const Icon = ACTION_ICON[action.action] ?? Wrench;
  const st = ACTION_STATUS[action.status];
  const busy = decide.isPending ? decide.variables?.decision : null;
  return (
    <div
      className={cn(
        "bg-card rounded-lg border p-4",
        action.status === "proposed" && "border-warning/60 ring-warning/15 ring-2",
      )}
    >
      <div className="flex items-start gap-3">
        <span className="bg-primary/10 text-primary flex size-8 shrink-0 items-center justify-center rounded-md">
          <Icon className="size-4" />
        </span>
        <div className="min-w-0 flex-1 space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <p className="mr-auto text-sm font-medium">{action.title}</p>
            <Badge variant={st.variant}>{st.label}</Badge>
          </div>
          <ActionFacts action={action} />
          {action.status === "proposed" && (
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" disabled={decide.isPending} onClick={() => decide.mutate({ id: action.id, decision: "confirm" })}>
                {busy === "confirm" ? <Loader2 className="animate-spin" /> : <Check />} Confirm
              </Button>
              <Button size="sm" variant="ghost" disabled={decide.isPending} onClick={() => decide.mutate({ id: action.id, decision: "dismiss" })}>
                {busy === "dismiss" ? <Loader2 className="animate-spin" /> : <X />} Dismiss
              </Button>
              <span className="text-muted-foreground text-xs">Nothing changes until you confirm.</span>
            </div>
          )}
          {action.status === "suggested" && (
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" variant="outline" asChild>
                <Link href={action.href}>Do it myself <ArrowRight /></Link>
              </Button>
              <Button size="sm" variant="ghost" disabled={decide.isPending} onClick={() => decide.mutate({ id: action.id, decision: "dismiss" })}>
                <X /> Dismiss
              </Button>
            </div>
          )}
          {action.status === "executed" && (
            <p className="text-success flex items-center gap-1.5 text-sm">
              <CheckCircle2 className="size-4" /> {doneText(action)}{" "}
              <Link href={action.href} className="text-primary hover:underline">View it</Link>
            </p>
          )}
          {action.status === "failed" && action.error && (
            <p className="text-destructive flex items-start gap-1.5 text-sm"><CircleAlert className="mt-0.5 size-4 shrink-0" />{action.error}</p>
          )}
          <FormError message={decide.error?.message} />
        </div>
      </div>
    </div>
  );
}

const STEP_ICON: Record<AgentStep["status"], LucideIcon> = { ok: Check, denied: Lock, error: Ban };

export function StepTrail({ steps }: { steps: AgentStep[] }) {
  const [open, setOpen] = useState(false);
  if (!steps.length) return null;
  const tools = steps.filter((s) => s.kind === "tool").length;
  return (
    <div className="text-xs">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="text-muted-foreground hover:text-foreground inline-flex items-center gap-1"
        aria-expanded={open}
      >
        <ChevronDown className={cn("size-3.5 transition-transform", open && "rotate-180")} />
        How I answered · {tools} lookup{tools === 1 ? "" : "s"}
      </button>
      {open && (
        <ol className="mt-2 space-y-1.5 border-l pl-3">
          {steps.map((s) => {
            const Icon = s.kind === "handoff" ? ArrowRight : s.kind === "guardrail" ? ShieldAlert : STEP_ICON[s.status];
            return (
              <li key={s.seq} className="flex items-start gap-2">
                <Icon className={cn("mt-0.5 size-3.5 shrink-0", s.status === "ok" ? "text-muted-foreground" : "text-destructive")} />
                <span className="min-w-0">
                  <span className="font-medium">
                    {s.kind === "handoff" ? s.summary : toolLabel(s.name)}
                  </span>
                  {s.kind !== "handoff" && <span className="text-muted-foreground"> · {AGENT_LABEL[s.agent] ?? s.agent}</span>}
                  {s.kind === "tool" && s.summary && <span className={cn("block", s.status === "ok" ? "text-muted-foreground" : "text-destructive")}>{s.summary}</span>}
                </span>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}

/** Model answers use light Markdown: paragraphs, "- " lists and **bold**. Rendered as text. */
export function AnswerText({ text }: { text: string }) {
  const blocks = text.trim().split(/\n{2,}/);
  return (
    <div className="space-y-2 text-sm leading-relaxed">
      {blocks.map((block, i) => {
        const lines = block.split("\n");
        if (lines.every((l) => /^\s*([-*•]|\d+\.)\s+/.test(l))) {
          return (
            <ul key={i} className="list-disc space-y-0.5 pl-5">
              {lines.map((l, j) => <li key={j}><Inline text={l.replace(/^\s*([-*•]|\d+\.)\s+/, "")} /></li>)}
            </ul>
          );
        }
        return <p key={i} className="whitespace-pre-wrap"><Inline text={block} /></p>;
      })}
    </div>
  );
}

function Inline({ text }: { text: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return <>{parts.map((p, i) => (p.startsWith("**") && p.endsWith("**") ? <strong key={i}>{p.slice(2, -2)}</strong> : p))}</>;
}
