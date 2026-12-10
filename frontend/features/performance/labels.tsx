import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { CycleStatus, GoalStatus, ReviewStatus } from "@/types/api";

export const RATINGS: { value: number; label: string }[] = [
  { value: 1, label: "Unsatisfactory" },
  { value: 2, label: "Needs improvement" },
  { value: 3, label: "Meets expectations" },
  { value: 4, label: "Exceeds expectations" },
  { value: 5, label: "Outstanding" },
];
export const ratingLabel = (n: number | null | undefined) => RATINGS.find((r) => r.value === n)?.label ?? "—";

export const REVIEW_STEPS: ReviewStatus[] = ["self_assessment", "manager_assessment", "awaiting_acknowledgement", "completed"];
export const REVIEW_LABEL: Record<ReviewStatus, string> = {
  self_assessment: "Self-assessment",
  manager_assessment: "Manager review",
  awaiting_acknowledgement: "Awaiting acknowledgement",
  completed: "Completed",
};

export function ReviewStatusBadge({ status }: { status: ReviewStatus }) {
  const variant = ({ self_assessment: "muted", manager_assessment: "warning", awaiting_acknowledgement: "default",
    completed: "success" } as const)[status];
  return <Badge variant={variant}>{REVIEW_LABEL[status]}</Badge>;
}

export const GOAL_LABEL: Record<GoalStatus, string> = {
  not_started: "Not started",
  on_track: "On track",
  at_risk: "At risk",
  completed: "Completed",
  cancelled: "Cancelled",
};
export const GOAL_STATUSES = Object.keys(GOAL_LABEL) as GoalStatus[];

export function GoalStatusBadge({ status }: { status: GoalStatus }) {
  const variant = ({ not_started: "muted", on_track: "default", at_risk: "warning", completed: "success",
    cancelled: "outline" } as const)[status];
  return <Badge variant={variant}>{GOAL_LABEL[status]}</Badge>;
}

export function CycleStatusBadge({ status }: { status: CycleStatus }) {
  const variant = ({ draft: "muted", active: "success", closed: "outline" } as const)[status];
  return <Badge variant={variant}>{status === "active" ? "Active" : status === "draft" ? "Draft" : "Closed"}</Badge>;
}

export function ProgressBar({ value, status, className }: { value: number; status?: GoalStatus; className?: string }) {
  const tone = status === "at_risk" ? "bg-warning" : status === "completed" ? "bg-success"
    : status === "cancelled" ? "bg-muted-foreground/40" : "bg-primary";
  return (
    <div role="progressbar" aria-valuenow={value} aria-valuemin={0} aria-valuemax={100}
         className={cn("bg-muted h-1.5 w-full overflow-hidden rounded-full", className)}>
      <div className={cn("h-full rounded-full transition-all", tone)} style={{ width: `${value}%` }} />
    </div>
  );
}
