"use client";

import { useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, Lock, Mail, MapPin } from "lucide-react";

import { EmptyState, ErrorState } from "@/components/common/states";
import { EmploymentStatusBadge } from "@/components/common/status-badges";
import { Avatar } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api";
import { cn, formatDate, humanize } from "@/lib/utils";
import { useEmployee } from "@/services/queries";
import type { EmployeeDetail } from "@/types/api";

const TABS = [
  { key: "overview", label: "Overview" },
  { key: "personal", label: "Personal" },
  { key: "employment", label: "Employment" },
  { key: "documents", label: "Documents", phase: 3 },
  { key: "leave", label: "Leave history", phase: 3 },
  { key: "performance", label: "Performance", phase: 3 },
  { key: "activity", label: "Activity", phase: 3 },
] as const;

function Field({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <dt className="text-muted-foreground text-xs">{label}</dt>
      <dd className="mt-1 text-sm">{value ?? <span className="text-muted-foreground">—</span>}</dd>
    </div>
  );
}

export function EmployeeProfileRoute() {
  const { id } = useParams<{ id: string }>();
  return <EmployeeProfile id={id} />;
}

export function EmployeeProfile({ id }: { id: string }) {
  const { data: e, isLoading, error, refetch } = useEmployee(id);
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("overview");

  if (isLoading) return <div className="space-y-4"><Skeleton className="h-32 rounded-xl" /><Skeleton className="h-64 rounded-xl" /></div>;
  if (error) {
    return error instanceof ApiError && error.status === 404 ? (
      <Card><EmptyState icon={Lock} title="Employee not found" description="The record doesn't exist or isn't in your organisation.">
        <Button asChild variant="outline" size="sm"><Link href="/people">Back to directory</Link></Button>
      </EmptyState></Card>
    ) : <Card><ErrorState message={error.message} onRetry={() => refetch()} /></Card>;
  }
  if (!e) return null;
  const active = TABS.find((t) => t.key === tab)!;

  return (
    <div className="space-y-4">
      <Button asChild variant="ghost" size="sm" className="-ml-2"><Link href="/people"><ArrowLeft /> Directory</Link></Button>
      <Card className="p-5">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center">
          <Avatar name={e.full_name} className="size-14 text-base" />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-xl font-semibold tracking-tight">{e.full_name}</h1>
              <EmploymentStatusBadge status={e.employment_status} />
            </div>
            <p className="text-muted-foreground mt-0.5 text-sm">{e.job_title}{e.department && <> · {e.department.name}</>}</p>
            <p className="text-muted-foreground mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
              <span className="flex items-center gap-1"><Mail className="size-3.5" />{e.work_email}</span>
              {e.work_location && <span className="flex items-center gap-1"><MapPin className="size-3.5" />{e.work_location}</span>}
              <span>{e.employee_number}</span>
            </p>
          </div>
        </div>
      </Card>

      <div className="border-b" role="tablist">
        <div className="-mb-px flex gap-1 overflow-x-auto">
          {TABS.map((t) => (
            <button key={t.key} role="tab" aria-selected={tab === t.key} onClick={() => setTab(t.key)}
                    className={cn("border-b-2 px-3 py-2 text-sm whitespace-nowrap transition-colors",
                      tab === t.key ? "border-primary text-foreground font-medium" : "text-muted-foreground hover:text-foreground border-transparent")}>
              {t.label}
            </button>
          ))}
        </div>
      </div>

      <Card>
        <CardHeader><CardTitle>{active.label}</CardTitle></CardHeader>
        <CardContent>
          {"phase" in active ? (
            <EmptyState icon={Lock} title={`${active.label} arrives with its module`}
                        description={`This tab will show real ${active.label.toLowerCase()} records once the module is delivered in Phase ${active.phase}.`} />
          ) : tab === "personal" ? <Personal e={e} /> : tab === "employment" ? <Employment e={e} /> : <Overview e={e} />}
        </CardContent>
      </Card>
    </div>
  );
}

function Overview({ e }: { e: EmployeeDetail }) {
  return (
    <dl className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
      <Field label="Job title" value={e.job_title} />
      <Field label="Department" value={e.department?.name} />
      <Field label="Reports to" value={e.manager ? <Link className="text-primary hover:underline" href={`/people/${e.manager.id}`}>{e.manager.full_name}</Link> : null} />
      <Field label="Start date" value={formatDate(e.hire_date)} />
      <Field label="Employment type" value={humanize(e.employment_type)} />
      <Field label="Location" value={e.work_location} />
    </dl>
  );
}

function Personal({ e }: { e: EmployeeDetail }) {
  if (!("date_of_birth" in e)) {
    return <EmptyState icon={Lock} title="Restricted personal information"
                       description="Personal contact details and date of birth are visible only to roles with the employees.read_sensitive permission." />;
  }
  return (
    <dl className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
      <Field label="Legal name" value={`${e.first_name} ${e.last_name}`} />
      <Field label="Preferred name" value={e.preferred_name} />
      <Field label="Date of birth" value={e.date_of_birth ? formatDate(e.date_of_birth) : null} />
      <Field label="Personal email" value={e.personal_email} />
      <Field label="Phone" value={e.phone} />
    </dl>
  );
}

function Employment({ e }: { e: EmployeeDetail }) {
  return (
    <dl className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
      <Field label="Employee number" value={e.employee_number} />
      <Field label="Status" value={<EmploymentStatusBadge status={e.employment_status} />} />
      <Field label="Employment type" value={humanize(e.employment_type)} />
      <Field label="Start date" value={formatDate(e.hire_date)} />
      <Field label="End date" value={e.termination_date ? formatDate(e.termination_date) : null} />
      <Field label="Record last updated" value={formatDate(e.updated_at)} />
    </dl>
  );
}
