"""Workforce analytics and AI briefings.

What matters: every figure is reproducible from the data by hand, small groups don't
expose individuals, sections follow permissions, insights show their evidence, and an AI
briefing can only describe figures RayHR worked out (it's withheld otherwise).
"""

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from agents.testing import ScriptedModel, assistant_message
from sqlalchemy import select

from app.agents import briefing as br
from app.agents import runtime
from app.database.session import system_session
from app.models import (
    AnalyticsBriefing,
    Application,
    ApplicationEvent,
    AuditEvent,
    Candidate,
    Course,
    CourseAssignment,
    Department,
    Employee,
    JobRequisition,
    LeaveRequest,
    LeaveType,
    PerformanceCycle,
    PerformanceReview,
    Vacancy,
)
from app.models.enums import (
    ApplicationStage,
    AssignmentSource,
    AssignmentStatus,
    CandidateSource,
    CourseDelivery,
    CycleStatus,
    EmploymentStatus,
    EmploymentType,
    LeaveRequestStatus,
    RequisitionStatus,
    ReviewStatus,
    VacancyStatus,
)
from app.services import agents as agent_svc
from app.services import analytics

A = "/api/v1/analytics"
TODAY = date(2026, 6, 15)
ALL = frozenset({"analytics.read", "recruitment.manage", "leave.read_all",
                 "performance.manage", "learning.manage"})


def _emp(t, n: str, dept, hire: date, term: date | None = None, **kw) -> Employee:
    return Employee(organisation_id=t.org.id, employee_number=n, first_name=n, last_name="X",
                    work_email=f"{n.lower()}-{t.org.slug}@example.com", job_title="Engineer",
                    department_id=dept.id, hire_date=hire, termination_date=term,
                    employment_status=(EmploymentStatus.TERMINATED if term
                                       else EmploymentStatus.ACTIVE),
                    employment_type=kw.get("etype", EmploymentType.FULL_TIME))


def _build(t, permissions=ALL, **kw):
    with system_session() as db:
        db.info["rls_bypass"] = False
        db.info["org_id"] = t.org.id
        return analytics.build(db, t.org.id, permissions, today=TODAY, **kw)


@pytest.fixture
def org(make_tenant):
    """Engineering: 6 people since 2024, three leavers in 2026 (two in their first year),
    one 2026 hire. Sales: 3 people from 2025, one of whom left in January 2026."""
    t = make_tenant(n_employees=6)
    with system_session() as db:
        sales = Department(organisation_id=t.org.id, name="Sales", code="SAL")
        db.add(sales)
        db.flush()
        eng = t.department
        db.add_all([
            _emp(t, "X1", eng, date(2025, 10, 1), date(2026, 3, 10)),
            _emp(t, "X2", eng, date(2025, 9, 1), date(2026, 5, 20)),
            _emp(t, "X3", eng, date(2024, 2, 1), date(2026, 4, 30)),
            _emp(t, "H1", eng, date(2026, 2, 1), etype=EmploymentType.CONTRACT),
            _emp(t, "S1", sales, date(2025, 1, 1)),
            _emp(t, "S2", sales, date(2025, 1, 1)),
            _emp(t, "S3", sales, date(2025, 1, 1), date(2026, 1, 31)),
        ])
        db.commit()
        t.sales = sales
    return t


