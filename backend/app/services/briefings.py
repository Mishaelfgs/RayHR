"""AI workforce briefings (optional; the analytics work without them).

A person who can see workforce analytics and use RayHR's AI (``analytics.read`` and
``agents.use``) can ask for a briefing on the view they're looking at. The model gets
only ``facts``: the figures and rule-based insights from services.analytics for the
sections that person can see, each with a reference. It writes a narrative that cites
those references; guardrails (app.agents.briefing) withhold any briefing that cites
nothing, states a number RayHR didn't work out, or recommends a decision about people.

Each request is stored before the model is called, with the exact facts it was given, and
audited without its content. A stored briefing is shown only to people who can see every
section it drew on.
"""

import hashlib
import json
import uuid
from datetime import UTC, date, datetime

from agents import OutputGuardrailTripwireTriggered
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import briefing as br
from app.agents import runtime
from app.core import metrics
from app.core.errors import BusinessRuleError, PermissionDeniedError
from app.models import AnalyticsBriefing, Organisation, User
from app.models.enums import ActorType, AgentRunStatus
from app.schemas import analytics as s
from app.services import agents as agent_service
from app.services import analytics, audit
from app.services.audit import Actor

HISTORY = 10


def _day(d: date) -> str:
    return f"{d:%-d %b %Y}"


def _pct(x: float | None) -> str:
    return "not shown (group too small)" if x is None else f"{x}%"


def facts(an: s.Analytics) -> dict:
    """The only data the model sees: aggregates and insights, each with a reference."""
    items: list[dict] = []

    def metric(section: str, title: str, detail: str) -> None:
        items.append({"ref": f"M{sum(i['kind'] == 'metric' for i in items) + 1}",
                      "kind": "metric", "section": section, "title": title, "detail": detail})

    w = an.workforce.summary
    metric("workforce", "Headcount",
           f"{w.headcount} people employed on {_day(an.as_of)}, against {w.headcount_at_start} "
           f"at the start of the period (a change of {w.net_change}). Average month-end "
           f"headcount {w.average_headcount}.")
    metric("workforce", "Hires and exits",
           f"{w.hires} hires and {w.exits} exits in the period, {w.first_year_exits} of them "
           f"in the first year of employment. Previous period: {w.previous_hires} hires, "
           f"{w.previous_exits} exits.")
    metric("workforce", "Turnover",
           f"Turnover {_pct(w.turnover_rate)} for the period (annualised "
           f"{_pct(w.annualised_turnover_rate)}); previous period "
           f"{_pct(w.previous_turnover_rate)}.")
    if an.department is None and an.workforce.departments:
        metric("workforce", "Headcount by department", "; ".join(
            f"{d.department} {d.headcount}" for d in an.workforce.departments[:12]) + ".")

    if r := an.recruitment:
        metric("recruitment", "Applications",
               f"{r.applications} applications made in the period: {r.hires} hired, "
               f"{r.in_progress} in progress, {r.rejected} rejected, {r.withdrawn} withdrawn.")
        metric("recruitment", "Pipeline", "; ".join(
            f"{f.stage} {f.reached}" + (f" ({f.conversion}% of the stage before)"
                                        if f.conversion is not None else "")
            for f in r.funnel) + ".")
        metric("recruitment", "Time to hire",
               (f"Median {r.median_days_to_hire} days from application to hire "
                f"({r.hires_timed} hires)" if r.median_days_to_hire is not None
                else "No hires in the period")
               + (f"; previous period {r.previous_median_days_to_hire} days "
                  f"({r.previous_hires_timed} hires)."
                  if r.previous_median_days_to_hire is not None else "."))
        metric("recruitment", "Open vacancies",
               f"{r.open_vacancies} open vacancies, {r.vacancies_open_over_60_days} of them "
               f"open more than {analytics.STALE_VACANCY_DAYS} days.")

    if lv := an.leave:
        per_head = (f" ({lv.days_per_employee} days per employee)"
                    if lv.days_per_employee is not None else "")
        prev_head = (f" ({lv.previous_days_per_employee} per employee)"
                     if lv.previous_days_per_employee is not None else "")
        metric("leave", "Leave taken",
               f"{lv.days} days of approved leave starting in the period{per_head}; previous "
               f"period {lv.previous_days} days{prev_head}.")
        if lv.by_type:
            metric("leave", "Leave by type", "; ".join(
                f"{t.leave_type} {t.days} days ({t.requests} requests)" for t in lv.by_type)
                + ".")
        metric("leave", "Leave ahead",
               f"{lv.pending_requests} requests awaiting a decision; {lv.upcoming_days} days "
               f"of approved leave starting in the next {analytics.UPCOMING_DAYS} days.")

    if pf := an.performance:
        if pf.rating_distribution:
            metric("performance", "Ratings",
                   f"{pf.ratings_recorded} manager ratings recorded, average "
                   f"{pf.average_rating} out of 5. By rating: " + ", ".join(
                       f"{c.rating}: {c.count}" for c in pf.rating_distribution) + ".")
        else:
            metric("performance", "Ratings",
                   f"{pf.ratings_recorded} manager ratings recorded: too few to break down.")
        for c in pf.cycles[:3]:
            metric("performance", f"Review cycle: {c.name}",
                   f"{c.completed} of {c.reviews} reviews have a manager rating "
                   f"({_pct(c.completion_rate)}); the cycle is {c.status}.")
        metric("performance", "Goals",
               f"{pf.goals_due} goals due in the period: " + (", ".join(
                   f"{g.label.replace('_', ' ')} {g.count}" for g in pf.goals_by_status)
                   or "none") + f". {pf.overdue_goals} open goals are past their due date.")

    if lr := an.learning:
        metric("learning", "Mandatory training",
               f"{lr.mandatory_compliant} of {lr.mandatory_required} mandatory requirements met "
               f"({_pct(lr.compliance_rate)}). {lr.overdue} assignments overdue; "
               f"{lr.expiring_soon} certifications expire within {analytics.EXPIRY_DAYS} days.")
        metric("learning", "Completions", f"{lr.completions} courses completed in the period.")

    for i in an.insights:
        items.append({"ref": i.ref, "kind": "insight", "section": i.section, "title": i.title,
                      "detail": i.detail, "severity": i.severity,
                      "evidence": [f"{e.label}: {e.value}{' ' + e.unit if e.unit else ''}"
                                   for e in i.evidence]})

    return {
        "period": {"months": an.period.months, "from": _day(an.period.start),
                   "to": _day(an.period.end), "previous_from": _day(an.period.previous_start),
                   "previous_to": _day(an.period.previous_end)},
        "department": an.department.name if an.department else "All departments",
        "sections": list(an.sections),
        "items": items,
    }


