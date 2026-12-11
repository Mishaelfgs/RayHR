"""What workflows can react to and what they can read.

Every trigger event, field, recipient and step type is listed here. A workflow definition
that names anything outside these lists is rejected when it is saved, and the engine only
ever reads values from the run's context, which is built from these fields.
"""

from dataclasses import dataclass
from datetime import date

from app.models import Employee

EMPLOYEE_FIELDS: dict[str, str] = {
    "employee.full_name": "Full name",
    "employee.first_name": "First name (preferred name if set)",
    "employee.job_title": "Job title",
    "employee.department": "Department",
    "employee.employee_number": "Employee number",
    "employee.hire_date": "Start date",
    "employee.work_location": "Work location",
    "employee.employment_type": "Employment type",
    "manager.full_name": "Line manager's name",
}
COMMON_FIELDS: dict[str, str] = {
    "organisation.name": "Organisation name",
    "today": "Today's date",
}
LEAVE_FIELDS: dict[str, str] = {
    "leave.type": "Leave type",
    "leave.start_date": "First day",
    "leave.end_date": "Last day",
    "leave.days": "Working days",
}


@dataclass(frozen=True)
class EventDef:
    key: str
    label: str
    description: str
    fields: dict[str, str]
    has_employee: bool = True


EVENTS: dict[str, EventDef] = {e.key: e for e in [
    EventDef("employee.created", "Employee added",
             "A new employee record is created, including hires from recruitment.",
             EMPLOYEE_FIELDS),
    EventDef("employee.leaving", "Leaving date set",
             "A termination with a future last day is approved. Employment ends "
             "automatically after that day.",
             EMPLOYEE_FIELDS | {"termination.date": "Last day of employment"}),
    EventDef("employee.terminated", "Employment ended",
             "Employment ends: at once when a termination is approved on or after the last "
             "day, otherwise the night after the last day.",
             EMPLOYEE_FIELDS | {"termination.date": "Last day of employment"}),
    EventDef("leave.requested", "Leave requested",
             "Someone requests leave (or it is approved automatically by policy).",
             EMPLOYEE_FIELDS | LEAVE_FIELDS | {"leave.status": "Status: pending or approved"}),
    EventDef("leave.approved", "Leave approved",
             "A leave request is approved, by a person or automatically by policy.",
             EMPLOYEE_FIELDS | LEAVE_FIELDS),
    EventDef("leave.rejected", "Leave rejected", "A leave request is rejected.",
             EMPLOYEE_FIELDS | LEAVE_FIELDS),
    EventDef("learning.completed", "Course completed",
             "A course completion is confirmed (verified where the course asks for it).",
             EMPLOYEE_FIELDS | {"course.title": "Course title", "course.code": "Course code",
                                "course.mandatory": "Mandatory: yes or no"}),
    EventDef("document.published", "Company document published",
             "HR publishes a document for everyone.",
             {"document.title": "Document title", "document.category": "Category",
              "document.requires_acknowledgement": "Needs acknowledgement: yes or no"},
             has_employee=False),
]}

MANUAL_FIELDS = EMPLOYEE_FIELDS  # a manual run may name an employee

STEP_TYPES: dict[str, str] = {
    "notify": "Send a notification, in-app and optionally by email",
    "request_approval": "Ask a person to approve before continuing",
    "wait": "Wait for a period of time",
    "condition": "Continue only if conditions are met",
}
RECIPIENTS: dict[str, str] = {
    "employee": "The employee the run is about",
    "manager": "Their line manager",
    "role": "Everyone with a role",
    "user": "A specific person",
}
ROLE_KEYS = ("org_admin", "hr_manager", "hr_officer", "line_manager", "employee")
APPROVERS: dict[str, str] = {
    "manager": "The employee's line manager (HR can step in)",
    "hr": "Anyone in HR who can edit employee records",
}
OPERATORS: dict[str, str] = {
    "equals": "is", "not_equals": "is not", "contains": "contains",
    "is_empty": "is empty", "is_not_empty": "is not empty",
}


def fields_for(trigger_type: str, trigger_event: str | None) -> dict[str, str]:
    if trigger_type == "event" and trigger_event in EVENTS:
        return EVENTS[trigger_event].fields | COMMON_FIELDS
    if trigger_type == "manual":
        return MANUAL_FIELDS | COMMON_FIELDS
    return dict(COMMON_FIELDS)


def has_employee(trigger_type: str, trigger_event: str | None) -> bool:
    """Whether runs of this workflow are about an employee (manual runs may be)."""
    if trigger_type == "event":
        return EVENTS[trigger_event].has_employee if trigger_event in EVENTS else False
    return trigger_type == "manual"