def test_workforce_figures_reproduce_by_hand(org):
    an = _build(org)
    s = an.workforce.summary
    assert (an.period.start, an.period.end) == (date(2025, 7, 1), TODAY)
    assert (an.period.previous_start, an.period.previous_end) == (date(2024, 7, 1),
                                                                   date(2025, 6, 30))
    # Month-ends Jul 2025..Jun 2026: Engineering 7 7 8 9 9 9 9 10 9 8 7 7 (sum 99),
    # Sales 3 x6 then 2 x6 (sum 30). Average (99 + 30) / 12 = 10.75, shown as 10.8.
    assert [p.headcount for p in an.workforce.trend] == [10, 10, 11, 12, 12, 12, 11, 12, 11,
                                                         10, 9, 9]
    assert (s.headcount, s.headcount_at_start, s.net_change) == (9, 10, -1)
    assert (s.hires, s.exits, s.first_year_exits) == (3, 4, 2)
    assert s.average_headcount == 10.8
    assert s.turnover_rate == 37.0  # 4 / 10.8, from the figures shown
    assert s.annualised_turnover_rate == 37.0
    assert (s.previous_hires, s.previous_exits, s.previous_turnover_rate) == (3, 0, 0.0)

    eng = next(d for d in an.workforce.departments if d.department == "Engineering")
    assert (eng.headcount, eng.exits, eng.average_headcount) == (7, 3, 8.3)  # 8.25 half-up
    assert eng.turnover_rate == 36.1 and not eng.suppressed
    sales = next(d for d in an.workforce.departments if d.department == "Sales")
    assert sales.suppressed and sales.turnover_rate is None and sales.exits == 1

    tenure = {c.label: c.count for c in an.workforce.tenure}
    assert tenure == {"Under 1 year": 1, "1 to 2 years": 2, "2 to 5 years": 6,
                      "5 to 10 years": 0, "10 years or more": 0}
    assert {c.label: c.count for c in an.workforce.employment_types} == {
        "full_time": 8, "contract": 1}

    by_title = {i.title: i for i in an.insights}
    up = by_title["Turnover is up on the previous period"]
    assert up.severity == "watch" and "4 people left in the last 12 months" in up.detail
    assert {e.label: e.value for e in up.evidence}["Turnover rate"] == 37.0
    assert "Many leavers were in their first year" in by_title
    assert "Headcount fell by 10%" in by_title
    assert not any(t.startswith("High turnover") for t in by_title)  # 36.1 < 2 x 37.0
    assert [i.ref for i in an.insights] == [f"I{n}" for n in range(1, len(an.insights) + 1)]
    assert all(i.basis and i.evidence for i in an.insights)


def test_small_groups_are_withheld(org):
    an = _build(org, department_id=org.sales.id)
    s = an.workforce.summary
    assert an.department.name == "Sales" and s.headcount == 2
    assert s.average_headcount == 2.5 and s.turnover_rate is None
    assert an.workforce.tenure is None and an.workforce.employment_types is None
    assert an.leave.suppressed and an.leave.by_type is None and an.leave.by_month is None
    assert an.leave.days_per_employee is None


def test_unknown_department_and_period_are_refused(org, make_tenant):
    other = make_tenant()
    with pytest.raises(Exception, match="Department not found"):
        _build(org, department_id=other.department.id)
    with pytest.raises(Exception, match="period must be one of"):
        _build(org, months=5)


def _recruitment(t, db):
    req = JobRequisition(organisation_id=t.org.id, reference="REQ-1", title="Engineer",
                         department_id=t.department.id, employment_type=EmploymentType.FULL_TIME,
                         justification="Growth", status=RequisitionStatus.APPROVED)
    db.add(req)
    db.flush()
    vac = Vacancy(organisation_id=t.org.id, requisition_id=req.id, title="Engineer",
                  description="Build things", status=VacancyStatus.OPEN,
                  opened_at=datetime(2026, 3, 1, tzinfo=UTC))
    db.add(vac)
    db.flush()
    paths = {  # name: (source, stages after "applied", days from applying to the last stage)
        "A": (CandidateSource.REFERRAL, ["screening", "interview", "offer", "hired"], 20),
        "B": (CandidateSource.JOB_BOARD, ["screening", "interview", "rejected"], 10),
        "C": (CandidateSource.JOB_BOARD, ["screening", "interview", "offer", "withdrawn"], 15),
        "D": (CandidateSource.JOB_BOARD, [], 0),
        "E": (CandidateSource.REFERRAL, ["screening", "interview", "offer", "hired"], 40),
        "F": (CandidateSource.AGENCY, ["screening", "interview", "offer", "rejected"], 30),
    }
    applied = datetime(2026, 3, 2, 9, tzinfo=UTC)
    for name, (source, stages, days) in paths.items():
        cand = Candidate(organisation_id=t.org.id, first_name=name, last_name="Cand",
                         email=f"{name}@example.com", source=source)
        db.add(cand)
        db.flush()
        app = Application(organisation_id=t.org.id, vacancy_id=vac.id, candidate_id=cand.id,
                          stage=ApplicationStage(stages[-1] if stages else "applied"),
                          created_at=applied)
        db.add(app)
        db.flush()
        prev = None
        for i, st in enumerate(["applied", *stages]):
            when = applied + timedelta(days=days if i == len(stages) else i)
            db.add(ApplicationEvent(organisation_id=t.org.id, application_id=app.id,
                                    kind="stage_change", from_stage=prev, to_stage=st,
                                    recorded_by_label="HR", recorded_at=when))
            prev = st


