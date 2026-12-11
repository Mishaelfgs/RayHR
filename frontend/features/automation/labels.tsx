import { Ban, CheckCircle2, Clock, Hand, Loader2, OctagonX, PauseCircle, XCircle, Zap, CalendarClock } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { AutomationCatalogue, RunStatus, StepStatus, WfSchedule, WfStep, Workflow, WorkflowInput } from "@/types/api";

export const RUN_STATUS: Record<RunStatus, { label: string; variant: "success" | "warning" | "destructive" | "muted" | "default" | "secondary"; icon: typeof Clock }> = {
  queued: { label: "Queued", variant: "secondary", icon: Clock },
  running: { label: "Running", variant: "default", icon: Loader2 },
  waiting: { label: "Waiting", variant: "warning", icon: PauseCircle },
  completed: { label: "Completed", variant: "success", icon: CheckCircle2 },
  stopped: { label: "Stopped", variant: "muted", icon: OctagonX },
  failed: { label: "Failed", variant: "destructive", icon: XCircle },
  cancelled: { label: "Cancelled", variant: "muted", icon: Ban },
};
export const RUN_STATUSES = Object.keys(RUN_STATUS) as RunStatus[];

export function RunStatusBadge({ status }: { status: RunStatus }) {
  const s = RUN_STATUS[status];
  return (
    <Badge variant={s.variant}>
      <s.icon className={status === "running" ? "animate-spin" : undefined} /> {s.label}
    </Badge>
  );
}

export const STEP_STATUS: Record<StepStatus, { label: string; tone: string }> = {
  succeeded: { label: "Done", tone: "bg-success" },
  failed: { label: "Failed", tone: "bg-destructive" },
  waiting: { label: "Waiting", tone: "bg-warning" },
  stopped: { label: "Stopped", tone: "bg-muted-foreground" },
};

export const TRIGGER_ICON = { event: Zap, schedule: CalendarClock, manual: Hand } as const;

export const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

export function ordinal(n: number) {
  const s = ["th", "st", "nd", "rd"];
  const v = n % 100;
  return n + (s[(v - 20) % 10] || s[v] || s[0]);
}

export function describeSchedule(s: WfSchedule) {
  if (s.frequency === "daily") return `Every day at ${s.time}`;
  if (s.frequency === "weekly") return `Every ${WEEKDAYS[s.weekday ?? 0]} at ${s.time}`;
  return `On the ${ordinal(s.day ?? 1)} of each month at ${s.time}`;
}

export function describeTrigger(w: Pick<WorkflowInput, "trigger_type" | "trigger_event" | "schedule">, cat?: AutomationCatalogue) {
  if (w.trigger_type === "event") {
    const e = cat?.events.find((x) => x.key === w.trigger_event);
    return `When: ${e?.label.toLowerCase() ?? w.trigger_event}`;
  }
  if (w.trigger_type === "schedule" && w.schedule) return describeSchedule(w.schedule);
  return "Started by hand";
}

const ROLE_SHORT: Record<string, string> = {
  org_admin: "admins", hr_manager: "HR managers", hr_officer: "HR officers", line_manager: "line managers", employee: "all employees",
};

export function describeStep(step: WfStep) {
  switch (step.type) {
    case "notify": {
      const who = step.recipients.map((r) =>
        r.kind === "employee" ? "the employee" : r.kind === "manager" ? "their manager" : r.kind === "role" ? ROLE_SHORT[r.role ?? ""] ?? r.role : "a person");
      return `Notify ${who.join(", ")}`;
    }
    case "request_approval":
      return `Ask ${step.approver === "manager" ? "their manager" : "HR"} to approve`;
    case "wait":
      return `Wait ${[step.days ? `${step.days} day${step.days === 1 ? "" : "s"}` : "", step.hours ? `${step.hours} hour${step.hours === 1 ? "" : "s"}` : ""].filter(Boolean).join(" ")}`;
    case "condition":
      return `Continue only if ${step.conditions.length} condition${step.conditions.length === 1 ? "" : "s"} ${step.match === "all" || step.conditions.length === 1 ? "hold" : "(any) hold"}`;
  }
}

export function toInput(w: Workflow): WorkflowInput {
  return {
    name: w.name, description: w.description, trigger_type: w.trigger_type, trigger_event: w.trigger_event,
    schedule: w.schedule, conditions: w.conditions, steps: w.steps, max_attempts: w.max_attempts,
  };
}

const dtFmt = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
export const formatDateTime = (v: string) => dtFmt.format(new Date(v));

/** "in 4 minutes" / "3 minutes ago" for retry and schedule times. */
export function relative(v: string) {
  const mins = Math.round((new Date(v).getTime() - Date.now()) / 60_000);
  const abs = Math.abs(mins);
  const span = abs < 1 ? "less than a minute" : abs < 60 ? `${abs} minute${abs === 1 ? "" : "s"}` : abs < 48 * 60 ? `${Math.round(abs / 60)} hours` : `${Math.round(abs / 1440)} days`;
  return mins >= 0 ? `in ${span}` : `${span} ago`;
}
