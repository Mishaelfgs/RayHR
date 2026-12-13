"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/lib/api";
import type {
  CustomReport,
  CustomReportInput,
  ReportDefinition,
  ReportPreview,
  ReportRecipient,
  ReportRun,
  ReportSchedule,
  RunInput,
  ScheduleInput,
  Analytics,
  Briefing,
  BriefingOverview,
  LinkResult,
  SsoConfigInput,
  SsoOverview,
  PermissionInfo,
  RoleAdmin,
  UserAdmin,
  AgentAction,
  AgentCatalogue,
  AgentConversation,
  AgentConversationDetail,
  AgentPolicy,
  AgentPolicyInput,
  AgentRun,
  AgentStatus,
  AgentSummary,
  OversightRun,
  AckStatus,
  KnowledgeSource,
  KnowledgePolicy,
  LibrarySummary,
  PolicySearchResults,
  JobInfo,
  JobRun,
  EmailDeliveryStatus,
  EmailMessage,
  DocTemplate,
  DocumentsSummary,
  HRDocument,
  TemplateInput,
  AssignResult,
  ComplianceReport,
  Course,
  CourseAssignment,
  CourseInput,
  LearningSummary,
  AbsenceReport,
  AttendanceCorrection,
  AttendanceStatus,
  Timesheet,
  TimeRecord,
  TimesInput,
  CheckIn,
  CycleInput,
  Goal,
  GoalInput,
  GoalStatus,
  PerformanceCycle,
  PerformanceSummary,
  Review,
  ReviewEvent,
  Approval,
  AuditEvent,
  Capabilities,
  CurrentUser,
  DashboardSummary,
  Department,
  EmergencyContact,
  EmergencyContactInput,
  EmployeeDetail,
  EmployeeEvent,
  EmployeeSummary,
  EmployeeWrite,
  Holiday,
  LeaveAdjustment,
  LeaveBalance,
  LeavePreview,
  LeaveRequest,
  LeaveRequestInput,
  LeaveType,
  Notification,
  Page,
  Position,
  SearchHit,
  Application,
  ApplicationEvent,
  ApplicationStage,
  Candidate,
  CandidateDetail,
  CandidateInput,
  RecruitmentSummary,
  Requisition,
  RequisitionInput,
  Vacancy,
  AutomationCatalogue,
  AutomationSummary,
  RunDetail,
  Workflow,
  WorkflowInput,
  WorkflowRun,
  ScreeningOverview,
  ScreeningSummary,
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
  positions: ["positions"] as const,
  history: (id: string) => ["employee", id, "history"] as const,
  reports: (id: string) => ["employee", id, "reports"] as const,
  contacts: (id: string) => ["employee", id, "contacts"] as const,
  leaveTypes: (all: boolean) => ["leave", "types", all] as const,
  holidays: (year: number) => ["leave", "holidays", year] as const,
  balances: (employeeId: string | undefined, year: number) => ["leave", "balances", employeeId ?? "me", year] as const,
  leaveRequests: (params: object) => ["leave", "requests", params] as const,
  adjustments: (employeeId: string, year: number) => ["leave", "adjustments", employeeId, year] as const,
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
  useQuery({ queryKey: keys.employee(id), queryFn: () => api.get<EmployeeDetail>(`/employees/${id}`), enabled: !!id });

// --- Workforce analytics ---------------------------------------------------------------------

export type AnalyticsView = { months: number; department_id?: string };

export const useAnalytics = (view: AnalyticsView, enabled = true) =>
  useQuery({
    queryKey: ["analytics", view.months, view.department_id ?? null],
    queryFn: () => api.get<Analytics>("/analytics", view),
    placeholderData: keepPreviousData,
    enabled,
  });

export const useBriefings = (view: AnalyticsView, enabled = true) =>
  useQuery({
    queryKey: ["analytics", "briefings", view.months, view.department_id ?? null],
    queryFn: () => api.get<BriefingOverview>("/analytics/briefings", view),
    placeholderData: keepPreviousData,
    enabled,
  });

export function useGenerateBriefing() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (view: AnalyticsView) =>
      api.post<Briefing>("/analytics/briefings", { months: view.months, department_id: view.department_id ?? null }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["analytics", "briefings"] });
      qc.invalidateQueries({ queryKey: ["agents"] });
    },
  });
}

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
      // Decisions apply their effect (leave status, termination) in the same transaction.
      qc.invalidateQueries({ queryKey: ["leave"] });
      qc.invalidateQueries({ queryKey: ["attendance"] });
      qc.invalidateQueries({ queryKey: ["employee"] });
      qc.invalidateQueries({ queryKey: ["employees"] });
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

// ---- People management -------------------------------------------------------------

export const useEmployeeHistory = (id: string, enabled = true) =>
  useQuery({ queryKey: keys.history(id), queryFn: () => api.get<EmployeeEvent[]>(`/employees/${id}/history`), enabled });

export const useDirectReports = (id: string) =>
  useQuery({
    queryKey: keys.reports(id),
    queryFn: () => api.get<EmployeeSummary[]>(`/employees/${id}/reports`),
    enabled: !!id,
  });

export const useEmergencyContacts = (id: string, enabled: boolean) =>
  useQuery({
    queryKey: keys.contacts(id),
    queryFn: () => api.get<EmergencyContact[]>(`/employees/${id}/emergency-contacts`),
    enabled,
  });

export const usePositions = (enabled = true) =>
  useQuery({ queryKey: keys.positions, queryFn: () => api.get<Position[]>("/positions"), enabled });

/** Invalidates everything derived from employee records. */
function invalidatePeople(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: ["employees"] });
  qc.invalidateQueries({ queryKey: ["employee"] });
  qc.invalidateQueries({ queryKey: keys.departments });
  qc.invalidateQueries({ queryKey: keys.positions });
  qc.invalidateQueries({ queryKey: keys.dashboard });
  qc.invalidateQueries({ queryKey: keys.activity });
}

