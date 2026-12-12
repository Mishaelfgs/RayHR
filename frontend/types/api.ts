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
  email_notifications: boolean;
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
  assignee: { id: string; full_name: string } | null;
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

// ---- People management (Phase 3) -------------------------------------------------

export interface EmployeeWrite {
  employee_number?: string;
  first_name?: string;
  last_name?: string;
  preferred_name?: string | null;
  work_email?: string;
  job_title?: string;
  department_id?: string | null;
  position_id?: string | null;
  manager_id?: string | null;
  employment_status?: EmploymentStatus;
  employment_type?: EmploymentType;
  hire_date?: string;
  work_location?: string | null;
  personal_email?: string | null;
  phone?: string | null;
  date_of_birth?: string | null;
  effective_date?: string;
}

export type EmployeeEventType =
  | "hired" | "job_change" | "department_change" | "position_change" | "manager_change"
  | "status_change" | "termination_requested" | "termination_scheduled" | "termination_cancelled" | "terminated";

export interface EmployeeEvent {
  id: string;
  event_type: EmployeeEventType;
  effective_date: string;
  summary: string;
  changes: Record<string, unknown>;
  recorded_by_label: string;
  recorded_at: string;
}

export interface EmergencyContact {
  id: string;
  name: string;
  relationship: string;
  phone: string;
  email: string | null;
  is_primary: boolean;
}

export type EmergencyContactInput = Omit<EmergencyContact, "id">;

export interface Position {
  id: string;
  title: string;
  code: string;
  department: DepartmentRef | null;
  grade: string | null;
  budgeted_headcount: number;
  is_active: boolean;
  filled: number;
}

// ---- Leave (Phase 3) --------------------------------------------------------------

export type LeaveRequestStatus = "pending" | "approved" | "rejected" | "cancelled";

export interface LeaveType {
  id: string;
  code: string;
  name: string;
  description: string | null;
  annual_entitlement_days: number;
  tracks_balance: boolean;
  is_paid: boolean;
  requires_approval: boolean;
  is_active: boolean;
  colour: string | null;
  accrual: LeaveAccrual;
  carry_over_max_days: number;
  carry_over_expiry_month: number | null;
}

export type LeaveAccrual = "upfront" | "monthly";
export type LeaveAdjustmentKind = "manual" | "carry_over_in" | "carry_over_out" | "carry_over_expired";

export interface LeaveTypeMini {
  id: string;
  code: string;
  name: string;
  colour: string | null;
}

export interface Holiday {
  id: string;
  holiday_date: string;
  name: string;
}

export interface LeaveBalance {
  leave_type: LeaveTypeMini;
  year: number;
  tracks_balance: boolean;
  accrual: LeaveAccrual;
  entitlement: number | null;
  accrued: number | null;
  adjustments: number;
  taken: number;
  pending: number;
  available: number | null;
}

export interface LeaveRequestInput {
  employee_id?: string | null;
  leave_type_id: string;
  start_date: string;
  end_date: string;
  half_day: boolean;
  reason?: string | null;
}

export interface LeaveRequest {
  id: string;
  employee: { id: string; full_name: string; employee_number: string };
  leave_type: LeaveTypeMini;
  start_date: string;
  end_date: string;
  half_day: boolean;
  days: number;
  reason: string | null;
  status: LeaveRequestStatus;
  approval_id: string | null;
  decision_note: string | null;
  created_at: string;
  can_cancel: boolean;
}

export interface LeavePreview {
  days: number;
  working_dates: string[];
  excluded_holidays: Holiday[];
  balance_before: number | null;
  balance_after: number | null;
  approver: { id: string; full_name: string } | null;
  requires_approval: boolean;
  problems: string[];
}

export interface LeaveAdjustment {
  id: string;
  leave_type_id: string;
  year: number;
  days: number;
  reason: string;
  kind: LeaveAdjustmentKind;
  created_by_label: string;
  created_at: string;
}

// ---- Recruitment (Phase 3) ----------------------------------------------------------

export type RequisitionStatus = "pending_approval" | "approved" | "rejected" | "cancelled" | "filled";
export type VacancyStatus = "draft" | "open" | "closed";
export type ApplicationStage = "applied" | "screening" | "interview" | "offer" | "hired" | "rejected" | "withdrawn";
export type CandidateSource = "careers_site" | "job_board" | "referral" | "agency" | "direct" | "internal" | "other";

export interface Requisition {
  id: string;
  reference: string;
  title: string;
  department: DepartmentRef | null;
  position_id: string | null;
  hiring_manager: { id: string; full_name: string; job_title: string } | null;
  headcount: number;
  employment_type: EmploymentType;
  location: string | null;
  justification: string;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string;
  target_start_date: string | null;
  status: RequisitionStatus;
  requested_by: { id: string; full_name: string } | null;
  approval_id: string | null;
  decision_note: string | null;
  created_at: string;
  hired: number;
  vacancy_id: string | null;
  can_cancel: boolean;
}