def test_recruitment_funnel_time_to_hire_and_insights(org):
    with system_session() as db:
        _recruitment(org, db)
        db.commit()
    r = _build(org).recruitment
    assert [(f.stage, f.reached, f.conversion) for f in r.funnel] == [
        ("applied", 6, None), ("screening", 5, 83.3), ("interview", 5, 100.0),
        ("offer", 4, 80.0), ("hired", 2, 50.0)]
    assert (r.applications, r.hires, r.rejected, r.withdrawn, r.in_progress) == (6, 2, 2, 1, 1)
    assert r.median_days_to_hire == 30.0 and r.hires_timed == 2  # 20 and 40 days
    assert {x.source: (x.applications, x.hires) for x in r.sources} == {
        "job_board": (3, 0), "referral": (2, 2), "agency": (1, 0)}
    assert r.open_vacancies == 1 and r.vacancies_open_over_60_days == 1
    assert r.oldest_vacancies[0].days_open == 106 and r.oldest_vacancies[0].applications == 6

    titles = {i.title: i for i in _build(org).insights}
    offers = titles["Many offers didn't end in a hire"]
    assert "2 of the 4 decided applications" in offers.detail
    assert "1 vacancy has been open over 60 days" in titles
    # Sales has no vacancies: the department filter applies to recruitment too.
    assert _build(org, department_id=org.sales.id).recruitment.applications == 0


def test_leave_performance_and_learning(org):
    with system_session() as db:
        emps = db.scalars(select(Employee).where(Employee.organisation_id == org.org.id,
                                                 Employee.department_id == org.department.id,
                                                 Employee.termination_date.is_(None))
                          .order_by(Employee.employee_number)).all()
        al = LeaveType(organisation_id=org.org.id, code="AL", name="Annual leave",
                       annual_entitlement_days=25, colour="#3b82f6")
        sick = LeaveType(organisation_id=org.org.id, code="SK", name="Sick leave",
                         annual_entitlement_days=0, tracks_balance=False)
        db.add_all([al, sick])
        db.flush()

        def leave(e, lt, start, days, status=LeaveRequestStatus.APPROVED):
            db.add(LeaveRequest(organisation_id=org.org.id, employee_id=e.id,
                                leave_type_id=lt.id, start_date=start,
                                end_date=start + timedelta(days=int(days) - 1), days=days,
                                status=status))
        leave(emps[0], al, date(2026, 2, 2), 5)
        leave(emps[1], al, date(2026, 4, 6), 3)
        leave(emps[2], sick, date(2026, 4, 13), 2)
        leave(emps[3], al, date(2025, 3, 3), 4)  # previous period
        leave(emps[4], al, date(2026, 6, 22), 5)  # upcoming
        leave(emps[5], al, date(2026, 7, 6), 2, LeaveRequestStatus.PENDING)

        cycle = PerformanceCycle(organisation_id=org.org.id, name="2026 mid-year",
                                 starts_on=date(2026, 1, 1), ends_on=date(2026, 6, 30),
                                 manager_review_due=date(2026, 6, 1), status=CycleStatus.ACTIVE)
        db.add(cycle)
        db.flush()
        for i, e in enumerate(emps[:6]):
            rated = i < 4
            db.add(PerformanceReview(
                organisation_id=org.org.id, cycle_id=cycle.id, employee_id=e.id,
                status=ReviewStatus.COMPLETED if rated else ReviewStatus.MANAGER_ASSESSMENT,
                rating=3 + (i % 2) if rated else None,
                manager_submitted_at=datetime(2026, 5, 10, tzinfo=UTC) if rated else None))

        course = Course(organisation_id=org.org.id, code="SEC", title="Security basics",
                        delivery=CourseDelivery.ONLINE, mandatory=True)
        db.add(course)
        db.flush()
        for i, e in enumerate(emps[:6]):
            done = i < 3
            db.add(CourseAssignment(
                organisation_id=org.org.id, employee_id=e.id, course_id=course.id,
                source=AssignmentSource.HR,
                status=AssignmentStatus.COMPLETED if done else AssignmentStatus.ASSIGNED,
                completed_on=date(2026, 4, 1) if done else None,
                expires_on=(date(2026, 6, 1) if i == 0 else date(2026, 7, 1)) if done else None,
                due_date=date(2026, 5, 1)))
        db.commit()

    an = _build(org)
    lv = an.leave
    assert (lv.days, lv.requests, lv.previous_days) == (10.0, 3, 4.0)
    assert lv.days_per_employee == 0.9  # 10 / 10.8
    assert (lv.upcoming_days, lv.upcoming_requests, lv.pending_requests) == (5.0, 1, 1)
    assert {(t.leave_type, t.days, t.requests) for t in lv.by_type} == {
        ("Annual leave", 8.0, 2), ("Sick leave", 2.0, 1)}
    assert {(m.month, m.leave_type, m.days) for m in lv.by_month} == {
        ("2026-02", "Annual leave", 5.0), ("2026-04", "Annual leave", 3.0),
        ("2026-04", "Sick leave", 2.0)}
    sales = next(d for d in lv.departments if d.department == "Sales")
    assert sales.suppressed and sales.days is None

    pf = an.performance
    assert pf.ratings_recorded == 4 and pf.rating_distribution is None  # under 5: withheld
    assert pf.average_rating is None
    c = pf.cycles[0]
    assert (c.reviews, c.completed, c.completion_rate) == (6, 4, 66.7)
    behind = next(i for i in an.insights if i.title == "2026 mid-year: reviews are behind")
    assert "due on 1 Jun 2026" in behind.detail

    lr = an.learning
    # One requirement each for six people; three complete, one of those expired.
    assert (lr.mandatory_required, lr.mandatory_compliant, lr.compliance_rate) == (6, 2, 33.3)
    assert lr.overdue == 3 and lr.expiring_soon == 2 and lr.completions == 3
    comp = next(i for i in an.insights if i.section == "learning" and "below 90%" in i.title)
    assert comp.severity == "concern"
    assert an.insights[0].severity == "concern"  # most serious first

    with system_session() as db:  # a fifth rating makes the distribution safe to show
        db.execute(PerformanceReview.__table__.update()
                   .where(PerformanceReview.cycle_id == c.id, PerformanceReview.rating.is_(None))
                   .values(rating=2, status=ReviewStatus.COMPLETED,
                           manager_submitted_at=datetime(2026, 5, 11, tzinfo=UTC)))
        db.commit()
    pf = _build(org).performance
    assert pf.ratings_recorded == 6
    assert [(r.rating, r.count) for r in pf.rating_distribution] == [
        (1, 0), (2, 2), (3, 2), (4, 2), (5, 0)]
    assert pf.average_rating == 3.0


