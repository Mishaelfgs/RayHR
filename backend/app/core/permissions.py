"""Permission catalogue and default role templates.

Permissions are checked in the backend on every request. Roles are per-organisation
copies of these templates so each organisation can later customise them.
"""

PERMISSIONS: dict[str, str] = {
    "organisation.read": "View organisation profile and settings",
    "organisation.manage": "Change organisation settings",
    "users.read": "View user accounts",
    "users.manage": "Create, deactivate and assign roles to user accounts",
    "employees.read": "View the employee directory (non-sensitive fields)",
    "employees.read_sensitive": "View sensitive personal data (DOB, personal contact details)",
    "employees.write": "Create and update employee records",
    "employees.terminate": "Request termination of employment (decided via approval)",
    "departments.read": "View departments and positions",
    "departments.write": "Create and update departments and positions",
    "approvals.read": "View approval requests",
    "approvals.decide": "Approve or reject standard approval requests",
    "approvals.decide_sensitive": "Approve or reject high-risk approval requests",
    "leave.request": "Request leave for yourself",
    "leave.read_all": "View leave requests and balances for every employee",
    "leave.manage": "Manage leave types, holidays and adjustments; request leave for others",
    "recruitment.request": "Raise job requisitions and follow the hiring for your own roles",
    "recruitment.manage": "Run recruitment: vacancies, candidates and the application pipeline",
    "recruitment.hire": "Make final hiring decisions and convert a hire into an employee record",
    "performance.participate": "Take part in performance reviews and keep your own goals",
    "performance.manage": "Run performance cycles and oversee every review and goal",
    "attendance.record": "Clock in and out and request corrections to your own time records",
    "attendance.read_all": "View time records and absence reports for every employee",
    "attendance.manage": "Enter and edit time records and set attendance tracking options",
    "learning.participate": "Browse courses, enrol and record your own learning",
    "learning.manage": "Run the course catalogue, assign and record learning for anyone",
    "documents.access": "View your own and company documents, upload your own and acknowledge",
    "documents.manage": "Manage every employee's documents, company documents and letter templates",
    "audit.read": "View the audit trail and activity feed",
    "analytics.read": "View workforce analytics and the Command Centre",
    "reports.run": "Run, download and schedule reports on data your other permissions show",
    "agents.use": "Issue instructions to RayHR agents",
    "agents.manage": "Configure agents and autonomy levels",
    "workflows.read": "View automation workflows and monitor their runs",
    "workflows.manage": "Create, change, switch on and run automation workflows",
}

ALL = set(PERMISSIONS)

ROLE_TEMPLATES: dict[str, dict] = {
    "org_admin": {
        "name": "Organisation Administrator",
        "description": "Full administrative control of the organisation.",
        "permissions": ALL,
    },
    "hr_manager": {
        "name": "HR Manager",
        "description": "Leads HR operations, decides sensitive approvals.",
        "permissions": ALL - {"organisation.manage", "users.manage", "agents.manage"},
    },
    "hr_officer": {
        "name": "HR Officer",
        "description": "Runs day-to-day HR administration.",
        "permissions": {
            "organisation.read", "employees.read", "employees.read_sensitive", "employees.write",
            "employees.terminate", "departments.read", "approvals.read", "approvals.decide",
            "audit.read", "analytics.read", "agents.use", "leave.request", "leave.read_all",
            "leave.manage", "recruitment.request", "recruitment.manage",
            "performance.participate", "performance.manage", "attendance.record",
            "attendance.read_all", "attendance.manage", "learning.participate",
            "learning.manage", "documents.access", "documents.manage", "workflows.read",
            "reports.run",
        },
    },
    "line_manager": {
        "name": "Line Manager",
        "description": "Manages a team and decides team-level approvals.",
        "permissions": {
            "organisation.read", "employees.read", "departments.read", "approvals.read",
            "approvals.decide", "analytics.read", "agents.use", "leave.request",
            "recruitment.request", "performance.participate", "attendance.record",
            "learning.participate", "documents.access",
        },
    },
    "employee": {
        "name": "Employee",
        "description": "Self-service access.",
        "permissions": {"organisation.read", "employees.read", "departments.read",
                        "agents.use", "leave.request", "performance.participate",
                        "attendance.record", "learning.participate", "documents.access"},
    },
}

# Approvals at these risk levels require approvals.decide_sensitive.
SENSITIVE_RISK_LEVELS = {"high", "critical"}