export function useCreateEmployee() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: EmployeeWrite) => api.post<EmployeeDetail>("/employees", body),
    onSuccess: () => invalidatePeople(qc),
  });
}

export function useUpdateEmployee(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: EmployeeWrite) => api.patch<EmployeeDetail>(`/employees/${id}`, body),
    onSuccess: () => invalidatePeople(qc),
  });
}

export function useCancelTermination(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { reason: string }) => api.post<EmployeeDetail>(`/employees/${id}/termination/cancel`, body),
    onSuccess: (emp) => {
      qc.setQueryData(keys.employee(id), emp);
      qc.invalidateQueries({ queryKey: keys.history(id) });
      qc.invalidateQueries({ queryKey: keys.activity });
    },
  });
}

export function useRequestTermination(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { termination_date: string; reason: string }) =>
      api.post<Approval>(`/employees/${id}/termination`, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.history(id) });
      qc.invalidateQueries({ queryKey: ["approvals"] });
      qc.invalidateQueries({ queryKey: keys.dashboard });
      qc.invalidateQueries({ queryKey: keys.activity });
    },
  });
}

export function useSaveEmergencyContact(employeeId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: EmergencyContactInput & { id?: string }) =>
      id
        ? api.put<EmergencyContact>(`/employees/${employeeId}/emergency-contacts/${id}`, body)
        : api.post<EmergencyContact>(`/employees/${employeeId}/emergency-contacts`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.contacts(employeeId) }),
  });
}

