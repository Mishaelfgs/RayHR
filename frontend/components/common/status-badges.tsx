import { AlertOctagon, AlertTriangle, CircleCheck, CircleDot, Info } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { humanize } from "@/lib/utils";
import type { ApprovalStatus, EmploymentStatus, RiskLevel } from "@/types/api";

export function RiskBadge({ level }: { level: RiskLevel }) {
  const map = {
    low: { variant: "muted", icon: Info },
    medium: { variant: "default", icon: CircleDot },
    high: { variant: "warning", icon: AlertTriangle },
    critical: { variant: "destructive", icon: AlertOctagon },
  } as const;
  const { variant, icon: Icon } = map[level];
  return (
    <Badge variant={variant}>
      <Icon /> {humanize(level)} risk
    </Badge>
  );
}

export function EmploymentStatusBadge({ status }: { status: EmploymentStatus }) {
  const variant = ({
    active: "success",
    onboarding: "default",
    on_leave: "warning",
    suspended: "destructive",
    terminated: "muted",
  } as const)[status];
  return <Badge variant={variant}>{humanize(status)}</Badge>;
}

export function ApprovalStatusBadge({ status }: { status: ApprovalStatus }) {
  const variant = ({ pending: "warning", approved: "success", rejected: "destructive", cancelled: "muted" } as const)[status];
  return (
    <Badge variant={variant}>
      {status === "approved" && <CircleCheck />}
      {humanize(status)}
    </Badge>
  );
}

export function LeaveStatusBadge({ status }: { status: "pending" | "approved" | "rejected" | "cancelled" }) {
  return <ApprovalStatusBadge status={status} />;
}
