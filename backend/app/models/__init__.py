"""ORM models. Importing this package registers every table on ``Base.metadata``."""

from app.models.governance import Approval, AuditEvent
from app.models.identity import Permission, Role, User, role_permissions, user_roles
from app.models.leave import LeaveAdjustment, LeaveRequest, LeaveType, PublicHoliday
from app.models.notification import Notification
from app.models.organisation import Organisation
from app.models.people import Department, EmergencyContact, Employee, EmployeeEvent, Position

__all__ = [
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