export function useDeleteEmergencyContact(employeeId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.delete(`/employees/${employeeId}/emergency-contacts/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.contacts(employeeId) }),
  });
}

export function useSaveDepartment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id?: string; name?: string; code?: string; description?: string | null;
      parent_id?: string | null; head_employee_id?: string | null; is_active?: boolean }) =>
      id ? api.patch<Department>(`/departments/${id}`, body) : api.post<Department>("/departments", body),
    onSuccess: () => invalidatePeople(qc),
  });
}

export function useSavePosition() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id?: string; title?: string; code?: string; department_id?: string | null;
      grade?: string | null; budgeted_headcount?: number; is_active?: boolean }) =>
      id ? api.patch<Position>(`/positions/${id}`, body) : api.post<Position>("/positions", body),
    onSuccess: () => invalidatePeople(qc),
  });
}

// ---- Leave ---------------------------------------------------------------------------

export const useLeaveTypes = (includeInactive = false) =>
  useQuery({
    queryKey: keys.leaveTypes(includeInactive),
    queryFn: () => api.get<LeaveType[]>("/leave/types", { include_inactive: includeInactive || undefined }),
  });

export const useHolidays = (year: number) =>
  useQuery({ queryKey: keys.holidays(year), queryFn: () => api.get<Holiday[]>("/leave/holidays", { year }) });

export const useLeaveBalances = (employeeId: string | undefined, year: number, enabled = true) =>
  useQuery({
    queryKey: keys.balances(employeeId, year),
    queryFn: () => api.get<LeaveBalance[]>("/leave/balances", { employee_id: employeeId, year }),
    enabled,
    retry: false,
  });

export interface LeaveRequestQuery {
  status?: string;
  employee_id?: string;
  year?: number;
  page?: number;
  page_size?: number;
}

export const useLeaveRequests = (params: LeaveRequestQuery, enabled = true) =>
  useQuery({
    queryKey: keys.leaveRequests(params),
    queryFn: () => api.get<Page<LeaveRequest>>("/leave/requests", { ...params }),
    placeholderData: keepPreviousData,
    enabled,
  });

export const useLeaveAdjustments = (employeeId: string, year: number, enabled: boolean) =>
  useQuery({
    queryKey: keys.adjustments(employeeId, year),
    queryFn: () => api.get<LeaveAdjustment[]>("/leave/adjustments", { employee_id: employeeId, year }),
    enabled,
  });

/** Server-side preview: working days, balance impact and approver. Saves nothing. */
export const useLeavePreview = (input: LeaveRequestInput | null) =>
  useQuery({
    queryKey: ["leave", "preview", input],
    queryFn: () => api.post<LeavePreview>("/leave/requests/preview", input),
    enabled: !!input,
    placeholderData: keepPreviousData,
    retry: false,
  });

function invalidateLeave(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: ["leave"] });
  qc.invalidateQueries({ queryKey: ["approvals"] });
  qc.invalidateQueries({ queryKey: keys.dashboard });
  qc.invalidateQueries({ queryKey: keys.activity });
  qc.invalidateQueries({ queryKey: keys.notifications });
}

export function useSubmitLeave() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: LeaveRequestInput) => api.post<LeaveRequest>("/leave/requests", body),
    onSuccess: () => invalidateLeave(qc),
  });
}

export function useCancelLeave() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<LeaveRequest>(`/leave/requests/${id}/cancel`),
    onSuccess: () => invalidateLeave(qc),
  });
}

export function useDecideLeave() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { approvalId: string; decision: "approve" | "reject"; note?: string }) =>
      api.post<Approval>(`/approvals/${v.approvalId}/decision`, { decision: v.decision, note: v.note || null }),
    onSuccess: () => invalidateLeave(qc),
  });
}

export function useSaveLeaveType() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: Partial<LeaveType> & { id?: string }) =>
      id ? api.patch<LeaveType>(`/leave/types/${id}`, body) : api.post<LeaveType>("/leave/types", body),
    onSuccess: () => invalidateLeave(qc),
  });
}

export function useAddHoliday() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { holiday_date: string; name: string }) => api.post<Holiday>("/leave/holidays", body),
    onSuccess: () => invalidateLeave(qc),
  });
}

export function useDeleteHoliday() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.delete(`/leave/holidays/${id}`),
    onSuccess: () => invalidateLeave(qc),
  });
}

export function useAddAdjustment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { employee_id: string; leave_type_id: string; year: number; days: number; reason: string }) =>
      api.post<LeaveAdjustment>("/leave/adjustments", body),
    onSuccess: () => invalidateLeave(qc),
  });
}

// ---- Recruitment ---------------------------------------------------------------------

export const useRecruitmentSummary = (enabled = true) =>
  useQuery({ queryKey: ["recruitment", "summary"], queryFn: () => api.get<RecruitmentSummary>("/recruitment/summary"), enabled });

export const useRequisitions = (params: { status?: string; page?: number }, enabled = true) =>
  useQuery({
    queryKey: ["recruitment", "requisitions", params],
    queryFn: () => api.get<Page<Requisition>>("/recruitment/requisitions", { ...params, page_size: 25 }),
    placeholderData: keepPreviousData,
    enabled,
  });

export const useVacancies = (status?: string, enabled = true) =>
  useQuery({
    queryKey: ["recruitment", "vacancies", status ?? "all"],
    queryFn: () => api.get<Vacancy[]>("/recruitment/vacancies", { status }),
    enabled,
  });

export const useVacancy = (id: string) =>
  useQuery({ queryKey: ["recruitment", "vacancy", id], queryFn: () => api.get<Vacancy>(`/recruitment/vacancies/${id}`), enabled: !!id });

export const useApplications = (vacancyId: string) =>
  useQuery({
    queryKey: ["recruitment", "applications", vacancyId],
    queryFn: () => api.get<Application[]>(`/recruitment/vacancies/${vacancyId}/applications`),
    enabled: !!vacancyId,
  });

export const useApplication = (id: string | null) =>
  useQuery({
    queryKey: ["recruitment", "application", id],
    queryFn: () => api.get<Application>(`/recruitment/applications/${id}`),
    enabled: !!id,
  });

export const useApplicationEvents = (id: string | null) =>
  useQuery({
    queryKey: ["recruitment", "application", id, "events"],
    queryFn: () => api.get<ApplicationEvent[]>(`/recruitment/applications/${id}/events`),
    enabled: !!id,
  });

export const useCandidates = (q: string, page: number, enabled = true) =>
  useQuery({
    queryKey: ["recruitment", "candidates", q, page],
    queryFn: () => api.get<Page<Candidate>>("/recruitment/candidates", { q: q || undefined, page, page_size: 25 }),
    placeholderData: keepPreviousData,
    enabled,
  });

export const useCandidate = (id: string | null) =>
  useQuery({
    queryKey: ["recruitment", "candidate", id],
    queryFn: () => api.get<CandidateDetail>(`/recruitment/candidates/${id}`),
    enabled: !!id,
  });

function invalidateRecruitment(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: ["recruitment"] });
  qc.invalidateQueries({ queryKey: ["approvals"] });
  qc.invalidateQueries({ queryKey: keys.dashboard });
  qc.invalidateQueries({ queryKey: keys.activity });
}

export function useCreateRequisition() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: RequisitionInput) => api.post<Requisition>("/recruitment/requisitions", body),
    onSuccess: () => invalidateRecruitment(qc),
  });
}

export function useCancelRequisition() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: string; reason: string }) =>
      api.post<Requisition>(`/recruitment/requisitions/${v.id}/cancel`, { reason: v.reason }),
    onSuccess: () => invalidateRecruitment(qc),
  });
}

export function useSaveVacancy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id?: string; requisition_id?: string; title?: string | null; description?: string;
      requirements?: string | null; location?: string | null; closes_on?: string | null }) =>
      id ? api.patch<Vacancy>(`/recruitment/vacancies/${id}`, body) : api.post<Vacancy>("/recruitment/vacancies", body),
    onSuccess: () => invalidateRecruitment(qc),
  });
}

export function useVacancyStatus() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: string; action: "open" | "close" }) =>
      api.post<Vacancy>(`/recruitment/vacancies/${v.id}/status`, { action: v.action }),
    onSuccess: () => invalidateRecruitment(qc),
  });
}

export function useAddApplication(vacancyId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { candidate_id?: string; candidate?: CandidateInput; note?: string | null }) =>
      api.post<Application>(`/recruitment/vacancies/${vacancyId}/applications`, body),
    onSuccess: () => invalidateRecruitment(qc),
  });
}

export function useMoveApplication() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: string; to_stage: ApplicationStage; note?: string | null }) =>
      api.post<Application>(`/recruitment/applications/${v.id}/move`, { to_stage: v.to_stage, note: v.note || null }),
    onSuccess: () => invalidateRecruitment(qc),
  });
}

export const useScreening = (id: string) =>
  useQuery({
    queryKey: ["recruitment", "application", id, "screening"],
    queryFn: () => api.get<ScreeningOverview>(`/recruitment/applications/${id}/screening`),
  });

export function useGenerateScreening() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<ScreeningSummary>(`/recruitment/applications/${id}/screening`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["recruitment", "application"] });
      qc.invalidateQueries({ queryKey: ["agents"] });
    },
  });
}

export function useAddApplicationNote() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: string; note: string }) => api.post(`/recruitment/applications/${v.id}/notes`, { note: v.note }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["recruitment", "application"] }),
  });
}

export function useHire() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; employee_number: string; work_email: string; hire_date: string;
      job_title?: string | null; note?: string | null }) =>
      api.post<Application>(`/recruitment/applications/${id}/hire`, body),
    onSuccess: () => {
      invalidateRecruitment(qc);
      qc.invalidateQueries({ queryKey: ["employees"] });
      qc.invalidateQueries({ queryKey: keys.positions });
    },
  });
}

export function useSaveCandidate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: Partial<CandidateInput> & { id?: string }) =>
      id ? api.patch<Candidate>(`/recruitment/candidates/${id}`, body) : api.post<Candidate>("/recruitment/candidates", body),
    onSuccess: () => invalidateRecruitment(qc),
  });
}

// ---- Performance ---------------------------------------------------------------------------

function invalidatePerformance(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: ["performance"] });
  qc.invalidateQueries({ queryKey: keys.activity });
}

export const usePerformanceSummary = (enabled = true) =>
  useQuery({ queryKey: ["performance", "summary"], queryFn: () => api.get<PerformanceSummary>("/performance/summary"), enabled });

export const useCycles = (enabled = true) =>
  useQuery({ queryKey: ["performance", "cycles"], queryFn: () => api.get<PerformanceCycle[]>("/performance/cycles"), enabled });

export const useReviews = (params: { scope: "mine" | "team" | "all"; cycle_id?: string; status?: string; page?: number }, enabled = true) =>
  useQuery({
    queryKey: ["performance", "reviews", params],
    queryFn: () => api.get<Page<Review>>("/performance/reviews", { ...params, page_size: 50 }),
    placeholderData: keepPreviousData,
    enabled,
  });

export const useReview = (id: string) =>
  useQuery({ queryKey: ["performance", "review", id], queryFn: () => api.get<Review>(`/performance/reviews/${id}`), enabled: !!id });

export const useReviewEvents = (id: string) =>
  useQuery({ queryKey: ["performance", "review", id, "events"], queryFn: () => api.get<ReviewEvent[]>(`/performance/reviews/${id}/events`), enabled: !!id });

export const useGoals = (params: { mine?: boolean; employee_id?: string; cycle_id?: string; status?: GoalStatus }, enabled = true) =>
  useQuery({
    queryKey: ["performance", "goals", params],
    queryFn: () => api.get<Goal[]>("/performance/goals", params),
    placeholderData: keepPreviousData,
    enabled,
  });

export const useGoalCheckIns = (id: string | null) =>
  useQuery({ queryKey: ["performance", "goal", id, "check-ins"], queryFn: () => api.get<CheckIn[]>(`/performance/goals/${id}/check-ins`), enabled: !!id });

export function useSaveCycle() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: Partial<CycleInput> & { id?: string }) =>
      id ? api.patch<PerformanceCycle>(`/performance/cycles/${id}`, body) : api.post<PerformanceCycle>("/performance/cycles", body),
    onSuccess: () => invalidatePerformance(qc),
  });
}

export function useCycleAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, action }: { id: string; action: "activate" | "sync" | "close" }) =>
      api.post<{ created: number; cycle: PerformanceCycle } | PerformanceCycle>(`/performance/cycles/${id}/${action}`),
    onSuccess: () => invalidatePerformance(qc),
  });
}

export function useSaveSelfAssessment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; text: string | null; self_rating: number | null; submit: boolean }) =>
      api.put<Review>(`/performance/reviews/${id}/self`, body),
    onSuccess: () => invalidatePerformance(qc),
  });
}

export function useSaveManagerAssessment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; text: string | null; rating: number | null; submit: boolean }) =>
      api.put<Review>(`/performance/reviews/${id}/manager`, body),
    onSuccess: () => invalidatePerformance(qc),
  });
}

export function useAcknowledgeReview() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, comment }: { id: string; comment: string | null }) =>
      api.post<Review>(`/performance/reviews/${id}/acknowledge`, { comment }),
    onSuccess: () => invalidatePerformance(qc),
  });
}

export function useReviewIntervention() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, action, note }: { id: string; action: "reopen" | "skip-self"; note: string }) =>
      api.post<Review>(`/performance/reviews/${id}/${action}`, { note }),
    onSuccess: () => invalidatePerformance(qc),
  });
}

export function useReassignReviewer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, reviewer_id, note }: { id: string; reviewer_id: string; note: string | null }) =>
      api.post<Review>(`/performance/reviews/${id}/reviewer`, { reviewer_id, note }),
    onSuccess: () => invalidatePerformance(qc),
  });
}

export function useSaveGoal() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: Partial<GoalInput> & { id?: string }) =>
      id ? api.patch<Goal>(`/performance/goals/${id}`, body) : api.post<Goal>("/performance/goals", body),
    onSuccess: () => invalidatePerformance(qc),
  });
}

export function useGoalCheckIn() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; progress: number; status: GoalStatus; note: string | null }) =>
      api.post<Goal>(`/performance/goals/${id}/check-ins`, body),
    onSuccess: () => invalidatePerformance(qc),
  });
}

// ---- Attendance ----------------------------------------------------------------------------

function invalidateAttendance(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: ["attendance"] });
  qc.invalidateQueries({ queryKey: ["approvals"] });
  qc.invalidateQueries({ queryKey: keys.activity });
}

export const useAttendanceStatus = (enabled = true) =>
  useQuery({ queryKey: ["attendance", "me"], queryFn: () => api.get<AttendanceStatus>("/attendance/me"), enabled });

export const useTimesheet = (employeeId: string, start: string, end: string) =>
  useQuery({
    queryKey: ["attendance", "timesheet", employeeId, start, end],
    queryFn: () => api.get<Timesheet>(`/attendance/timesheet/${employeeId}`, { start, end }),
    enabled: !!employeeId,
    placeholderData: keepPreviousData,
  });

export const useAbsences = (start: string, end: string, enabled = true) =>
  useQuery({
    queryKey: ["attendance", "absences", start, end],
    queryFn: () => api.get<AbsenceReport>("/attendance/absences", { start, end }),
    enabled,
    placeholderData: keepPreviousData,
  });

export const useCorrections = (scope: "mine" | "team", status?: string, enabled = true) =>
  useQuery({
    queryKey: ["attendance", "corrections", scope, status],
    queryFn: () => api.get<AttendanceCorrection[]>("/attendance/corrections", { scope, status }),
    enabled,
  });

export const useAttendanceSettings = () =>
  useQuery({ queryKey: ["attendance", "settings"], queryFn: () => api.get<{ tracking_from: string | null }>("/attendance/settings") });

export function useClock() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ action, ...body }: { action: "clock-in" | "clock-out"; break_minutes?: number; note?: string | null }) =>
      api.post<TimeRecord>(`/attendance/${action}`, body),
    onSuccess: () => invalidateAttendance(qc),
  });
}

export function useRequestCorrection() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: TimesInput & { record_id: string | null; reason: string }) =>
      api.post<AttendanceCorrection>("/attendance/corrections", body),
    onSuccess: () => invalidateAttendance(qc),
  });
}

export function useCancelCorrection() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<AttendanceCorrection>(`/attendance/corrections/${id}/cancel`),
    onSuccess: () => invalidateAttendance(qc),
  });
}

export function useSaveRecord() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: TimesInput & { id?: string; employee_id?: string; reason: string }) =>
      id ? api.put<TimeRecord>(`/attendance/records/${id}`, body) : api.post<TimeRecord>("/attendance/records", body),
    onSuccess: () => invalidateAttendance(qc),
  });
}

export function useDeleteRecord() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) => api.post<void>(`/attendance/records/${id}/delete`, { reason }),
    onSuccess: () => invalidateAttendance(qc),
  });
}

export function useSaveAttendanceSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { tracking_from: string | null }) => api.put<{ tracking_from: string | null }>("/attendance/settings", body),
    onSuccess: () => invalidateAttendance(qc),
  });
}

// ---- Learning -------------------------------------------------------------------------------

function invalidateLearning(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: ["learning"] });
  qc.invalidateQueries({ queryKey: keys.activity });
}

export const useLearningSummary = (enabled = true) =>
  useQuery({ queryKey: ["learning", "summary"], queryFn: () => api.get<LearningSummary>("/learning/summary"), enabled });

export const useCourses = (params: { include_archived?: boolean; q?: string }, enabled = true) =>
  useQuery({
    queryKey: ["learning", "courses", params],
    queryFn: () => api.get<Course[]>("/learning/courses", { ...params, q: params.q || undefined }),
    placeholderData: keepPreviousData,
    enabled,
  });

export const useAssignments = (
  params: { scope: "mine" | "team" | "all"; state?: string; course_id?: string; employee_id?: string; page?: number },
  enabled = true,
) =>
  useQuery({
    queryKey: ["learning", "assignments", params],
    queryFn: () => api.get<Page<CourseAssignment>>("/learning/assignments", { ...params, page_size: 50 }),
    placeholderData: keepPreviousData,
    enabled,
  });

export const useCompliance = (enabled = true) =>
  useQuery({ queryKey: ["learning", "compliance"], queryFn: () => api.get<ComplianceReport>("/learning/compliance"), enabled });

export function useSaveCourse() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, code, ...body }: CourseInput & { id?: string; code?: string }) =>
      id ? api.put<Course>(`/learning/courses/${id}`, body) : api.post<Course>("/learning/courses", { ...body, code }),
    onSuccess: () => invalidateLearning(qc),
  });
}

export function useCourseActive() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) =>
      api.post<Course>(`/learning/courses/${id}/${active ? "restore" : "archive"}`),
    onSuccess: () => invalidateLearning(qc),
  });
}

export function useEnrol() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ courseId, due_date }: { courseId: string; due_date?: string | null }) =>
      api.post<CourseAssignment>(`/learning/courses/${courseId}/enrol`, { due_date: due_date || null }),
    onSuccess: () => invalidateLearning(qc),
  });
}

export function useAssignCourse() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { course_id: string; employee_ids: string[]; due_date?: string | null; note?: string | null }) =>
      api.post<AssignResult>("/learning/assignments", body),
    onSuccess: () => invalidateLearning(qc),
  });
}

export function useAssignMandatory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (courseId: string) => api.post<AssignResult>(`/learning/courses/${courseId}/assign-mandatory`),
    onSuccess: () => invalidateLearning(qc),
  });
}

export function useRecordCompletion() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { course_id: string; employee_id: string; completed_on: string; note: string }) =>
      api.post<CourseAssignment>("/learning/assignments/record", body),
    onSuccess: () => invalidateLearning(qc),
  });
}

export function useAssignmentAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, action, body }: {
      id: string;
      action: "start" | "complete" | "verify" | "cancel";
      body?: Record<string, unknown>;
    }) => api.post<CourseAssignment>(`/learning/assignments/${id}/${action}`, body),
    onSuccess: () => invalidateLearning(qc),
  });
}

// ---- Policy library ---------------------------------------------------------------------------

function invalidateLibrary(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: ["knowledge"] });
  qc.invalidateQueries({ queryKey: ["documents"] });
  qc.invalidateQueries({ queryKey: keys.activity });
}

export const useLibrarySummary = (enabled = true) =>
  useQuery({ queryKey: ["knowledge", "summary"], queryFn: () => api.get<LibrarySummary>("/knowledge/summary"), enabled });

/** The library's policies with their versions. Refreshes every few seconds while a document is waiting to be read. */
export const useLibraryPolicies = (enabled = true) =>
  useQuery({
    queryKey: ["knowledge", "policies"],
    queryFn: () => api.get<KnowledgePolicy[]>("/knowledge/policies"),
    enabled,
    refetchInterval: (q) => (q.state.data?.some((p) => p.versions.some((v) => v.status === "queued")) ? 3000 : false),
  });

export const usePolicySearch = (q: string) =>
  useQuery({
    queryKey: ["knowledge", "search", q],
    queryFn: () => api.get<PolicySearchResults>("/knowledge/search", { q }),
    enabled: q.trim().length >= 2,
    placeholderData: keepPreviousData,
  });

export function useAddToLibrary() {
  const qc = useQueryClient();
  return useMutation({
    /** With policy_id it's a new version of that policy; otherwise a policy of its own, named policy_name or after the document. */
    mutationFn: (body: { document_id: string; effective_from: string | null; policy_id?: string; policy_name?: string }) =>
      api.post<KnowledgeSource>("/knowledge/sources", body),
    onSuccess: () => invalidateLibrary(qc),
  });
}

export function useRenamePolicy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, name }: { id: string; name: string }) => api.patch<KnowledgePolicy>(`/knowledge/policies/${id}`, { name }),
    onSuccess: () => invalidateLibrary(qc),
  });
}

/** File a version under another policy (policy_id), or make it a policy of its own (name). */
export function useMoveVersion() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; policy_id?: string; name?: string }) =>
      api.post<KnowledgeSource>(`/knowledge/sources/${id}/move`, body),
    onSuccess: () => invalidateLibrary(qc),
  });
}

export function useSetEffectiveFrom() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, effective_from }: { id: string; effective_from: string | null }) =>
      api.put<KnowledgeSource>(`/knowledge/sources/${id}`, { effective_from }),
    onSuccess: () => invalidateLibrary(qc),
  });
}

export function useReindexSource() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<KnowledgeSource>(`/knowledge/sources/${id}/reindex`),
    onSuccess: () => invalidateLibrary(qc),
  });
}

export function useRemoveFromLibrary() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.delete(`/knowledge/sources/${id}`),
    onSuccess: () => invalidateLibrary(qc),
  });
}

// ---- Documents ------------------------------------------------------------------------------

function invalidateDocuments(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: ["documents"] });
  qc.invalidateQueries({ queryKey: keys.activity });
}

export const useDocumentsSummary = (enabled = true) =>
  useQuery({ queryKey: ["documents", "summary"], queryFn: () => api.get<DocumentsSummary>("/documents/summary"), enabled });

export const useDocuments = (
  params: { scope: "mine" | "company" | "employee" | "all"; employee_id?: string; category?: string; q?: string; expiring?: boolean; page?: number },
  enabled = true,
) =>
  useQuery({
    queryKey: ["documents", "list", params],
    queryFn: () => api.get<Page<HRDocument>>("/documents", { ...params, page_size: 50 }),
    placeholderData: keepPreviousData,
    enabled,
  });

export const useAckStatus = (id: string | null) =>
  useQuery({ queryKey: ["documents", "acks", id], queryFn: () => api.get<AckStatus>(`/documents/${id}/acknowledgements`), enabled: !!id });

export const useDocTemplates = (includeArchived: boolean, enabled = true) =>
  useQuery({
    queryKey: ["documents", "templates", includeArchived],
    queryFn: () => api.get<DocTemplate[]>("/documents/templates", { include_archived: includeArchived }),
    enabled,
  });

export const usePlaceholders = (enabled = true) =>
  useQuery({
    queryKey: ["documents", "placeholders"],
    queryFn: () => api.get<{ key: string; description: string }[]>("/documents/templates/placeholders"),
    enabled,
    staleTime: Infinity,
  });

export function useUploadDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (form: FormData) => api.upload<HRDocument>("/documents", form),
    onSuccess: () => invalidateDocuments(qc),
  });
}

export function useDeleteDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) => api.post<void>(`/documents/${id}/delete`, { reason }),
    onSuccess: () => invalidateDocuments(qc),
  });
}

export function useAcknowledge() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<HRDocument>(`/documents/${id}/acknowledge`),
    onSuccess: () => invalidateDocuments(qc),
  });
}

export function useSaveTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: TemplateInput & { id?: string }) =>
      id ? api.put<DocTemplate>(`/documents/templates/${id}`, body) : api.post<DocTemplate>("/documents/templates", body),
    onSuccess: () => invalidateDocuments(qc),
  });
}

export function useTemplateActive() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) =>
      api.post<DocTemplate>(`/documents/templates/${id}/${active ? "restore" : "archive"}`),
    onSuccess: () => invalidateDocuments(qc),
  });
}

export function usePreviewTemplate() {
  return useMutation({
    mutationFn: ({ id, employee_id }: { id: string; employee_id: string }) =>
      api.post<{ title: string; text: string }>(`/documents/templates/${id}/preview`, { employee_id }),
  });
}

export function useGenerateDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; employee_id: string; title?: string | null; visibility: string; requires_acknowledgement: boolean }) =>
      api.post<HRDocument>(`/documents/templates/${id}/generate`, body),
    onSuccess: () => invalidateDocuments(qc),
  });
}

// --- Automation ------------------------------------------------------------------------

function invalidateAutomation(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: ["automation"] });
  qc.invalidateQueries({ queryKey: keys.activity });
}

export const useAutomationSummary = (enabled = true) =>
  useQuery({
    queryKey: ["automation", "summary"],
    queryFn: () => api.get<AutomationSummary>("/automation/summary"),
    enabled,
    refetchInterval: 15_000,
  });

export const useAutomationCatalogue = (enabled = true) =>
  useQuery({
    queryKey: ["automation", "catalogue"],
    queryFn: () => api.get<AutomationCatalogue>("/automation/catalogue"),
    enabled,
    staleTime: Infinity,
  });

export const useWorkflows = (enabled = true) =>
  useQuery({ queryKey: ["automation", "workflows"], queryFn: () => api.get<Workflow[]>("/automation/workflows"), enabled });

export const useWorkflowRuns = (params: { workflow_id?: string; status?: string; page?: number }, enabled = true) =>
  useQuery({
    queryKey: ["automation", "runs", params],
    queryFn: () => api.get<Page<WorkflowRun>>("/automation/runs", params),
    enabled,
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  });

export const useWorkflowRun = (id: string | null) =>
  useQuery({
    queryKey: ["automation", "run", id],
    queryFn: () => api.get<RunDetail>(`/automation/runs/${id}`),
    enabled: !!id,
    refetchInterval: (q) => (q.state.data && ["queued", "running"].includes(q.state.data.status) ? 3_000 : false),
  });

export function useSaveWorkflow() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: WorkflowInput & { id?: string }) =>
      id ? api.put<Workflow>(`/automation/workflows/${id}`, body) : api.post<Workflow>("/automation/workflows", body),
    onSuccess: () => invalidateAutomation(qc),
  });
}

export function useWorkflowActive() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) =>
      api.post<Workflow>(`/automation/workflows/${id}/${active ? "activate" : "deactivate"}`),
    onSuccess: () => invalidateAutomation(qc),
  });
}

export function useDeleteWorkflow() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.delete(`/automation/workflows/${id}`),
    onSuccess: () => invalidateAutomation(qc),
  });
}

export function useRunWorkflow() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, employee_id }: { id: string; employee_id?: string | null }) =>
      api.post<RunDetail>(`/automation/workflows/${id}/run`, { employee_id: employee_id ?? null }),
    onSuccess: () => invalidateAutomation(qc),
  });
}

export function useRetryRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<RunDetail>(`/automation/runs/${id}/retry`),
    onSuccess: () => invalidateAutomation(qc),
  });
}

export function useCancelRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) => api.post<RunDetail>(`/automation/runs/${id}/cancel`, { reason }),
    onSuccess: () => invalidateAutomation(qc),
  });
}

// --- Email --------------------------------------------------------------------------

export const useEmailStatus = () =>
  useQuery({ queryKey: ["email", "status"], queryFn: () => api.get<EmailDeliveryStatus>("/email/status"), staleTime: 300_000 });

export const useEmailMessages = (params: { status?: string; q?: string; page?: number }, enabled = true) =>
  useQuery({
    queryKey: ["email", "messages", params],
    queryFn: () => api.get<Page<EmailMessage>>("/email/messages", { ...params, page_size: 25 }),
    enabled,
    placeholderData: keepPreviousData,
    refetchInterval: 15_000,
  });

export function useRetryEmail() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<EmailMessage>(`/email/messages/${id}/retry`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["email"] });
      qc.invalidateQueries({ queryKey: ["automation", "summary"] });
    },
  });
}

export function useSendTestEmail() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post<EmailMessage>("/email/test"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["email"] }),
  });
}

export function useUpdatePreferences() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { email_notifications: boolean }) => api.put<CurrentUser>("/auth/me/preferences", body),
    // Optimistic: the checkbox follows the click; a failure puts it back.
    onMutate: (body) => {
      const previous = qc.getQueryData<CurrentUser>(keys.me);
      if (previous) qc.setQueryData(keys.me, { ...previous, ...body });
      return { previous };
    },
    onError: (_e, _b, ctx) => { if (ctx?.previous) qc.setQueryData(keys.me, ctx.previous); },
    onSuccess: (me) => qc.setQueryData(keys.me, me),
  });
}

// --- Scheduled HR jobs ---------------------------------------------------------------

export const useJobs = (enabled = true) =>
  useQuery({ queryKey: ["automation", "jobs"], queryFn: () => api.get<JobInfo[]>("/automation/jobs"), enabled, refetchInterval: 30_000 });

export const useJobRuns = (params: { job?: string; status?: string; page?: number }, enabled = true) =>
  useQuery({
    queryKey: ["automation", "job-runs", params],
    queryFn: () => api.get<Page<JobRun>>("/automation/jobs/runs", { ...params, page_size: 25 }),
    enabled,
    placeholderData: keepPreviousData,
    refetchInterval: 30_000,
  });

export function useRetryJobRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<JobRun>(`/automation/jobs/runs/${id}/retry`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["automation"] }),
  });
}

// --- AI assistant ----------------------------------------------------------------------

export const useAgentStatus = () =>
  useQuery({ queryKey: ["agents", "status"], queryFn: () => api.get<AgentStatus>("/agents/status") });

export const useAgentCatalogue = (enabled = true) =>
  useQuery({ queryKey: ["agents", "catalogue"], queryFn: () => api.get<AgentCatalogue>("/agents/catalogue"), enabled, staleTime: 300_000 });

export const useConversations = (enabled = true) =>
  useQuery({ queryKey: ["agents", "conversations"], queryFn: () => api.get<AgentConversation[]>("/agents/conversations"), enabled });

export const useConversation = (id: string | null) =>
  useQuery({
    queryKey: ["agents", "conversation", id],
    queryFn: () => api.get<AgentConversationDetail>(`/agents/conversations/${id}`),
    enabled: !!id,
  });

export function useAsk() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { instruction: string; conversation_id?: string | null }) => api.post<AgentRun>("/agents/ask", body),
    onSuccess: (run) => {
      qc.invalidateQueries({ queryKey: ["agents", "conversations"] });
      qc.invalidateQueries({ queryKey: ["agents", "conversation", run.conversation_id] });
      qc.invalidateQueries({ queryKey: ["agents", "status"] });
      // Low-risk actions may have changed records already.
      if (run.actions.some((a) => a.status === "executed")) qc.invalidateQueries();
    },
  });
}

export function useActionDecision() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: "confirm" | "dismiss" }) =>
      api.post<AgentAction>(`/agents/actions/${id}/${decision}`),
    // A confirmed action changes leave, learning and so on: refresh everything.
    onSettled: () => qc.invalidateQueries(),
  });
}

export const useAgentPolicy = (enabled = true) =>
  useQuery({ queryKey: ["agents", "policy"], queryFn: () => api.get<AgentPolicy>("/agents/policy"), enabled });

export function useUpdateAgentPolicy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: AgentPolicyInput) => api.put<AgentPolicy>("/agents/policy", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["agents"] }),
  });
}

export const useAgentSummary = (enabled = true) =>
  useQuery({ queryKey: ["agents", "summary"], queryFn: () => api.get<AgentSummary>("/agents/summary"), enabled, refetchInterval: 60_000 });

export const useAgentRuns = (params: { status?: string; page?: number }, enabled = true) =>
  useQuery({
    queryKey: ["agents", "runs", params],
    queryFn: () => api.get<Page<OversightRun>>("/agents/runs", { ...params, page_size: 25 }),
    enabled,
    placeholderData: keepPreviousData,
  });

// --- User and role administration -------------------------------------------------------

export const useUsers = (params: { q?: string; status?: string; role_id?: string; page?: number }, enabled = true) =>
  useQuery({
    queryKey: ["users", params],
    queryFn: () => api.get<Page<UserAdmin>>("/users", { ...params, page_size: 25 }),
    enabled,
    placeholderData: keepPreviousData,
  });

export const useRoles = (enabled = true) =>
  useQuery({ queryKey: ["roles"], queryFn: () => api.get<RoleAdmin[]>("/roles"), enabled });

export const usePermissionCatalogue = (enabled = true) =>
  useQuery({ queryKey: ["roles", "permissions"], queryFn: () => api.get<PermissionInfo[]>("/roles/permissions"), enabled, staleTime: 3_600_000 });

function useAdminMutation<A, R>(fn: (a: A) => Promise<R>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["users"] });
      qc.invalidateQueries({ queryKey: ["roles"] });
      qc.invalidateQueries({ queryKey: keys.me });
    },
  });
}

export const useInviteUser = () =>
  useAdminMutation((body: { email: string; full_name: string; role_ids: string[]; employee_id: string | null }) =>
    api.post<LinkResult>("/users", body));

export const useUpdateUser = () =>
  useAdminMutation(({ id, ...body }: { id: string; full_name?: string; role_ids?: string[]; employee_id?: string | null }) =>
    api.patch<UserAdmin>(`/users/${id}`, body));

export const useUserAction = () =>
  useAdminMutation(({ id, action }: { id: string; action: "deactivate" | "reactivate" }) =>
    api.post<UserAdmin>(`/users/${id}/${action}`));

export const useSendPasswordLink = () =>
  useAdminMutation((id: string) => api.post<LinkResult>(`/users/${id}/password-link`));

export const useCancelPasswordLink = () =>
  useAdminMutation((id: string) => api.delete<UserAdmin>(`/users/${id}/password-link`));

export const useSaveRole = () =>
  useAdminMutation(({ id, ...body }: { id?: string; name: string; description: string | null; permission_codes: string[] }) =>
    id ? api.patch<RoleAdmin>(`/roles/${id}`, body) : api.post<RoleAdmin>("/roles", body));

export const useDeleteRole = () => useAdminMutation((id: string) => api.delete(`/roles/${id}`));

export function useChangePassword() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { current_password: string; new_password: string }) => api.post<CurrentUser>("/auth/me/password", body),
    onSuccess: (me) => qc.setQueryData(keys.me, me),
  });
}

// --- Single sign-on ---------------------------------------------------------------------

export const useSso = (enabled = true) =>
  useQuery({ queryKey: ["sso"], queryFn: () => api.get<SsoOverview>("/sso"), enabled });

export function useSaveSso() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: SsoConfigInput) => api.put<SsoOverview>("/sso", body),
    onSuccess: (data) => qc.setQueryData(["sso"], data),
  });
}

export const useCheckSso = () =>
  useMutation({ mutationFn: () => api.post<{ ok: boolean; message: string }>("/sso/check") });

export function useDeleteSso() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.delete("/sso"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["sso"] }),
  });
}

// --- Reports ------------------------------------------------------------------------------

export const useReportCatalogue = (enabled = true) =>
  useQuery({ queryKey: ["reports", "catalogue"], queryFn: () => api.get<ReportDefinition[]>("/reports/catalogue"), enabled });

/** Runs the report without storing anything; returns the first rows and the total. */
export const useReportPreview = () =>
  useMutation({ mutationFn: (body: RunInput) => api.post<ReportPreview>("/reports/preview", body) });

/** A preview that follows its inputs, for the report builder; the latest answer wins. */
export const useLiveReportPreview = (body: RunInput | null) =>
  useQuery({
    queryKey: ["reports", "preview", body],
    queryFn: () => api.post<ReportPreview>("/reports/preview", body),
    enabled: !!body,
    retry: false,
    staleTime: 30_000,
    placeholderData: keepPreviousData,
  });

export function useRunReport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: RunInput) => api.post<ReportRun>("/reports/runs", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["reports", "runs"] }),
  });
}

export const useReportRuns = (filters: { report_key?: string; schedule_id?: string; custom_report_id?: string } = {}, enabled = true) =>
  useQuery({
    queryKey: ["reports", "runs", filters],
    queryFn: () => api.get<ReportRun[]>("/reports/runs", { ...filters, limit: 100 }),
    enabled,
    placeholderData: keepPreviousData,
  });

export const useReportRun = (id: string | null) =>
  useQuery({ queryKey: ["reports", "runs", "one", id], queryFn: () => api.get<ReportRun>(`/reports/runs/${id}`), enabled: !!id, retry: false });

export const useReportRecipients = (reportKey: string | null) =>
  useQuery({
    queryKey: ["reports", "recipients", reportKey],
    queryFn: () => api.get<ReportRecipient[]>("/reports/recipients", { report_key: reportKey }),
    enabled: !!reportKey,
  });

export const useReportSchedules = (enabled = true) =>
  useQuery({ queryKey: ["reports", "schedules"], queryFn: () => api.get<ReportSchedule[]>("/reports/schedules"), enabled });

export function useSaveSchedule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: ScheduleInput & { id?: string }) =>
      id ? api.put<ReportSchedule>(`/reports/schedules/${id}`, body) : api.post<ReportSchedule>("/reports/schedules", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["reports", "schedules"] }),
  });
}

export function useDeleteSchedule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.delete(`/reports/schedules/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["reports", "schedules"] });
      qc.invalidateQueries({ queryKey: ["reports", "custom"] });
    },
  });
}

export const useCustomReports = (enabled = true) =>
  useQuery({ queryKey: ["reports", "custom"], queryFn: () => api.get<CustomReport[]>("/reports/custom"), enabled });

export const useCustomReport = (id: string | null) =>
  useQuery({ queryKey: ["reports", "custom", id], queryFn: () => api.get<CustomReport>(`/reports/custom/${id}`), enabled: !!id, retry: false });

export function useSaveCustomReport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: CustomReportInput & { id?: string }) =>
      id ? api.put<CustomReport>(`/reports/custom/${id}`, body) : api.post<CustomReport>("/reports/custom", body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["reports", "custom"] });
      qc.invalidateQueries({ queryKey: ["reports", "schedules"] });
    },
  });
}

export function useDeleteCustomReport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.delete(`/reports/custom/${id}`),
    // Runs keep their file but lose the link to the report.
    onSuccess: () => qc.invalidateQueries({ queryKey: ["reports"] }),
  });
}
