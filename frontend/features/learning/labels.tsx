import { Badge } from "@/components/ui/badge";
import type { AssignmentStatus, ComplianceState, CourseDelivery } from "@/types/api";

export const DELIVERY_LABEL: Record<CourseDelivery, string> = {
  online: "Online", classroom: "Classroom", virtual: "Live virtual", self_study: "Self-study", external: "External",
};
export const DELIVERIES = Object.keys(DELIVERY_LABEL) as CourseDelivery[];

const STATUS: Record<AssignmentStatus, { label: string; variant: "default" | "warning" | "success" | "muted" | "secondary" }> = {
  assigned: { label: "Not started", variant: "secondary" },
  in_progress: { label: "In progress", variant: "default" },
  awaiting_verification: { label: "Awaiting verification", variant: "warning" },
  completed: { label: "Completed", variant: "success" },
  cancelled: { label: "Withdrawn", variant: "muted" },
};

export function AssignmentBadge({ status, overdue, expired }: { status: AssignmentStatus; overdue?: boolean; expired?: boolean }) {
  if (overdue) return <Badge variant="destructive">Overdue</Badge>;
  if (expired) return <Badge variant="destructive">Expired</Badge>;
  return <Badge variant={STATUS[status].variant}>{STATUS[status].label}</Badge>;
}

export const COMPLIANCE: Record<ComplianceState, { label: string; variant: "success" | "warning" | "destructive" | "secondary" | "muted"; bar: string }> = {
  compliant: { label: "Up to date", variant: "success", bar: "bg-success" },
  expiring: { label: "Expiring soon", variant: "warning", bar: "bg-warning" },
  assigned: { label: "Assigned", variant: "secondary", bar: "bg-primary/60" },
  overdue: { label: "Overdue", variant: "destructive", bar: "bg-destructive" },
  expired: { label: "Expired", variant: "destructive", bar: "bg-destructive/60" },
  missing: { label: "Not assigned", variant: "muted", bar: "bg-muted-foreground/40" },
};
export const COMPLIANCE_ORDER: ComplianceState[] = ["compliant", "expiring", "assigned", "overdue", "expired", "missing"];

export function formatDuration(minutes: number | null): string | null {
  if (!minutes) return null;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h ? (m ? `${h} h ${m} min` : `${h} h`) : `${m} min`;
}

export function validityLabel(months: number | null): string | null {
  if (!months) return null;
  return months % 12 === 0 ? `Renew every ${months / 12 === 1 ? "year" : `${months / 12} years`}` : `Renew every ${months} months`;
}
