"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/lib/api";
import type {
  Approval,
  AuditEvent,
  Capabilities,
  CurrentUser,
  DashboardSummary,
  Department,
  EmployeeDetail,
  EmployeeSummary,
  Notification,
  Page,
  SearchHit,
} from "@/types/api";

export const keys = {
  me: ["me"] as const,
  capabilities: ["capabilities"] as const,
  dashboard: ["dashboard"] as const,
  approvals: (status?: string) => ["approvals", status ?? "all"] as const,
  activity: ["activity"] as const,
  notifications: ["notifications"] as const,
  employees: (params: object) => ["employees", params] as const,
  employee: (id: string) => ["employee", id] as const,
  departments: ["departments"] as const,
  search: (q: string) => ["search", q] as const,
};

export const useMe = () => useQuery({ queryKey: keys.me, queryFn: () => api.get<CurrentUser>("/auth/me"), staleTime: 300_000 });

export const useCapabilities = () =>
  useQuery({ queryKey: keys.capabilities, queryFn: () => api.get<Capabilities>("/system/capabilities"), staleTime: 300_000 });

export const useDashboard = (enabled = true) =>
  useQuery({ queryKey: keys.dashboard, queryFn: () => api.get<DashboardSummary>("/dashboard/summary"), enabled });

export const useApprovals = (status?: string, enabled = true) =>
  useQuery({
    queryKey: keys.approvals(status),
    queryFn: () => api.get<Page<Approval>>("/approvals", { status, page_size: 20 }),
    enabled,
  });

export const useActivity = (enabled = true) =>
  useQuery({ queryKey: keys.activity, queryFn: () => api.get<AuditEvent[]>("/activity", { limit: 15 }), enabled });

export const useNotifications = () =>
  useQuery({
    queryKey: keys.notifications,
    queryFn: () => api.get<{ items: Notification[]; unread_count: number }>("/notifications"),
    refetchInterval: 60_000,
  });

export interface EmployeeQuery {
  q?: string;
  department_id?: string;
  status?: string;
  sort?: string;
  direction?: "asc" | "desc";
  page?: number;
  page_size?: number;
}

export const useEmployees = (params: EmployeeQuery) =>
  useQuery({
    queryKey: keys.employees(params),
    queryFn: () => api.get<Page<EmployeeSummary>>("/employees", { ...params }),
    placeholderData: keepPreviousData,
  });

export const useEmployee = (id: string) =>
  useQuery({ queryKey: keys.employee(id), queryFn: () => api.get<EmployeeDetail>(`/employees/${id}`) });

export const useDepartments = () =>
  useQuery({ queryKey: keys.departments, queryFn: () => api.get<Department[]>("/departments") });

export const useSearch = (q: string) =>
  useQuery({
    queryKey: keys.search(q),
    queryFn: () => api.get<SearchHit[]>("/search", { q }),
    enabled: q.trim().length >= 2,
    placeholderData: keepPreviousData,
  });

export function useDecideApproval() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: string; decision: "approve" | "reject"; note?: string }) =>
      api.post<Approval>(`/approvals/${v.id}/decision`, { decision: v.decision, note: v.note || null }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["approvals"] });
      qc.invalidateQueries({ queryKey: keys.dashboard });
      qc.invalidateQueries({ queryKey: keys.activity });
    },
  });
}

export function useMarkNotificationsRead() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id?: string) => (id ? api.post(`/notifications/${id}/read`) : api.post("/notifications/read-all")),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.notifications }),
  });
}

export function useLogout() {
  return useMutation({
    mutationFn: () => api.post("/auth/logout"),
    // Full page load on purpose: discards every cached query from the old session.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    onSettled: () => window.location.assign("/login"),
  });
}
