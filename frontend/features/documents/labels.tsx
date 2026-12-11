import { Eye, EyeOff, Lock, Users } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { DocumentCategory, DocumentVisibility } from "@/types/api";

export const CATEGORY_LABEL: Record<DocumentCategory, string> = {
  contract: "Contract", letter: "Letter", policy: "Policy", identity: "Identity & right to work", qualification: "Qualification",
  payroll: "Payroll", medical: "Medical", performance: "Performance", other: "Other",
};
export const CATEGORIES = Object.keys(CATEGORY_LABEL) as DocumentCategory[];

export const VISIBILITY: Record<DocumentVisibility, { label: string; hint: string; icon: typeof Eye }> = {
  company: { label: "Everyone", hint: "Everyone in the organisation", icon: Users },
  shared: { label: "Employee & manager", hint: "The employee, their line manager and HR", icon: Eye },
  private: { label: "Employee & HR", hint: "The employee and HR, not their manager", icon: EyeOff },
  hr_only: { label: "HR only", hint: "HR only; the employee can't see it", icon: Lock },
};

export function VisibilityBadge({ v }: { v: DocumentVisibility }) {
  const { label, icon: Icon } = VISIBILITY[v];
  return <Badge variant={v === "hr_only" ? "warning" : "outline"} title={VISIBILITY[v].hint}><Icon className="size-3" /> {label}</Badge>;
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export const ACCEPT = ".pdf,.png,.jpg,.jpeg,.docx,.xlsx,.txt,.csv";
export const MAX_BYTES = 10 * 1024 * 1024;
