"""ORM models. Importing this package registers every table on ``Base.metadata``."""

from app.models.agents import (
    AgentAction,
    AgentConversation,
    AgentPolicy,
    AgentRun,
    AgentStep,
    ScreeningSummary,
)
from app.models.analytics import AnalyticsBriefing
from app.models.attendance import AttendanceCorrection, AttendanceRecord
from app.models.automation import (
    ScheduledJobRun,
    WorkerHeartbeat,
    Workflow,
    WorkflowEvent,
    WorkflowRun,
    WorkflowStepRun,
)
from app.models.documents import (
    Document,
    DocumentAcknowledgement,
    DocumentContent,
    DocumentTemplate,
)
from app.models.governance import Approval, AuditEvent
from app.models.identity import (
    AccountToken,
    Permission,
    Role,
    SsoConfig,
    User,
    role_permissions,
    user_roles,
)
from app.models.knowledge import KnowledgeChunk, KnowledgePolicy, KnowledgeSource
from app.models.learning import Course, CourseAssignment
from app.models.leave import LeaveAdjustment, LeaveRequest, LeaveType, PublicHoliday
from app.models.notification import EmailMessage, Notification
from app.models.operations import BackupRun
from app.models.organisation import Organisation
from app.models.people import Department, EmergencyContact, Employee, EmployeeEvent, Position
from app.models.performance import (
    Goal,
    GoalCheckIn,
    PerformanceCycle,
    PerformanceReview,
    ReviewEvent,
)
from app.models.recruitment import (
    Application,
    ApplicationEvent,
    Candidate,
    JobRequisition,
    Vacancy,
)
from app.models.reports import CustomReport, ReportFile, ReportRun, ReportSchedule

__all__ = [
    "AnalyticsBriefing",
    "CustomReport",
    "ReportFile",
    "ReportRun",
    "ReportSchedule",
    "KnowledgeChunk",
    "KnowledgePolicy",
    "KnowledgeSource",
    "BackupRun",
    "AccountToken",
    "AgentAction",
    "AgentConversation",
    "AgentPolicy",
    "AgentRun",
    "AgentStep",
    "ScreeningSummary",
    "SsoConfig",
    "ScheduledJobRun",
    "EmailMessage",
    "WorkerHeartbeat",
    "Workflow",
    "WorkflowEvent",
    "WorkflowRun",
    "WorkflowStepRun",
    "AttendanceCorrection",
    "AttendanceRecord",
    "Course",
    "Document",
    "DocumentAcknowledgement",
    "DocumentContent",
    "DocumentTemplate",
    "CourseAssignment",
    "Goal",
    "GoalCheckIn",
    "PerformanceCycle",
    "PerformanceReview",
    "ReviewEvent",
    "Application",
    "ApplicationEvent",
    "Candidate",
    "JobRequisition",
    "Vacancy",
    "Approval",
    "AuditEvent",
    "Department",
    "EmergencyContact",
    "EmployeeEvent",
    "LeaveAdjustment",
    "LeaveRequest",
    "LeaveType",
    "PublicHoliday",
    "Employee",
    "Notification",
    "Organisation",
    "Permission",
    "Position",
    "Role",
    "User",
    "role_permissions",
    "user_roles",
]