def fmt_date(d: date) -> str:
    return f"{d.day} {d.strftime('%B %Y')}"


def employee_context(e: Employee) -> dict[str, str | None]:
    """Field values and references for an employee. Stored on the run, so later edits to
    the record don't change what an in-flight run says."""
    mgr = e.manager
    return {
        "employee.full_name": e.full_name,
        "employee.first_name": e.preferred_name or e.first_name,
        "employee.job_title": e.job_title,
        "employee.department": e.department.name if e.department else None,
        "employee.employee_number": e.employee_number,
        "employee.hire_date": fmt_date(e.hire_date),
        "employee.work_location": e.work_location,
        "employee.employment_type": e.employment_type.value.replace("_", "-"),
        "manager.full_name": mgr.full_name if mgr else None,
        "_employee_id": str(e.id),
        "_manager_employee_id": str(mgr.id) if mgr else None,
    }


def _role(role: str) -> dict:
    return {"kind": "role", "role": role}


# Starting points offered in the Automation Studio (and used for development fixtures).
TEMPLATES: list[dict] = [
    {
        "name": "Welcome a new starter",
        "description": "Tells the line manager and HR about a new starter, asks the manager "
                       "to confirm their equipment, then lets HR know.",
        "trigger_type": "event", "trigger_event": "employee.created",
        "steps": [
            {"type": "notify", "recipients": [{"kind": "manager"}, _role("hr_officer")],
             "title": "{{employee.full_name}} starts on {{employee.hire_date}}",
             "body": "{{employee.full_name}} joins as {{employee.job_title}} in "
                     "{{employee.department}}. Line manager: {{manager.full_name}}.",
             "link": "/people"},
            {"type": "request_approval", "approver": "manager", "on_reject": "continue",
             "title": "Equipment and access ready for {{employee.full_name}}?",
             "description": "Approve once a laptop and system access are arranged for "
                            "{{employee.hire_date}}. Rejecting tells HR it isn't ready yet."},
            {"type": "notify", "recipients": [_role("hr_officer")],
             "title": "Equipment check done for {{employee.full_name}}",
             "body": "See the workflow run for the manager's answer.", "link": "/automation"},
        ],
    },
    {
        "name": "Leave approved: tell the employee",
        "description": "Confirms approved leave to the employee with the dates.",
        "trigger_type": "event", "trigger_event": "leave.approved",
        "steps": [
            {"type": "notify", "recipients": [{"kind": "employee"}],
             "title": "Enjoy your {{leave.type}}",
             "body": "{{leave.start_date}} to {{leave.end_date}} ({{leave.days}} working "
                     "days) is approved.", "link": "/leave", "email": True},
        ],
    },
    {
        "name": "Weekly approvals reminder",
        "description": "Every Monday morning, reminds line managers to clear their approvals.",
        "trigger_type": "schedule",
        "schedule": {"frequency": "weekly", "time": "08:30", "weekday": 0},
        "steps": [
            {"type": "notify", "recipients": [_role("line_manager")],
             "title": "Check your pending approvals",
             "body": "Leave, time corrections and other requests may be waiting for you.",
             "link": "/command-centre#approvals", "email": True},
        ],
    },
    {
        "name": "Leaver checklist",
        "description": "When employment ends, asks HR to confirm equipment is back and "
                       "final pay is arranged, then tells the line manager.",
        "trigger_type": "event", "trigger_event": "employee.terminated",
        "steps": [
            {"type": "request_approval", "approver": "hr",
             "title": "Leaver checklist for {{employee.full_name}}",
             "description": "Last day {{termination.date}}. Approve once equipment is "
                            "returned and final pay is arranged."},
            {"type": "notify", "recipients": [{"kind": "manager"}],
             "title": "Leaver checklist complete for {{employee.full_name}}"},
        ],
    },
    {
        "name": "Probation check-in",
        "description": "Run by hand for an employee: the line manager confirms the "
                       "probation review is booked, then the employee is told.",
        "trigger_type": "manual",
        "steps": [
            {"type": "request_approval", "approver": "manager",
             "title": "Probation review booked for {{employee.full_name}}?",
             "description": "Approve once you've booked the review meeting."},
            {"type": "notify", "recipients": [{"kind": "employee"}],
             "title": "Your probation review is being arranged",
             "body": "{{manager.full_name}} will be in touch with a time.",
             "link": "/performance"},
        ],
    },
]