export interface RequisitionInput {
  title: string;
  department_id: string | null;
  position_id: string | null;
  hiring_manager_id: string | null;
  headcount: number;
  employment_type: EmploymentType;
  location: string | null;
  justification: string;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string;
  target_start_date: string | null;
}

export interface Vacancy {
  id: string;
  requisition: {
    id: string;
    reference: string;
    title: string;
    headcount: number;
    status: RequisitionStatus;
    hiring_manager: { id: string; full_name: string; job_title: string } | null;
    department: DepartmentRef | null;
  };
  title: string;
  description: string;
  requirements: string | null;
  location: string | null;
  status: VacancyStatus;
  opened_at: string | null;
  closes_on: string | null;
  closed_at: string | null;
  created_at: string;
  stage_counts: Partial<Record<ApplicationStage, number>>;
  hired: number;
  can_manage: boolean;
}

export interface Candidate {
  id: string;
  first_name: string;
  last_name: string;
  full_name: string;
  email: string;
  phone: string | null;
  location: string | null;
  linkedin_url: string | null;
  source: CandidateSource;
  summary: string | null;
  created_at: string;
}

export type CandidateInput = Omit<Candidate, "id" | "full_name" | "created_at">;

export interface CandidateDetail extends Candidate {
  applications: { id: string; vacancy: { id: string; title: string; status: VacancyStatus }; stage: ApplicationStage; stage_changed_at: string }[];
}

export interface Application {
  id: string;
  vacancy: { id: string; title: string; status: VacancyStatus };
  candidate: Candidate;
  stage: ApplicationStage;
  stage_changed_at: string;
  rejection_reason: string | null;
  employee_id: string | null;
  created_at: string;
  allowed_moves: ApplicationStage[];
  can_hire: boolean;
}

export interface ApplicationEvent {
  id: string;
  kind: "stage_change" | "note" | "ai_summary";
  from_stage: ApplicationStage | null;
  to_stage: ApplicationStage | null;
  note: string | null;
  recorded_by_label: string;
  recorded_at: string;
}

export interface RecruitmentSummary {
  pending_requisitions: number;
  open_vacancies: number;
  active_applications: number;
  offers_out: number;
  hires_this_year: number;
}

// ---- Performance ---------------------------------------------------------------------------

export type CycleStatus = "draft" | "active" | "closed";
export type GoalStatus = "not_started" | "on_track" | "at_risk" | "completed" | "cancelled";
export type ReviewStatus = "self_assessment" | "manager_assessment" | "awaiting_acknowledgement" | "completed";

export interface PersonRef { id: string; full_name: string; job_title: string }

export interface CycleMini { id: string; name: string; status: CycleStatus; starts_on: string; ends_on: string }

export interface PerformanceCycle extends CycleMini {
  self_review_due: string | null;
  manager_review_due: string | null;
  activated_at: string | null;
  closed_at: string | null;
  created_at: string;
  reviews_total: number;
  by_status: Record<ReviewStatus, number>;
  ratings: Record<"1" | "2" | "3" | "4" | "5", number> | null;
}

export interface CycleInput {
  name: string;
  starts_on: string;
  ends_on: string;
  self_review_due: string | null;
  manager_review_due: string | null;
}

export interface Review {
  id: string;
  cycle: CycleMini;
  employee: PersonRef;
  reviewer: PersonRef | null;
  status: ReviewStatus;
  self_assessment: string | null;
  self_rating: number | null;
  self_submitted_at: string | null;
  manager_assessment: string | null;
  rating: number | null;
  manager_submitted_at: string | null;
  employee_comment: string | null;
  acknowledged_at: string | null;
  created_at: string;
  updated_at: string;
  viewer: "employee" | "reviewer" | "hr";
  can_edit_self: boolean;
  can_edit_manager: boolean;
  can_acknowledge: boolean;
  can_reopen: boolean;
  can_skip_self: boolean;
  can_reassign: boolean;
}

export interface ReviewEvent {
  id: string;
  kind: string;
  from_status: string | null;
  to_status: string | null;
  note: string | null;
  recorded_by_label: string;
  recorded_at: string;
}

export interface Goal {
  id: string;
  employee: PersonRef;
  cycle: CycleMini | null;
  title: string;
  description: string | null;
  due_date: string | null;
  status: GoalStatus;
  progress: number;
  created_at: string;
  updated_at: string;
  can_edit: boolean;
}

