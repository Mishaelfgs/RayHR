import enum


class EmploymentStatus(enum.StrEnum):
    ONBOARDING = "onboarding"
    ACTIVE = "active"
    ON_LEAVE = "on_leave"
    SUSPENDED = "suspended"
    TERMINATED = "terminated"


class EmploymentType(enum.StrEnum):
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    CONTRACT = "contract"
    TEMPORARY = "temporary"
    INTERN = "intern"


class ApprovalStatus(enum.StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class RiskLevel(enum.StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ActorType(enum.StrEnum):
    USER = "user"
    SYSTEM = "system"
    WORKFLOW = "workflow"
    AGENT = "agent"


class NotificationSeverity(enum.StrEnum):
    INFO = "info"
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"


class EmployeeEventType(enum.StrEnum):
    HIRED = "hired"
    JOB_CHANGE = "job_change"
    DEPARTMENT_CHANGE = "department_change"
    POSITION_CHANGE = "position_change"
    MANAGER_CHANGE = "manager_change"
    STATUS_CHANGE = "status_change"
    TERMINATION_REQUESTED = "termination_requested"
    TERMINATION_SCHEDULED = "termination_scheduled"
    TERMINATION_CANCELLED = "termination_cancelled"
    TERMINATED = "terminated"


class LeaveRequestStatus(enum.StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class RequisitionStatus(enum.StrEnum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    FILLED = "filled"


class VacancyStatus(enum.StrEnum):
    DRAFT = "draft"
    OPEN = "open"
    CLOSED = "closed"


class ApplicationStage(enum.StrEnum):
    APPLIED = "applied"
    SCREENING = "screening"
    INTERVIEW = "interview"
    OFFER = "offer"
    HIRED = "hired"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


class CandidateSource(enum.StrEnum):
    CAREERS_SITE = "careers_site"
    JOB_BOARD = "job_board"
    REFERRAL = "referral"
    AGENCY = "agency"
    DIRECT = "direct"
    INTERNAL = "internal"
    OTHER = "other"


class CycleStatus(enum.StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    CLOSED = "closed"


class GoalStatus(enum.StrEnum):
    NOT_STARTED = "not_started"
    ON_TRACK = "on_track"
    AT_RISK = "at_risk"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class ReviewStatus(enum.StrEnum):
    SELF_ASSESSMENT = "self_assessment"
    MANAGER_ASSESSMENT = "manager_assessment"
    AWAITING_ACKNOWLEDGEMENT = "awaiting_acknowledgement"
    COMPLETED = "completed"


class AttendanceSource(enum.StrEnum):
    CLOCK = "clock"            # clocked in and out by the employee
    MANUAL = "manual"          # entered or edited by HR, with a reason
    CORRECTION = "correction"  # changed through an approved correction request


class CorrectionStatus(enum.StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class CourseDelivery(enum.StrEnum):
    ONLINE = "online"            # e-learning module
    CLASSROOM = "classroom"      # in person
    VIRTUAL = "virtual"          # live, remote
    SELF_STUDY = "self_study"    # reading or practice
    EXTERNAL = "external"        # run by an outside provider


class AssignmentSource(enum.StrEnum):
    SELF = "self"        # the employee enrolled
    MANAGER = "manager"  # assigned by their line manager
    HR = "hr"            # assigned or recorded by HR


class AssignmentStatus(enum.StrEnum):
    ASSIGNED = "assigned"
    IN_PROGRESS = "in_progress"
    AWAITING_VERIFICATION = "awaiting_verification"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class DocumentCategory(enum.StrEnum):
    CONTRACT = "contract"
    LETTER = "letter"
    POLICY = "policy"
    IDENTITY = "identity"
    QUALIFICATION = "qualification"
    PAYROLL = "payroll"
    MEDICAL = "medical"
    PERFORMANCE = "performance"
    OTHER = "other"


class DocumentVisibility(enum.StrEnum):
    COMPANY = "company"    # company-wide: everyone in the organisation
    SHARED = "shared"      # the employee, their line manager and HR
    PRIVATE = "private"    # the employee and HR
    HR_ONLY = "hr_only"    # HR only


class DocumentSource(enum.StrEnum):
    UPLOAD = "upload"
    GENERATED = "generated"  # rendered from a template by HR


class WorkflowTrigger(enum.StrEnum):
    EVENT = "event"
    SCHEDULE = "schedule"
    MANUAL = "manual"


class WorkflowRunStatus(enum.StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING = "waiting"
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WorkflowStepStatus(enum.StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    WAITING = "waiting"
    STOPPED = "stopped"


class EmailStatus(enum.StrEnum):
    QUEUED = "queued"
    SENDING = "sending"
    SENT = "sent"
    LOGGED = "logged"  # written to the worker log in development, not delivered
    FAILED = "failed"
    SKIPPED = "skipped"  # email delivery isn't configured


class LeaveAccrual(enum.StrEnum):
    UPFRONT = "upfront"  # the year's (pro-rated) entitlement is available from 1 January
    MONTHLY = "monthly"  # entitlement builds up day by day, counted to the end of each month


class LeaveAdjustmentKind(enum.StrEnum):
    MANUAL = "manual"
    CARRY_OVER_IN = "carry_over_in"  # unused days brought into the new year
    CARRY_OVER_OUT = "carry_over_out"  # the same days taken out of the old year
    CARRY_OVER_EXPIRED = "carry_over_expired"  # carried days not used by the deadline


class JobRunStatus(enum.StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class AutonomyLevel(enum.StrEnum):
    """How far RayHR's AI assistant may go, from answering only to acting on its own.

    Every level acts only through RayHR's own tools, as the person who asked, with their
    permissions. Decisions reserved for people (approvals, hiring, ratings, terminations,
    pay) have no tool at any level.
    """

    ASSIST = "assist"  # answers questions; proposes nothing
    RECOMMEND = "recommend"  # suggests actions the person carries out themselves
    EXECUTE_WITH_APPROVAL = "execute_with_approval"  # prepares actions the person confirms
    CONTROLLED_AUTONOMY = "controlled_autonomy"  # low-risk actions run; others are confirmed


class AgentRunStatus(enum.StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"  # a guardrail stopped the answer


class AgentStepKind(enum.StrEnum):
    TOOL = "tool"
    HANDOFF = "handoff"
    GUARDRAIL = "guardrail"


class AgentStepStatus(enum.StrEnum):
    OK = "ok"
    DENIED = "denied"  # the person lacks the permission the tool needs
    ERROR = "error"


class ActionRisk(enum.StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class AgentActionStatus(enum.StrEnum):
    SUGGESTED = "suggested"  # recommend level: the person does it themselves
    PROPOSED = "proposed"  # waiting for the person to confirm
    EXECUTED = "executed"
    DISMISSED = "dismissed"
    FAILED = "failed"


class AccountTokenPurpose(enum.StrEnum):
    INVITE = "invite"  # first password for a newly invited account
    RESET = "reset"  # replacement password, issued by an administrator


class KnowledgeStatus(enum.StrEnum):
    QUEUED = "queued"            # waiting for the worker to read it
    READY = "ready"              # searchable
    UNSUPPORTED = "unsupported"  # no text RayHR can read (an image, a scanned PDF)
    FAILED = "failed"            # reading it went wrong; see the detail


class ReportFormat(enum.StrEnum):
    CSV = "csv"
    XLSX = "xlsx"


class ReportRunStatus(enum.StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"    # nothing was produced; see the error
    EXPIRED = "expired"  # the file was deleted after the retention period


class ReportFrequency(enum.StrEnum):
    WEEKLY = "weekly"
    MONTHLY = "monthly"
