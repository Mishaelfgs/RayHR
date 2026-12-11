"""Honest description of which RayHR modules are live in this deployment.

The frontend uses this to label modules that are not yet built (or not configured)
instead of showing invented data.
"""

from typing import Literal

from pydantic import BaseModel

from app.core.config import get_settings

Status = Literal["live", "planned", "not_configured"]


class ModuleCapability(BaseModel):
    key: str
    name: str
    status: Status
    phase: int
    detail: str


class AICapability(BaseModel):
    status: Status
    mode: Literal["live", "unavailable"]
    detail: str
    provider_key_configured: bool


class Capabilities(BaseModel):
    modules: list[ModuleCapability]
    ai: AICapability


_MODULES = [
    ("command_centre", "Command Centre", "live", 2,
     "Organisation overview, approvals and activity from live data."),
    ("people", "People Management", "live", 3,
     "Directory, profiles, editing with change history, emergency contacts, departments, "
     "positions and approval-gated termination."),
    ("recruitment", "Recruitment", "live", 3,
     "Approved requisitions, vacancies, candidates and a staged pipeline; hires create "
     "employee records. Job-board publishing and AI screening are planned."),
    ("leave", "Leave & Attendance", "live", 3,
     "Leave types, balances, requests with manager approval, holidays and adjustments; "
     "clock in and out, timesheets, approved corrections and absence reports."),
    ("performance", "Performance Management", "live", 3,
     "Review cycles, goals with check-ins, and self and manager reviews with human ratings. "
     "Calibration and 360 feedback are planned."),
    ("learning", "Learning & Development", "live", 3,
     "Course catalogue, assignments and self-enrolment, verified completions, certificate "
     "expiry and mandatory-training compliance. Skills tracking is planned."),
    ("documents", "Documents", "live", 3,
     "Employee and company documents with visibility levels, acknowledgements, audited "
     "downloads, and letter templates generated as PDF. E-signature is planned."),
    ("automation", "Automation Studio", "live", 4,
     "Workflows started by HR events, schedules or by hand that notify people, ask for "
     "approval, wait and check conditions, with retries and run monitoring. Approval and "
     "workflow notifications can be emailed once SMTP is configured."),
    ("agents", "AI Agents", "planned", 5,
     "Orchestrator and specialist agents using controlled backend tools."),
    ("knowledge", "Knowledge & Policies", "planned", 6, "Policy ingestion and grounded retrieval."),
    ("intelligence", "Workforce Intelligence", "live", 6,
     "Headcount and department analytics are live; deeper analytics arrive in Phase 6."),
    ("reports", "Reports", "planned", 6, "Scheduled and exportable reports."),
]


def get_capabilities() -> Capabilities:
    key_present = get_settings().openai_api_key is not None
    return Capabilities(
        modules=[ModuleCapability(key=k, name=n, status=s, phase=p, detail=d)
                 for k, n, s, p, d in _MODULES],
        ai=AICapability(
            status="planned" if key_present else "not_configured",
            mode="unavailable",
            provider_key_configured=key_present,
            detail=(
                "The AI orchestration layer is implemented in Phase 5. Instructions are not "
                "processed by a model in this deployment."
                + ("" if key_present else " RAYHR_OPENAI_API_KEY is also not set.")
            ),
        ),
    )
