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
    ("knowledge", "Knowledge & Policies", "live", 6,
     "A policy library HR builds from company documents: searchable by everyone, by "
     "keywords and (with an embedding model) by meaning, and the assistant's source for "
     "policy answers, each citing the passages it used."),
    ("automation", "Automation Studio", "live", 4,
     "Workflows started by HR events, schedules or by hand that notify people, ask for "
     "approval, wait and check conditions, with retries and run monitoring. Approval and "
     "workflow notifications can be emailed once SMTP is configured."),
    ("agents", "AI Agents", "live", 5,
     "An HR assistant with specialists for people, time off, learning, performance, "
     "recruitment and company policies. It uses RayHR's own permission-checked tools "
     "and prepares changes that people confirm, within the organisation's autonomy "
     "setting."),
    ("intelligence", "Workforce Intelligence", "live", 6,
     "Workforce, recruitment, leave, performance and learning analytics with rule-based "
     "insights and optional cited AI briefings."),
    ("reports", "Reports", "live", 6,
     "Employee, headcount, leave, absence, training, vacancy and review reports as CSV or "
     "Excel, run on demand or on a weekly or monthly schedule."),
]


def get_capabilities() -> Capabilities:
    from app.agents import runtime

    configured = runtime.configured()
    modules = [ModuleCapability(key=k, name=n, status=s, phase=p, detail=d)
               for k, n, s, p, d in _MODULES]
    if not configured:
        for m in modules:
            if m.key == "agents":
                m.status = "not_configured"
    return Capabilities(
        modules=modules,
        ai=AICapability(
            status="live" if configured else "not_configured",
            mode="live" if configured else "unavailable",
            provider_key_configured=get_settings().ai_api_key is not None,
            detail=(
                f"The AI assistant uses {runtime.provider()} ({runtime.model_name()}) "
                "through RayHR's own permission-checked tools."
                if configured else runtime.not_configured_reason()
            ),
        ),
    )
