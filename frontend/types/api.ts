// Types mirroring the RayHR backend schemas (backend/app/schemas).

export type EmploymentStatus = "onboarding" | "active" | "on_leave" | "suspended" | "terminated";
export type EmploymentType = "full_time" | "part_time" | "contract" | "temporary" | "intern";
export type ApprovalStatus = "pending" | "approved" | "rejected" | "cancelled";
export type RiskLevel = "low" | "medium" | "high" | "critical";
export type ActorType = "user" | "system" | "workflow" | "agent";

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface Organisation {
  id: string;
  name: string;
  slug: string;
  timezone: string;
  country_code: string | null;
  is_dev_fixture: boolean;
}

export interface CurrentUser {
  id: string;
  email: string;
  full_name: string;
  employee_id: string | null;
  organisation: Organisation;
  roles: { key: string; name: string }[];
  permissions: string[];
}

export interface DepartmentRef {
  id: string;
  name: string;
  code: string;
}

export interface EmployeeSummary {
  id: string;
  employee_number: string;
  first_name: string;
  last_name: string;
  preferred_name: string | null;
  full_name: string;
  work_email: string;
  job_title: string;
  employment_status: EmploymentStatus;
  employment_type: EmploymentType;
  hire_date: string;
  work_location: string | null;
  department: DepartmentRef | null;
  manager: { id: string; full_name: string; job_title: string } | null;
}

export interface EmployeeDetail extends EmployeeSummary {
  position_id: string | null;
  termination_date: string | null;
  created_at: string;
  updated_at: string;
  // Present only for callers holding employees.read_sensitive
  personal_email?: string | null;
  phone?: string | null;
  date_of_birth?: string | null;
}

export interface Department {
  id: string;
  name: string;
  code: string;
  description: string | null;
  parent_id: string | null;
  head_employee_id: string | null;
  is_active: boolean;
  employee_count: number;
}

export interface Approval {
  id: string;
  approval_type: string;
  title: string;
  description: string | null;
  status: ApprovalStatus;
  risk_level: RiskLevel;
  required_permission: string;
  requested_by_type: ActorType;
  requested_by: { id: string; full_name: string } | null;
  subject_type: string | null;
  subject_id: string | null;
  payload: Record<string, unknown>;
  due_at: string | null;
  decided_by: { id: string; full_name: string } | null;
  decided_at: string | null;
  decision_note: string | null;
  created_at: string;
  can_decide: boolean;
}

export interface AuditEvent {
  id: string;
  occurred_at: string;
  actor_type: ActorType;
  actor_label: string;
  action: string;
  category: string;
  entity_type: string | null;
  entity_id: string | null;
  summary: string;
}

export interface Notification {
  id: string;
  category: string;
  severity: "info" | "success" | "warning" | "error";
  title: string;
  body: string | null;
  link: string | null;
  read_at: string | null;
  created_at: string;
}

export interface DashboardSummary {
  as_of: string;
  overview: {
    headcount: number;
    active: number;
    onboarding: number;
    on_leave: number;
    unfilled_positions: number;
    pending_approvals: number;
    high_risk_pending: number;
    hires_last_90_days: number;
    exits_last_90_days: number;
  };
  headcount_trend: { month: string; headcount: number; hires: number; exits: number }[];
  departments: { department: string; count: number }[];
  employment_types: { employment_type: EmploymentType; count: number }[];
  upcoming_events: {
    kind: "start_date" | "work_anniversary";
    date: string;
    employee_id: string;
    employee_name: string;
    detail: string;
  }[];
}

export type CapabilityStatus = "live" | "planned" | "not_configured";

export interface Capabilities {
  modules: { key: string; name: string; status: CapabilityStatus; phase: number; detail: string }[];
  ai: {
    status: CapabilityStatus;
    mode: "live" | "unavailable";
    detail: string;
    provider_key_configured: boolean;
  };
}

export interface SearchHit {
  type: "employee" | "department";
  id: string;
  title: string;
  subtitle: string | null;
  href: string;
}