export interface GoalInput {
  employee_id?: string | null;
  cycle_id: string | null;
  title: string;
  description: string | null;
  due_date: string | null;
}

export interface CheckIn {
  id: string;
  progress: number;
  status: GoalStatus;
  note: string | null;
  recorded_by_label: string;
  recorded_at: string;
}

export interface PerformanceSummary {
  active_cycle: CycleMini | null;
  my_review: { id: string; status: ReviewStatus; cycle_name: string } | null;
  reviews_to_write: number;
  reviews_to_acknowledge: number;
  open_goals: number;
  team_open_goals: number;
  goals_at_risk: number;
}

// ---- Attendance ----------------------------------------------------------------------------

export type AttendanceSource = "clock" | "manual" | "correction";
export type CorrectionStatus = "pending" | "approved" | "rejected" | "cancelled";
export type DayKind = "worked" | "leave" | "holiday" | "weekend" | "absent" | "future" | "not_employed" | "not_tracked";

export interface TimeRecord {
  id: string;
  employee: PersonRef;
  work_date: string;
  clock_in: string;
  clock_out: string | null;
  break_minutes: number;
  worked_minutes: number | null;
  source: AttendanceSource;
  note: string | null;
  created_at: string;
  updated_at: string;
}

export interface AttendanceCorrection {
  id: string;
  employee: PersonRef;
  record_id: string | null;
  work_date: string;
  clock_in: string;
  clock_out: string;
  break_minutes: number;
  reason: string;
  status: CorrectionStatus;
  approval_id: string | null;
  decision_note: string | null;
  previous: { clock_in: string; clock_out: string | null; break_minutes: number; source: string } | null;
  created_at: string;
  can_cancel: boolean;
}

export interface AttendanceStatus {
  linked: boolean;
  timezone: string;
  today: string;
  open_record: TimeRecord | null;
  today_minutes: number;
  week_minutes: number;
  max_shift_hours: number;
}

export interface TimesheetDay {
  date: string;
  kind: DayKind;
  minutes: number;
  records: TimeRecord[];
  leave: string | null;
  holiday: string | null;
}

export interface Timesheet {
  employee: PersonRef;
  start: string;
  end: string;
  days: TimesheetDay[];
  total_minutes: number;
  days_worked: number;
  days_absent: number;
}

export interface AbsenceReport {
  start: string;
  end: string;
  tracking_from: string | null;
  rows: { employee: PersonRef; date: string }[];
  employees_checked: number;
}

export interface TimesInput { clock_in: string; clock_out: string; break_minutes: number }

// ---- Learning -------------------------------------------------------------------------------

export type CourseDelivery = "online" | "classroom" | "virtual" | "self_study" | "external";
export type AssignmentSource = "self" | "manager" | "hr";
export type AssignmentStatus = "assigned" | "in_progress" | "awaiting_verification" | "completed" | "cancelled";
export type ComplianceState = "compliant" | "expiring" | "assigned" | "overdue" | "expired" | "missing";

export interface CourseInput {
  title: string;
  description: string | null;
  category: string | null;
  delivery: CourseDelivery;
  provider: string | null;
  url: string | null;
  duration_minutes: number | null;
  validity_months: number | null;
  verification_required: boolean;
  self_enrol: boolean;
  mandatory: boolean;
  mandatory_department_ids: string[];
  due_days: number;
}

export interface Course extends CourseInput {
  id: string;
  code: string;
  is_active: boolean;
  created_at: string;
  my_assignment_id: string | null;
  my_status: AssignmentStatus | null;
  can_enrol: boolean;
  open_assignments: number;
  completions: number;
}

export interface CourseMini {
  id: string;
  code: string;
  title: string;
  delivery: CourseDelivery;
  duration_minutes: number | null;
  validity_months: number | null;
  verification_required: boolean;
  url: string | null;
  is_active: boolean;
}

export interface CourseAssignment {
  id: string;
  employee: PersonRef;
  course: CourseMini;
  source: AssignmentSource;
  status: AssignmentStatus;
  due_date: string | null;
  note: string | null;
  started_at: string | null;
  submitted_at: string | null;
  completed_on: string | null;
  completion_note: string | null;
  expires_on: string | null;
  verified_at: string | null;
  decision_note: string | null;
  cancelled_reason: string | null;
  created_at: string;
  assigned_by: string | null;
  verified_by: string | null;
  overdue: boolean;
  expired: boolean;
  can_progress: boolean;
  can_verify: boolean;
  can_cancel: boolean;
}

export interface AssignResult {
  created: CourseAssignment[];
  skipped: { employee: PersonRef; reason: string }[];
}

export interface ComplianceItem {
  employee: PersonRef;
  state: ComplianceState;
  due_date: string | null;
  expires_on: string | null;
  assignment_id: string | null;
}