def digest(data: dict) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _visible(row: AnalyticsBriefing, sections: list[str]) -> bool:
    return set(row.sections or []) <= set(sections)


def read(row: AnalyticsBriefing, current_digest: str | None = None) -> s.BriefingRead:
    sources = [s.BriefingSource(ref=i["ref"], kind=i["kind"], section=i["section"],
                                title=i["title"], detail=i["detail"])
               for i in (row.facts or {}).get("items", [])]
    return s.BriefingRead(
        id=row.id, status=row.status.value, months=row.months, department_id=row.department_id,
        department=row.department_name,
        sections=row.sections or [], content=row.content, sources=sources, error=row.error,
        model=row.model, requested_by=row.requested_by.full_name if row.requested_by else None,
        created_at=row.created_at, finished_at=row.finished_at,
        out_of_date=current_digest is not None and row.input_digest != current_digest)


def _can_generate(permissions: frozenset[str]) -> bool:
    return "analytics.read" in permissions and "agents.use" in permissions


def overview(db: Session, user: User, permissions: frozenset[str], *, months: int,
             department_id: uuid.UUID | None) -> s.BriefingOverview:
    sections = analytics.sections_for(permissions)
    if not sections:
        raise PermissionDeniedError("You don't have access to workforce analytics")
    current = digest(facts(analytics.build(db, user.organisation_id, permissions,
                                           months=months, department_id=department_id)))
    rows = db.scalars(select(AnalyticsBriefing)
                      .where(AnalyticsBriefing.organisation_id == user.organisation_id)
                      .order_by(AnalyticsBriefing.created_at.desc()).limit(50)).all()
    visible = [r for r in rows if _visible(r, sections)][:HISTORY]
    policy = agent_service.get_policy(db, user.organisation_id)
    configured = runtime.configured()
    reason = None
    if not configured:
        reason = runtime.not_configured_reason()
    elif not policy.enabled:
        reason = "AI features are switched off for your organisation."
    elif not _can_generate(permissions):
        reason = "Your role can read briefings but not ask the AI for one."
    return s.BriefingOverview(
        configured=configured, enabled=policy.enabled,
        can_generate=configured and policy.enabled and _can_generate(permissions),
        reason=reason,
        briefings=[read(r, current if (r.months == months and r.department_id == department_id)
                        else None) for r in visible])


