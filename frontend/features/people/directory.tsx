"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ArrowDown, ArrowUp, Building2, ChevronLeft, ChevronRight, Search, UserPlus, Users } from "lucide-react";

import { EmptyState, ErrorState, PageHeader, RestrictedState } from "@/components/common/states";
import { EmploymentStatusBadge } from "@/components/common/status-badges";
import { Avatar } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { can } from "@/lib/permissions";
import { formatDate, humanize } from "@/lib/utils";
import { type EmployeeQuery, useDepartments, useEmployees, useMe } from "@/services/queries";
import { EmployeeFormDialog } from "./employee-form";

const STATUSES = ["active", "onboarding", "on_leave", "suspended", "terminated"];
const PAGE_SIZE = 20;

export function PeopleDirectory() {
  const { data: me } = useMe();
  const params = useSearchParams();
  const [q, setQ] = useState("");
  const [debouncedQ, setDebouncedQ] = useState("");
  const [query, setQuery] = useState<EmployeeQuery>({
    department_id: params.get("department") ?? undefined,
    status: params.get("status") ?? undefined,
    sort: "last_name",
    direction: "asc",
    page: 1,
    page_size: PAGE_SIZE,
  });
  useEffect(() => {
    const t = setTimeout(() => setDebouncedQ(q), 250);
    return () => clearTimeout(t);
  }, [q]);

  const allowed = can(me, "employees.read");
  const [adding, setAdding] = useState(false);
  const list = useEmployees({ ...query, q: debouncedQ || undefined });
  const departments = useDepartments();
  const data = list.data;
  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  const sortBy = (sort: string) =>
    setQuery((s) => ({ ...s, sort, page: 1, direction: s.sort === sort && s.direction === "asc" ? "desc" : "asc" }));
  const sortProps = { sort: query.sort, direction: query.direction, onSort: sortBy };

  if (me && !allowed) return <Card><RestrictedState permission="employees.read" /></Card>;

  return (
    <div>
      <PageHeader
        title="People"
        description={data ? `${data.total.toLocaleString()} employee record${data.total === 1 ? "" : "s"} match your filters` : "Employee directory"}
        actions={<>
          {can(me, "departments.read") && (
            <Button asChild variant="outline"><Link href="/people/organisation"><Building2 /> Organisation</Link></Button>
          )}
          {can(me, "employees.write") && <Button onClick={() => setAdding(true)}><UserPlus /> Add employee</Button>}
        </>}
      />
      {can(me, "employees.write") && <EmployeeFormDialog open={adding} onOpenChange={setAdding} />}
      <Card>
        <div className="flex flex-col gap-3 border-b p-4 md:flex-row md:items-center">
          <div className="relative flex-1">
            <Search className="text-muted-foreground absolute top-1/2 left-3 size-4 -translate-y-1/2" />
            <Input value={q} onChange={(e) => { setQ(e.target.value); setQuery((s) => ({ ...s, page: 1 })); }}
                   placeholder="Search name, email, number or job title" className="pl-9" aria-label="Search employees" />
          </div>
          <Select value={query.department_id ?? "all"}
                  onValueChange={(v) => setQuery((s) => ({ ...s, page: 1, department_id: v === "all" ? undefined : v }))}>
            <SelectTrigger className="md:w-52" aria-label="Department"><SelectValue placeholder="Department" /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All departments</SelectItem>
              {departments.data?.map((d) => <SelectItem key={d.id} value={d.id}>{d.name}</SelectItem>)}
            </SelectContent>
          </Select>
          <Select value={query.status ?? "all"}
                  onValueChange={(v) => setQuery((s) => ({ ...s, page: 1, status: v === "all" ? undefined : v }))}>
            <SelectTrigger className="md:w-44" aria-label="Status"><SelectValue placeholder="Status" /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All statuses</SelectItem>
              {STATUSES.map((s) => <SelectItem key={s} value={s}>{humanize(s)}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>

        {list.isError ? (
          <ErrorState message={list.error.message} onRetry={() => list.refetch()} />
        ) : !data ? (
          <div className="space-y-2 p-4">{Array.from({ length: 8 }).map((_, i) => <Skeleton key={i} className="h-11" />)}</div>
        ) : data.items.length === 0 ? (
          <EmptyState icon={Users} title="No employees found" description="Try a different search or clear the filters." />
        ) : (
          <Table className={list.isFetching ? "opacity-70 transition-opacity" : undefined}>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <SortHead {...sortProps} field="last_name">Employee</SortHead>
                <SortHead {...sortProps} field="job_title">Job title</SortHead>
                <TableHead className="hidden md:table-cell">Department</TableHead>
                <TableHead className="hidden lg:table-cell">Manager</TableHead>
                <TableHead>Status</TableHead>
                <SortHead {...sortProps} field="hire_date" className="hidden sm:table-cell">Start date</SortHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.items.map((e) => (
                <TableRow key={e.id} className="relative">
                  <TableCell>
                    <Link href={`/people/${e.id}`} className="flex items-center gap-3 after:absolute after:inset-0">
                      <Avatar name={e.full_name} />
                      <span className="min-w-0">
                        <span className="block font-medium">{e.full_name}</span>
                        <span className="text-muted-foreground block text-xs">{e.employee_number} · {e.work_email}</span>
                      </span>
                    </Link>
                  </TableCell>
                  <TableCell>{e.job_title}</TableCell>
                  <TableCell className="hidden md:table-cell">{e.department?.name ?? <span className="text-muted-foreground">—</span>}</TableCell>
                  <TableCell className="text-muted-foreground hidden lg:table-cell">{e.manager?.full_name ?? "—"}</TableCell>
                  <TableCell><EmploymentStatusBadge status={e.employment_status} /></TableCell>
                  <TableCell className="text-muted-foreground hidden tabular-nums sm:table-cell">{formatDate(e.hire_date)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}

        {data && data.total > 0 && (
          <div className="flex items-center justify-between border-t px-4 py-3 text-sm">
            <p className="text-muted-foreground">
              Page {query.page} of {pages}
            </p>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" disabled={query.page === 1}
                      onClick={() => setQuery((s) => ({ ...s, page: (s.page ?? 1) - 1 }))}>
                <ChevronLeft /> Previous
              </Button>
              <Button variant="outline" size="sm" disabled={(query.page ?? 1) >= pages}
                      onClick={() => setQuery((s) => ({ ...s, page: (s.page ?? 1) + 1 }))}>
                Next <ChevronRight />
              </Button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}

function SortHead({
  field, children, className, sort, direction, onSort,
}: {
  field: string; children: React.ReactNode; className?: string; sort?: string; direction?: "asc" | "desc";
  onSort: (field: string) => void;
}) {
  const active = sort === field;
  return (
    <TableHead className={className} aria-sort={active ? (direction === "asc" ? "ascending" : "descending") : "none"}>
      <button type="button" onClick={() => onSort(field)} className="hover:text-foreground inline-flex items-center gap-1">
        {children}
        {active && (direction === "asc" ? <ArrowUp className="size-3" /> : <ArrowDown className="size-3" />)}
      </button>
    </TableHead>
  );
}