export interface CourseCompliance {
  course: CourseMini;
  audience: number;
  counts: Record<ComplianceState, number>;
  items: ComplianceItem[];
}

export interface ComplianceReport {
  today: string;
  expiring_within_days: number;
  courses: CourseCompliance[];
}

export interface LearningSummary {
  today: string;
  linked: boolean;
  open: number;
  overdue: number;
  awaiting_verification: number;
  completed: number;
  expiring_soon: number;
  team_to_verify: number;
  team_overdue: number;
}

// ---- Documents ------------------------------------------------------------------------------

export type DocumentCategory = "contract" | "letter" | "policy" | "identity" | "qualification" | "payroll" | "medical" | "performance" | "other";
export type DocumentVisibility = "company" | "shared" | "private" | "hr_only";

export interface HRDocument {
  id: string;
  employee: PersonRef | null;
  title: string;
  description: string | null;
  category: DocumentCategory;
  visibility: DocumentVisibility;
  source: "upload" | "generated";
  filename: string;
  content_type: string;
  size_bytes: number;
  requires_acknowledgement: boolean;
  expires_on: string | null;
  created_at: string;
  uploaded_by: string | null;
  template_name: string | null;
  acknowledged_at: string | null;
  can_acknowledge: boolean;
  can_delete: boolean;
  expired: boolean;
  in_library: boolean;
}

// ---- Policy library ---------------------------------------------------------------------

export type KnowledgeStatus = "queued" | "ready" | "unsupported" | "failed";

export type VersionState = "current" | "scheduled" | "superseded";

/** One version of a policy: a company document in the library. */
export interface KnowledgeSource {
  id: string;
  document_id: string;
  policy_id: string;
  policy_name: string;
  title: string;
  filename: string;
  content_type: string;
  effective_from: string | null;
  /** Its place among the policy's versions, by the dates they take effect. */
  version: number;
  state: VersionState;
  in_effect: boolean;
  /** When the next version takes over from it. */
  replaced_on: string | null;
  status: KnowledgeStatus;
  detail: string | null;
  chunk_count: number;
  page_count: number | null;
  /** Pages read by text recognition, and its mean confidence in their words (0-100). */
  ocr_pages: number;
  ocr_confidence: number | null;
  embedding_model: string | null;
  embedding_error: string | null;
  indexed_at: string | null;
  created_at: string;
}

/** A policy and its versions, in the order they take effect. */
export interface KnowledgePolicy {
  id: string;
  name: string;
  versions: KnowledgeSource[];
}

export interface LibrarySummary {
  sources: number;
  policies: number;
  queued: number;
  ready: number;
  unsupported: number;
  failed: number;
  search_mode: "hybrid" | "keyword";
  embedding_model: string | null;
  ai_allowed: boolean;
  /** Whether scanned PDFs and images can be read on this server, and if not why. */
  ocr: { available: boolean; languages: string[]; reason: string | null };
}

export interface PolicyPassage {
  document_id: string;
  title: string;
  heading: string | null;
  page: number | null;
  text: string;
  effective_from: string | null;
  /** The policy it belongs to (absent on answers from before policies had versions). */
  policy?: string;
  /** Recognised from a scanned page, so a character can be misread. */
  ocr?: boolean;
}

export interface PolicySearchResults {
  query: string;
  mode: "hybrid" | "keyword";
  note: string | null;
  /** changes_on: a new version of the passage's policy takes effect then. */
  hits: (PolicyPassage & { score: number; policy: string; changes_on: string | null; ocr: boolean })[];
}

export interface AgentCitation extends PolicyPassage {
  ref: string;
  cited: boolean;
}

export interface AckStatus {
  document_id: string;
  total: number;
  acknowledged: number;
  rows: { employee: PersonRef; acknowledged_at: string | null }[];
}

export interface DocumentsSummary {
  today: string;
  linked: boolean;
  my_documents: number;
  to_acknowledge: number;
  expiring_soon: number;
}

export interface TemplateInput {
  name: string;
  description: string | null;
  category: DocumentCategory;
  body: string;
}

export interface DocTemplate extends TemplateInput {
  id: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  placeholders: string[];
}

// --- Automation ------------------------------------------------------------------------

export type WorkflowTrigger = "event" | "schedule" | "manual";
export type RunStatus = "queued" | "running" | "waiting" | "completed" | "stopped" | "failed" | "cancelled";
export type StepStatus = "succeeded" | "failed" | "waiting" | "stopped";
export type ConditionOp = "equals" | "not_equals" | "contains" | "is_empty" | "is_not_empty";

export interface WfCondition {
  field: string;
  op: ConditionOp;
  value?: string | null;
}

