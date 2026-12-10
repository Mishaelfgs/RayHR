import { Badge } from "@/components/ui/badge";
import type { ApplicationStage, CandidateSource, RequisitionStatus, VacancyStatus } from "@/types/api";

/** Pipeline columns in order. Closed stages are listed separately. */
export const PIPELINE: ApplicationStage[] = ["applied", "screening", "interview", "offer", "hired"];
export const CLOSED: ApplicationStage[] = ["rejected", "withdrawn"];

export const STAGE_LABEL: Record<ApplicationStage, string> = {
  applied: "Applied",
  screening: "Screening",
  interview: "Interview",
  offer: "Offer",
  hired: "Hired",
  rejected: "Rejected",
  withdrawn: "Withdrawn",
};

/** Verb for the button that moves a candidate into a stage. */
export const MOVE_LABEL: Record<ApplicationStage, string> = {
  applied: "Back to applied",
  screening: "Move to screening",
  interview: "Move to interview",
  offer: "Move to offer",
  hired: "Hire",
  rejected: "Reject",
  withdrawn: "Mark withdrawn",
};

export const SOURCE_LABEL: Record<CandidateSource, string> = {
  careers_site: "Careers site",
  job_board: "Job board",
  referral: "Referral",
  agency: "Agency",
  direct: "Direct",
  internal: "Internal",
  other: "Other",
};

export function StageBadge({ stage }: { stage: ApplicationStage }) {
  const variant = ({
    applied: "muted", screening: "secondary", interview: "default", offer: "warning",
    hired: "success", rejected: "destructive", withdrawn: "muted",
  } as const)[stage];
  return <Badge variant={variant}>{STAGE_LABEL[stage]}</Badge>;
}

export function RequisitionStatusBadge({ status }: { status: RequisitionStatus }) {
  const map = {
    pending_approval: ["warning", "Awaiting approval"], approved: ["success", "Approved"],
    rejected: ["destructive", "Rejected"], cancelled: ["muted", "Cancelled"], filled: ["default", "Filled"],
  } as const;
  const [variant, label] = map[status];
  return <Badge variant={variant}>{label}</Badge>;
}

export function VacancyStatusBadge({ status }: { status: VacancyStatus }) {
  const map = { draft: ["muted", "Draft"], open: ["success", "Open"], closed: ["secondary", "Closed"] } as const;
  const [variant, label] = map[status];
  return <Badge variant={variant}>{label}</Badge>;
}

export function formatSalary(min: number | null, max: number | null, currency: string): string | null {
  if (min === null && max === null) return null;
  const f = new Intl.NumberFormat("en-GB", { style: "currency", currency, maximumFractionDigits: 0 });
  if (min !== null && max !== null) return `${f.format(min)} – ${f.format(max)}`;
  return min !== null ? `From ${f.format(min)}` : `Up to ${f.format(max!)}`;
}