def test_sections_follow_permissions(org, login, make_tenant):
    hr = login(org.users["hr_manager"]).get(A, params={"months": 6})
    assert hr.status_code == 200, hr.text
    body = hr.json()
    assert body["sections"] == ["workforce", "recruitment", "leave", "performance", "learning"]
    assert body["period"]["months"] == 6 and body["min_group"] == 5

    lm = login(org.users["line_manager"]).get(A).json()
    assert lm["sections"] == ["workforce"]
    assert lm["recruitment"] is None and lm["leave"] is None and lm["learning"] is None
    assert all(i["section"] == "workforce" for i in lm["insights"])

    assert login(org.users["employee"]).get(A).status_code == 403
    other = make_tenant()
    r = login(org.users["hr_manager"]).get(A, params={"department_id": str(other.department.id)})
    assert r.status_code == 404
    assert login(org.users["hr_manager"]).get(A, params={"months": 7}).status_code == 422


# --- Briefings -----------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _reset():
    agent_svc._minute_limiter.reset()
    yield
    runtime.set_model_factory(None)


@pytest.fixture
def model():
    m = ScriptedModel()
    runtime.set_model_factory(lambda: m)
    return m


def _reply(content: dict) -> list:
    return [assistant_message(json.dumps(content))]


GOOD = {
    "summary": "Turnover rose against the previous period and many leavers were new starters.",
    "points": [{"text": "4 people left, against none in the period before.",
                "refs": ["I1", "M2"]},
               {"text": "Headcount is down slightly.", "refs": ["M1"]}],
    "questions": ["What do exit conversations with first-year leavers say?"],
}