export interface WfRecipient {
  kind: "employee" | "manager" | "role" | "user";
  role?: string | null;
  user_id?: string | null;
}

export type WfStep =
  | { type: "notify"; recipients: WfRecipient[]; title: string; body?: string | null; link?: string | null; email?: boolean }
  | { type: "request_approval"; title: string; description?: string | null; approver: "manager" | "hr"; on_reject: "stop" | "continue" }
  | { type: "wait"; days: number; hours: number }
  | { type: "condition"; conditions: WfCondition[]; match: "all" | "any" };

export interface WfSchedule {
  frequency: "daily" | "weekly" | "monthly";
  time: string;
  weekday?: number | null;
  day?: number | null;
}

export interface WorkflowInput {
  name: string;
  description?: string | null;
  trigger_type: WorkflowTrigger;
  trigger_event?: string | null;
  schedule?: WfSchedule | null;
  conditions: WfCondition[];
  steps: WfStep[];
  max_attempts: number;
}

export interface Workflow extends WorkflowInput {
  id: string;
  is_active: boolean;
  version: number;
  next_run_at: string | null;
  created_at: string;
  updated_at: string;
  updated_by_name: string | null;
  runs_total: number;
  last_run_at: string | null;
  last_run_status: RunStatus | null;
  needs_employee: boolean;
  can_delete: boolean;
}