def generate(db: Session, user: User, actor: Actor, permissions: frozenset[str], *,
             months: int, department_id: uuid.UUID | None) -> AnalyticsBriefing:
    if actor.type != ActorType.USER:
        raise PermissionDeniedError("Workforce briefings are asked for by a person")
    if not _can_generate(permissions):
        raise PermissionDeniedError("Asking for a briefing needs workforce analytics and AI "
                                    "access")
    an = analytics.build(db, actor.organisation_id, permissions, months=months,
                         department_id=department_id)
    data = facts(an)
    if not an.workforce.summary.headcount and not an.insights:
        raise BusinessRuleError("There are no figures to brief on for this view yet.")
    agent_service.check_available(db, user, "AI briefings")

    row = AnalyticsBriefing(
        organisation_id=actor.organisation_id, requested_by_user_id=user.id, months=months,
        department_id=an.department.id if an.department else None,
        department_name=an.department.name if an.department else None,
        sections=list(an.sections), facts=data, status=AgentRunStatus.RUNNING,
        input_digest=digest(data), model=runtime.model_name())
    db.add(row)
    db.commit()
    row_id = row.id
    org_name = db.scalar(select(Organisation.name).where(Organisation.id == actor.organisation_id))
    ctx = br.guard_context(data)

    content, error, status, guardrail = None, None, AgentRunStatus.COMPLETED, None
    tokens = (0, 0)
    try:
        result = runtime.run_once(br.agent(org_name or "the organisation"), br.prompt(data),
                                  workflow="RayHR workforce briefing", guardrails=br.GUARDRAILS,
                                  context=ctx)
        output = result.final_output_as(br.BriefingOutput, raise_if_incorrect_type=True)
        content = br.clip(output, ctx["refs"])
        usage = result.context_wrapper.usage
        tokens = (usage.input_tokens, usage.output_tokens)
    except OutputGuardrailTripwireTriggered as exc:
        guardrail = exc.guardrail_result.guardrail.get_name()
        status = AgentRunStatus.BLOCKED
        why = br.GUARDRAIL_TEXT.get(guardrail, "it broke a rule")
        error = (f"The briefing was withheld because {why}. The figures and insights above "
                 "are unaffected; try again or read them directly.")
    except Exception as exc:  # noqa: BLE001 - every failure is recorded and explained
        status = AgentRunStatus.FAILED
        error = agent_service.failure_message(exc, row_id)
    db.rollback()

    row = db.get(AnalyticsBriefing, row_id)
    row.status, row.content, row.error = status, content, error
    row.input_tokens, row.output_tokens = tokens
    row.finished_at = datetime.now(UTC)
    view = f"{months} months, {row.department_name or 'all departments'}"
    audit.record(db, actor, action="analytics.briefing", category="analytics",
                 entity_type="analytics_briefing", entity_id=row.id,
                 summary=f"AI workforce briefing {status.value} ({view})",
                 details={"status": status.value, "guardrail": guardrail, "model": row.model,
                          "months": months, "department_id": str(row.department_id)
                          if row.department_id else None, "sections": row.sections})
    db.commit()
    db.refresh(row)
    metrics.AI_RUNS.labels("briefing", status.value).inc()
    metrics.AI_TOKENS.labels("input").inc(tokens[0])
    metrics.AI_TOKENS.labels("output").inc(tokens[1])
    return row