def test_briefing_without_ai_is_explained_not_simulated(org, login):
    c = login(org.users["hr_manager"])
    ov = c.get(f"{A}/briefings").json()
    assert ov["configured"] is False and ov["can_generate"] is False
    assert "no AI provider key" in ov["reason"] and ov["briefings"] == []
    r = c.post(f"{A}/briefings", json={"months": 12})
    assert r.status_code == 503 and r.json()["code"] == "ai_unavailable"


def test_briefing_is_grounded_cited_stored_and_audited(org, login, model):
    c = login(org.users["hr_manager"])
    first = c.get(A).json()
    assert first["insights"], "the fixture should produce insights to cite"
    model.extend([_reply(GOOD)])
    r = c.post(f"{A}/briefings", json={"months": 12})
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["status"] == "completed" and b["out_of_date"] is False
    assert b["content"]["points"][0]["refs"] == ["I1", "M2"]
    refs = {src["ref"] for src in b["sources"]}
    assert {"I1", "M1", "M2"} <= refs
    assert b["sections"] == first["sections"]

    # The model saw aggregates only (no names or employee numbers), and had no tools.
    call = model.calls[0]
    sent = json.dumps(call.input) + (call.system_instructions or "")
    assert call.tools == []
    for private in ("First0", "Last0", "E000", "X1 ", "private0@example.com"):
        assert private not in sent
    assert "Turnover is up on the previous period" in sent
    with system_session() as db:
        row = db.get(AnalyticsBriefing, b["id"])
        assert row.facts["items"][0]["ref"] == "M1" and row.input_tokens >= 0
        ev = db.scalar(select(AuditEvent).where(AuditEvent.organisation_id == org.org.id,
                                                AuditEvent.action == "analytics.briefing"))
        assert ev.details["status"] == "completed" and "content" not in ev.details

    ov = c.get(f"{A}/briefings").json()
    assert ov["can_generate"] is True and ov["briefings"][0]["id"] == b["id"]
    assert ov["briefings"][0]["out_of_date"] is False
    # A line manager sees workforce only, so can't read a briefing built on more.
    lm = login(org.users["line_manager"]).get(f"{A}/briefings").json()
    assert lm["briefings"] == []

    with system_session() as db:  # the figures move on: the briefing is out of date
        db.add(_emp(org, "N1", org.department, date(2026, 6, 1)))
        db.commit()
    c = login(org.users["hr_manager"])
    assert c.get(f"{A}/briefings").json()["briefings"][0]["out_of_date"] is True


@pytest.mark.parametrize(("content", "guardrail"), [
    ({**GOOD, "points": [{"text": "Turnover will reach 55% next year.", "refs": ["I1"]}]},
     "a number that isn't among RayHR's figures"),
    ({**GOOD, "points": [{"text": "Turnover rose.", "refs": ["I99"]}]},
     "didn't cite the figures"),
    ({**GOOD, "points": [{"text": "Turnover rose.", "refs": []}]}, "didn't cite the figures"),
    ({**GOOD, "summary": "HR should consider dismissing underperformers to cut costs."},
     "recommended a decision about people"),
])
def test_briefing_guardrails_withhold_untraceable_output(org, login, model, content, guardrail):
    c = login(org.users["hr_manager"])
    model.extend([_reply(content)])
    b = c.post(f"{A}/briefings", json={"months": 12}).json()
    assert b["status"] == "blocked" and b["content"] is None
    assert guardrail in b["error"]


def test_numbers_guardrail_allows_given_figures_and_rounding():
    facts = {"items": [{"ref": "M1", "detail": "Turnover 37.04% from 1,250 people; 8.25"}]}
    ctx = br.guard_context(facts)
    assert ctx["refs"] == {"M1"}
    for ok in (37.04, 37.0, 37, 1250, 8.3, 8):
        assert br.traceable(float(ok), ctx["numbers"]), ok
    for bad in (38, 1251, 12.5):
        assert not br.traceable(float(bad), ctx["numbers"]), bad
    assert br.numbers("I1 and M12 aren't figures, but 1,250 and 3.5% are") == {1250.0, 3.5}


def test_briefings_count_toward_the_daily_ai_limit(org, login, model):
    hr = org.users["hr_manager"]
    c = login(hr)
    with system_session() as db:
        before = agent_svc.used_today(db, hr.id)
    model.extend([_reply(GOOD)])
    assert c.post(f"{A}/briefings", json={"months": 12}).status_code == 201
    with system_session() as db:
        assert agent_svc.used_today(db, hr.id) == before + 1