export interface StepRun {
  id: string;
  step_index: number;
  step_type: string;
  attempt: number;
  status: StepStatus;
  summary: string;
  output: Record<string, unknown>;
  error: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface WorkflowRun {
  id: string;
  workflow_id: string;
  workflow_name: string;
  workflow_version: number;
  trigger: WorkflowTrigger;
  status: RunStatus;
  current_step: number;
  step_count: number;
  attempts: number;
  next_attempt_at: string | null;
  waiting_approval_id: string | null;
  last_error: string | null;
  outcome: string | null;
  subject: string | null;
  started_by_name: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface RunDetail extends WorkflowRun {
  definition: { name: string; steps: WfStep[]; max_attempts: number };
  context: Record<string, string | null>;
  steps: StepRun[];
}

export interface Option {
  key: string;
  label: string;
}

export interface AutomationCatalogue {
  events: { key: string; label: string; description: string; has_employee: boolean; fields: Option[] }[];
  common_fields: Option[];
  manual_fields: Option[];
  step_types: Option[];
  recipients: Option[];
  roles: Option[];
  approvers: Option[];
  operators: Option[];
  templates: WorkflowInput[];
}

export interface AutomationSummary {
  active_workflows: number;
  runs_7d: number;
  completed_7d: number;
  failed_7d: number;
  waiting: number;
  queued: number;
  next_scheduled_at: string | null;
  stalled: number;
  /** When any automation worker last finished a pass; null if none has run. */
  worker_last_seen_at: string | null;
  jobs_failed: number;
  email_mode: EmailMode;
  emails_sent_7d: number;
  emails_failed_7d: number;
}

export type EmailMode = "smtp" | "log" | "not_configured";
export type EmailStatus = "queued" | "sending" | "sent" | "logged" | "failed" | "skipped";

export interface EmailDeliveryStatus {
  mode: EmailMode;
  description: string;
}

export interface EmailMessage {
  id: string;
  user_id: string | null;
  to_address: string;
  subject: string;
  category: string;
  status: EmailStatus;
  attempts: number;
  next_attempt_at: string | null;
  last_error: string | null;
  sent_at: string | null;
  created_at: string;
}

// ---- Scheduled HR jobs (Phase 4) ----------------------------------------------------

export type JobRunStatus = "running" | "succeeded" | "failed";

export interface JobRun {
  id: string;
  job_key: string;
  period: string;
  status: JobRunStatus;
  attempts: number;
  started_at: string;
  finished_at: string | null;
  next_attempt_at: string | null;
  summary: string | null;
  details: Record<string, unknown>;
  error: string | null;
}

export interface JobInfo {
  key: string;
  label: string;
  description: string;
  cadence: string;
  last_run: JobRun | null;
}

// --- AI assistant (Phase 5) -------------------------------------------------------------

export type AutonomyLevel = "assist" | "recommend" | "execute_with_approval" | "controlled_autonomy";
export type AgentRunStatus = "running" | "completed" | "failed" | "blocked";
export type AgentStepKind = "tool" | "handoff" | "guardrail";
export type AgentStepStatus = "ok" | "denied" | "error";
export type ActionRisk = "low" | "medium" | "high";
export type AgentActionStatus = "suggested" | "proposed" | "executed" | "dismissed" | "failed";

export interface AgentStatus {
  configured: boolean;
  enabled: boolean;
  can_use: boolean;
  level: AutonomyLevel;
  model: string | null;
  provider: string | null;
  runs_today: number;
  daily_run_limit: number;
}

export interface AgentAction {
  id: string;
  action: string;
  risk: ActionRisk;
  status: AgentActionStatus;
  title: string;
  details: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error: string | null;
  created_at: string;
  decided_at: string | null;
  href: string;
}

export interface AgentStep {
  seq: number;
  kind: AgentStepKind;
  agent: string;
  name: string;
  arguments: Record<string, unknown>;
  status: AgentStepStatus;
  summary: string | null;
  duration_ms: number;
}

export interface AgentRun {
  id: string;
  conversation_id: string;
  instruction: string;
  status: AgentRunStatus;
  autonomy_level: AutonomyLevel;
  answer: string | null;
  error: string | null;
  agents: string[];
  model: string | null;
  input_tokens: number;
  output_tokens: number;
  started_at: string;
  finished_at: string | null;
  steps: AgentStep[];
  actions: AgentAction[];
  citations: AgentCitation[];
}

export interface AgentConversation {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface AgentConversationDetail extends AgentConversation {
  runs: AgentRun[];
}

export interface OversightRun {
  id: string;
  user_name: string | null;
  status: AgentRunStatus;
  autonomy_level: AutonomyLevel;
  agents: string[];
  model: string | null;
  input_tokens: number;
  output_tokens: number;
  started_at: string;
  finished_at: string | null;
  error: string | null;
  steps: { kind: AgentStepKind; agent: string; name: string; status: AgentStepStatus }[];
  actions: { action: string; risk: ActionRisk; status: AgentActionStatus; title: string }[];
}

export interface AgentPolicy {
  enabled: boolean;
  default_level: AutonomyLevel;
  role_levels: Record<string, AutonomyLevel>;
  daily_run_limit: number;
  updated_at: string | null;
  updated_by: string | null;
}

export type AgentPolicyInput = Omit<AgentPolicy, "updated_at" | "updated_by">;

export interface AgentCatalogue {
  levels: { key: AutonomyLevel; label: string; description: string }[];
  roles: { key: string; label: string }[];
  specialists: { key: string; label: string; description: string }[];
  actions: { key: string; label: string; risk: ActionRisk; permission: string }[];
}

export interface AgentSummary {
  configured: boolean;
  enabled: boolean;
  runs_7d: number;
  failed_7d: number;
  people_7d: number;
  actions_proposed_7d: number;
  actions_executed_7d: number;
  screenings_7d: number;
  screenings_incomplete_7d: number;
}

// --- AI screening summaries (advisory) ---

export type ScreeningEvidence = "shown" | "partly_shown" | "not_shown" | "unclear";

export interface ScreeningContent {
  overview: string;
  requirements: { requirement: string; evidence: ScreeningEvidence; detail: string }[];
  relevant_experience: string[];
  missing_information: string[];
  questions_to_explore: string[];
}

export interface ScreeningSummary {
  id: string;
  status: "running" | "completed" | "failed" | "blocked";
  content: ScreeningContent | null;
  error: string | null;
  model: string | null;
  requested_by: string | null;
  created_at: string;
  finished_at: string | null;
  out_of_date: boolean;
}

export interface ScreeningOverview {
  configured: boolean;
  enabled: boolean;
  can_generate: boolean;
  has_information: boolean;
  summaries: ScreeningSummary[];
}

// --- User and role administration -------------------------------------------------------

export type AccountStatus = "active" | "invited" | "deactivated";
export type LinkPurpose = "invite" | "reset";

export interface RoleRef {
  id: string;
  key: string;
  name: string;
  is_system: boolean;
}

export interface UserAdmin {
  id: string;
  email: string;
  full_name: string;
  status: AccountStatus;
  roles: RoleRef[];
  permissions: string[];
  employee: { id: string; full_name: string; employee_number: string; job_title: string | null } | null;
  last_login_at: string | null;
  created_at: string;
  pending_link: { purpose: LinkPurpose; expires_at: string } | null;
  is_you: boolean;
}

export interface LinkResult {
  user: UserAdmin;
  link: string;
  /** "sso": the organisation requires single sign-on, so the link is just the sign-in page. */
  purpose: LinkPurpose | "sso";
  expires_at: string | null;
  email_status: EmailStatus;
}

export interface RoleAdmin {
  id: string;
  key: string;
  name: string;
  description: string | null;
  is_system: boolean;
  permissions: string[];
  active_users: number;
  editable: boolean;
  reason_locked: string | null;
}

export interface PermissionInfo {
  code: string;
  description: string;
}

export interface PasswordLinkInfo {
  purpose: LinkPurpose;
  email: string;
  full_name: string;
  organisation_name: string;
  expires_at: string;
}

// --- Single sign-on ---------------------------------------------------------------------

export interface SsoConfig {
  issuer: string;
  client_id: string;
  has_client_secret: boolean;
  allowed_domains: string[];
  enabled: boolean;
  required: boolean;
  provision_role_id: string | null;
  last_success_at: string | null;
  last_error: string | null;
  last_error_at: string | null;
  updated_at: string;
}

export interface SsoOverview {
  config: SsoConfig | null;
  redirect_uri: string;
  secrets_key_configured: boolean;
  provisioning_roles: { id: string; name: string }[];
  break_glass_accounts: number;
}

export interface SsoConfigInput {
  issuer: string;
  client_id: string;
  /** Omit to keep the stored secret; "" removes it. */
  client_secret?: string;
  allowed_domains: string[];
  enabled: boolean;
  required: boolean;
  provision_role_id: string | null;
}

// --- Workforce analytics (Phase 6) ----------------------------------------------------------

export type AnalyticsSection = "workforce" | "recruitment" | "leave" | "performance" | "learning";
export type InsightSeverity = "info" | "watch" | "concern";

export interface CountSlice { label: string; count: number }

export interface WorkforceAnalytics {
  summary: {
    headcount: number; headcount_at_start: number; net_change: number; hires: number; exits: number;
    first_year_exits: number; average_headcount: number; turnover_rate: number | null;
    annualised_turnover_rate: number | null; previous_hires: number; previous_exits: number;
    previous_turnover_rate: number | null;
  };
  trend: { month: string; headcount: number; hires: number; exits: number }[];
  departments: {
    department_id: string | null; department: string; headcount: number; hires: number; exits: number;
    average_headcount: number; turnover_rate: number | null; suppressed: boolean;
  }[];
  tenure: CountSlice[] | null;
  employment_types: CountSlice[] | null;
}

export interface RecruitmentAnalytics {
  applications: number; hires: number; rejected: number; withdrawn: number; in_progress: number;
  funnel: { stage: string; reached: number; conversion: number | null }[];
  sources: { source: string; applications: number; hires: number }[];
  median_days_to_hire: number | null; hires_timed: number;
  previous_median_days_to_hire: number | null; previous_hires_timed: number;
  open_vacancies: number; vacancies_open_over_60_days: number;
  oldest_vacancies: { id: string; title: string; department: string | null; days_open: number; applications: number }[];
}

export interface LeaveAnalytics {
  days: number; requests: number; days_per_employee: number | null; previous_days: number;
  previous_days_per_employee: number | null; pending_requests: number; upcoming_days: number;
  upcoming_requests: number; suppressed: boolean;
  by_type: { leave_type: string; colour: string | null; days: number; requests: number }[] | null;
  by_month: { month: string; leave_type: string; days: number }[] | null;
  departments: { department_id: string | null; department: string; days: number | null; days_per_employee: number | null; suppressed: boolean }[];
}

export interface PerformanceAnalytics {
  ratings_recorded: number;
  rating_distribution: { rating: number; count: number }[] | null;
  average_rating: number | null;
  cycles: { id: string; name: string; status: string; ends_on: string; manager_review_due: string | null;
            reviews: number; completed: number; completion_rate: number | null }[];
  goals_due: number;
  goals_by_status: CountSlice[];
  overdue_goals: number;
}

export interface LearningAnalytics {
  mandatory_required: number; mandatory_compliant: number; compliance_rate: number | null;
  departments: { department_id: string | null; department: string; required: number; compliant: number;
                 compliance_rate: number | null; suppressed: boolean }[];
  overdue: number; expiring_soon: number; completions: number;
  completions_by_month: { month: string; completions: number }[];
}

export interface Insight {
  ref: string;
  section: AnalyticsSection;
  severity: InsightSeverity;
  title: string;
  detail: string;
  evidence: { label: string; value: number | string; unit: string | null }[];
  basis: string;
}

export interface Analytics {
  as_of: string;
  period: { months: number; start: string; end: string; previous_start: string; previous_end: string };
  department: { id: string; name: string } | null;
  min_group: number;
  sections: AnalyticsSection[];
  workforce: WorkforceAnalytics;
  recruitment: RecruitmentAnalytics | null;
  leave: LeaveAnalytics | null;
  performance: PerformanceAnalytics | null;
  learning: LearningAnalytics | null;
  insights: Insight[];
}

export interface BriefingSource { ref: string; kind: "metric" | "insight"; section: AnalyticsSection; title: string; detail: string }

export interface Briefing {
  id: string;
  status: "running" | "completed" | "failed" | "blocked";
  months: number;
  department_id: string | null;
  department: string | null;
  sections: AnalyticsSection[];
  content: { summary: string; points: { text: string; refs: string[] }[]; questions: string[] } | null;
  sources: BriefingSource[];
  error: string | null;
  model: string | null;
  requested_by: string | null;
  created_at: string;
  finished_at: string | null;
  out_of_date: boolean;
}

export interface BriefingOverview {
  configured: boolean;
  enabled: boolean;
  can_generate: boolean;
  reason: string | null;
  briefings: Briefing[];
}

// --- Reports -------------------------------------------------------------------------------

export type ReportFormat = "csv" | "xlsx";
export type ReportFrequency = "weekly" | "monthly";
export type ReportRunStatus = "succeeded" | "failed" | "expired";

export interface ReportColumn { key: string; label: string; kind: "text" | "integer" | "number" | "date" }
export interface PeriodOption { key: string; label: string }

export interface ReportDefinition {
  key: string;
  name: string;
  description: string;
  permission: string;
  columns: ReportColumn[];
  /** null: the report is as of today and takes no period. */
  default_period: string | null;
  periods: PeriodOption[];
  max_days: number | null;
  department: boolean;
  former: boolean;
  notes: string[];
}

export interface ReportParams {
  period?: string | null;
  start?: string | null;
  end?: string | null;
  department_id?: string | null;
  include_former?: boolean;
}

export interface RunInput {
  report_key: string;
  format: ReportFormat;
  params: ReportParams;
  /** Run a saved custom report. */
  custom_report_id?: string | null;
  /** Preview a custom report before it's saved. */
  spec?: CustomSpec | null;
}

// Custom reports: a standard report's rows, narrowed and rearranged (report_builder).
export type FilterOp =
  | "is" | "is_not" | "contains" | "eq" | "ne" | "gt" | "ge" | "lt" | "le"
  | "on_or_after" | "on_or_before" | "last_days" | "next_days" | "empty" | "not_empty";

export interface ReportFilter { column: string; op: FilterOp; value?: string[] | string | number | null }
export interface ReportSort { column: string; descending: boolean }
export interface ReportGroup { column: string; by: "value" | "month" | "year" }
export interface ReportTotal { column: string; fn: "sum" | "avg" | "min" | "max" }

export interface CustomSpec {
  columns: string[];
  filters: ReportFilter[];
  sort: ReportSort[];
  group_by: ReportGroup[];
  totals: ReportTotal[];
}

export interface CustomReportInput {
  name: string;
  description: string | null;
  report_key: string;
  spec: CustomSpec;
  params: ReportParams;
  shared: boolean;
}

export interface CustomReport extends CustomReportInput {
  id: string;
  report_name: string;
  owner: NamedRef | null;
  can_edit: boolean;
  /** Schedules that run it; it can't be deleted while there are any. */
  schedules: NamedRef[];
  created_at: string;
  updated_at: string;
}

export type ReportCell = string | number | null;

export interface ReportPreview {
  title: string;
  columns: ReportColumn[];
  rows: ReportCell[][];
  total_rows: number;
  period_start: string | null;
  period_end: string | null;
  as_of: string;
}

export interface NamedRef { id: string; name: string }

export interface ReportRun {
  id: string;
  report_key: string;
  report_name: string;
  title: string;
  params: ReportParams;
  period_start: string | null;
  period_end: string | null;
  format: ReportFormat;
  status: ReportRunStatus;
  row_count: number;
  filename: string | null;
  size_bytes: number;
  error: string | null;
  requested_by: NamedRef | null;
  /** The schedule's id and name when the run was scheduled. */
  schedule: NamedRef | null;
  delivered_to: string[];
  created_at: string;
  expires_at: string | null;
  can_download: boolean;
  custom_report: NamedRef | null;
}

export interface ReportRecipient { id: string; name: string; email: string }

export interface ScheduleInput {
  name: string;
  report_key: string;
  format: ReportFormat;
  params: ReportParams;
  frequency: ReportFrequency;
  weekday: number | null;
  day_of_month: number | null;
  hour: number;
  recipient_user_ids: string[];
  is_active: boolean;
  custom_report_id?: string | null;
}

export interface ReportSchedule {
  id: string;
  name: string;
  report_key: string;
  report_name: string;
  format: ReportFormat;
  params: ReportParams;
  frequency: ReportFrequency;
  weekday: number | null;
  day_of_month: number | null;
  hour: number;
  timezone: string;
  recipients: ReportRecipient[];
  owner: NamedRef | null;
  is_active: boolean;
  paused_reason: string | null;
  next_run_at: string | null;
  last_run_at: string | null;
  last_run: ReportRun | null;
  created_at: string;
  custom_report: NamedRef | null;
}
