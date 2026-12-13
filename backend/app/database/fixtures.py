"""DEVELOPMENT FIXTURES — clearly labelled sample data for local development only.

Creates two organisations (to exercise tenant isolation) with departments, positions,
employees, users and a handful of approval requests. Every fixture organisation is
flagged ``settings.dev_fixture = true`` and the UI shows a "Development data" badge.

Usage:
    uv run python -m app.database.fixtures            # create if missing

Refuses to run when RAYHR_ENVIRONMENT=production.
"""

import os
import random
import sys
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select

from app.approvals.service import create_approval, decide
from app.core.config import get_settings
from app.core.permissions import ROLE_TEMPLATES
from app.core.security import hash_password
from app.database.session import system_session
from app.models import (
    Department,
    Employee,
    LeaveRequest,
    LeaveType,
    Organisation,
    Position,
    PublicHoliday,
    Role,
    User,
)
from app.models.enums import ActorType, EmploymentStatus, EmploymentType, RiskLevel
from app.schemas.leave import LeaveRequestCreate
from app.services import audit, leave, notifications
from app.services.audit import Actor
from app.services.organisations import provision_organisation

DEFAULT_PASSWORD = "RayHR-dev-2026!"

FIRST = ["Amara", "Liam", "Chidi", "Sofia", "Kwame", "Hannah", "Mateo", "Aisha", "Noah", "Zara",
         "Ethan", "Ngozi", "Lucas", "Priya", "Oliver", "Fatima", "Daniel", "Yuki", "Samuel",
         "Leila", "Tobi", "Grace", "Ibrahim", "Elena", "Kofi", "Maya", "Felix", "Adaeze", "Ravi",
         "Chloe", "Emeka", "Ines", "Jonas", "Nia", "Omar", "Ruth", "Tariq", "Uche", "Vera", "Wale"]
LAST = ["Okafor", "Bennett", "Mensah", "Rossi", "Adeyemi", "Schmidt", "Garcia", "Bello",
        "Thompson", "Hussain", "Nwosu", "Kowalski", "Patel", "Eze", "Laurent", "Owusu", "Silva",
        "Tanaka", "Ibrahim", "Clarke", "Abubakar", "Fischer", "Mbeki", "Novak", "Afolabi"]

DEPARTMENTS = [
    ("Executive Office", "EXEC", [("Chief Executive Officer", "C1", 1)]),
    ("Human Resources", "HR", [("HR Manager", "M2", 1), ("HR Officer", "P3", 3)]),
    ("Finance", "FIN", [("Finance Manager", "M2", 1), ("Accountant", "P3", 5)]),
    ("Engineering", "ENG", [("Engineering Manager", "M2", 2), ("Software Engineer", "P3", 18),
                            ("QA Engineer", "P2", 4)]),
    ("Sales", "SALES", [("Sales Manager", "M2", 1), ("Account Executive", "P2", 9)]),
    ("Operations", "OPS", [("Operations Lead", "M1", 1), ("Operations Analyst", "P2", 6)]),
    ("Customer Success", "CS", [("Customer Success Manager", "P3", 6)]),
]


def _seed_org(db, *, name: str, slug: str, size: int, rng: random.Random, email_domain: str,
              with_users: bool) -> Organisation:
    org = provision_organisation(db, name=name, slug=slug, country_code="GB",
                                 timezone="Europe/London")
    org.settings = {"dev_fixture": True}
    system = Actor.system(org.id, "Development fixture loader")
    today = date.today()

    depts: list[tuple[Department, list[Position]]] = []
    for dname, code, positions in DEPARTMENTS:
        d = Department(organisation_id=org.id, name=dname, code=code)
        db.add(d)
        db.flush()
        plist = []
        for i, (title, grade, hc) in enumerate(positions):
            p = Position(organisation_id=org.id, title=title, code=f"{code}-{i + 1:02d}",
                         department_id=d.id, grade=grade, budgeted_headcount=hc)
            db.add(p)
            plist.append(p)
        depts.append((d, plist))
    db.flush()

    employees: list[Employee] = []
    used_names: set[str] = set()
    # Fill positions in order; managers (index 0) first so they can be assigned.
    slots = [(d, p) for d, plist in depts for p in plist for _ in range(p.budgeted_headcount)]
    rng.shuffle(slots)
    slots.sort(key=lambda s: 0 if s[1].grade in ("C1", "M2", "M1") else 1)
    for n, (dept, pos) in enumerate(slots[:size]):
        while True:
            fn, ln = rng.choice(FIRST), rng.choice(LAST)
            if (fn, ln) not in used_names:
                used_names.add((fn, ln))
                break
        hire = today - timedelta(days=rng.randint(20, 365 * 5))
        status, term = EmploymentStatus.ACTIVE, None
        roll = rng.random()
        if roll < 0.12 and pos.grade not in ("C1", "M2"):
            status = EmploymentStatus.TERMINATED
            term = min(today - timedelta(days=1),
                       hire + timedelta(days=rng.randint(120, 900)))
            if term <= hire:
                term = hire + timedelta(days=1)
        elif roll < 0.17:
            status = EmploymentStatus.ON_LEAVE
        elif roll < 0.24 and pos.grade not in ("C1", "M2"):
            status = EmploymentStatus.ONBOARDING
            hire = today + timedelta(days=rng.randint(-10, 28))
        emp = Employee(
            organisation_id=org.id, employee_number=f"{slug.upper()[:3]}-{1001 + n}",
            first_name=fn, last_name=ln, work_email=f"{fn}.{ln}@{email_domain}".lower(),
            job_title=pos.title, department_id=dept.id, position_id=pos.id,
            employment_status=status, termination_date=term,
            employment_type=rng.choices(list(EmploymentType), weights=[80, 6, 9, 2, 3])[0],
            hire_date=hire, work_location=rng.choice(["London", "Lagos", "Remote", "Manchester"]),
            personal_email=f"{fn}{rng.randint(10, 99)}@example.com".lower(),
            phone=f"+44 7700 9{rng.randint(10000, 99999)}",
            date_of_birth=hire - timedelta(days=365 * rng.randint(22, 50)),
        )
        db.add(emp)
        employees.append(emp)
    db.flush()

    # Reporting lines: department managers report to the CEO; staff to their dept manager.
    ceo = next((e for e in employees if e.job_title == "Chief Executive Officer"), None)
    for dept, _ in depts:
        members = [e for e in employees if e.department_id == dept.id]
        heads = [e for e in members if e.job_title.endswith(("Manager", "Lead"))
                 and e.employment_status != EmploymentStatus.TERMINATED
                 and e.job_title != "Customer Success Manager"]
        head = heads[0] if heads else None
        if head:
            dept.head_employee_id = head.id
            head.manager_id = ceo.id if ceo and ceo.id != head.id else None
        for e in members:
            if e is not head and e is not ceo:
                e.manager_id = head.id if head else (ceo.id if ceo else None)
    audit.record(db, system, action="fixtures.loaded", category="admin",
                 summary=f"Development fixtures loaded: {len(employees)} employees")

    if with_users:
        roles = {r.key: r for r in db.scalars(select(Role).where(Role.organisation_id == org.id))}
        password = os.environ.get("RAYHR_SEED_PASSWORD", DEFAULT_PASSWORD)
        pw_hash = hash_password(password)
        accounts = [
            ("admin", "Ada Admin", "org_admin"),
            ("hr.manager", "Henry HR-Manager", "hr_manager"),
            ("hr.officer", "Olivia HR-Officer", "hr_officer"),
            ("manager", "Marcus Line-Manager", "line_manager"),
            ("employee", "Erin Employee", "employee"),
        ]
        users: dict[str, User] = {}
        for local, full_name, role_key in accounts:
            u = User(organisation_id=org.id, email=f"{local}@{email_domain}", full_name=full_name,
                     password_hash=pw_hash, roles=[roles[role_key]])
            db.add(u)
            users[role_key] = u
        db.flush()

        def as_user(u: User) -> Actor:
            return Actor(ActorType.USER, u.id, u.full_name, org.id)

        onboarding = [e for e in employees if e.employment_status == EmploymentStatus.ONBOARDING]
        requests = [
            (users["line_manager"], "recruitment_requisition",
             "Requisition: 2 × Software Engineer (Engineering)", RiskLevel.MEDIUM,
             "Backfill for two engineers who left in the last quarter."),
            (users["hr_officer"], "employee_record_change",
             "Change of bank details for payroll", RiskLevel.HIGH,
             "Sensitive record change submitted via HR desk; requires senior sign-off."),
            (users["hr_officer"], "document_issue",
             f"Issue appointment letter{' to ' + onboarding[0].full_name if onboarding else ''}",
             RiskLevel.MEDIUM, "Letter generated from the approved appointment template."),
            (users["line_manager"], "vacancy_publication",
             "Publish vacancy: Operations Analyst", RiskLevel.LOW,
             "External job boards and careers page."),
            (users["hr_manager"], "policy_update",
             "Adopt revised remote-working policy v2.1", RiskLevel.HIGH,
             "Supersedes v2.0; effective from the first of next month."),
        ]
        for requester, kind, title, risk, desc in requests:
            create_approval(db, as_user(requester), approval_type=kind, title=title,
                            risk_level=risk, description=desc,
                            payload={"dev_fixture": True},
                            required_permission="approvals.decide")
        for u in users.values():
            notifications.notify(
                db, organisation_id=org.id, user_id=u.id, category="system",
                title="Welcome to RayHR",
                body="This workspace contains development fixture data, not real employees.",
            )
    return org


# England & Wales bank holidays (gov.uk), including substitute days.
UK_HOLIDAYS = [
    ("2026-01-01", "New Year's Day"), ("2026-04-03", "Good Friday"),
    ("2026-04-06", "Easter Monday"), ("2026-05-04", "Early May bank holiday"),
    ("2026-05-25", "Spring bank holiday"), ("2026-08-31", "Summer bank holiday"),
    ("2026-12-25", "Christmas Day"), ("2026-12-28", "Boxing Day (substitute day)"),
    ("2027-01-01", "New Year's Day"), ("2027-03-26", "Good Friday"),
    ("2027-03-29", "Easter Monday"), ("2027-05-03", "Early May bank holiday"),
    ("2027-05-31", "Spring bank holiday"), ("2027-08-30", "Summer bank holiday"),
    ("2027-12-27", "Christmas Day (substitute day)"),
    ("2027-12-28", "Boxing Day (substitute day)"),
]

LEAVE_TYPES = [
    # code, name, entitlement, tracks_balance, is_paid, requires_approval, colour
    ("AL", "Annual leave", 25, True, True, True, "#3161c9"),
    ("SICK", "Sickness absence", 0, False, True, False, "#c26e12"),
    ("UNP", "Unpaid leave", 0, False, False, True, "#6b7280"),
    ("COMP", "Compassionate leave", 5, True, True, True, "#7c3aed"),
]


def _link(db, user: User | None, emp: Employee | None) -> None:
    if user and emp and user.employee_id is None:
        user.employee_id = emp.id


def seed_people_and_leave(db, org: Organisation) -> bool:
    """Phase 3 fixtures: link sign-in accounts to employee records, add leave types,
    public holidays and a few sample requests. Idempotent: skipped if leave types exist."""
    if db.scalar(select(LeaveType.id).where(LeaveType.organisation_id == org.id).limit(1)):
        return False
    system = Actor.system(org.id, "Development fixture loader")
    for code, name, days, tracks, paid, approval, colour in LEAVE_TYPES:
        db.add(LeaveType(organisation_id=org.id, code=code, name=name,
                         annual_entitlement_days=days, tracks_balance=tracks, is_paid=paid,
                         requires_approval=approval, colour=colour,
                         # Annual leave: up to 5 unused days carry over, used by 31 March.
                         carry_over_max_days=5 if code == "AL" else 0,
                         carry_over_expiry_month=3 if code == "AL" else None))
    for d, name in UK_HOLIDAYS:
        db.add(PublicHoliday(organisation_id=org.id, holiday_date=date.fromisoformat(d),
                             name=name))
    db.flush()

    users = {u.email.split("@")[0]: u for u in
             db.scalars(select(User).where(User.organisation_id == org.id))}
    active = [e for e in db.scalars(select(Employee).where(Employee.organisation_id == org.id)
                                    .order_by(Employee.employee_number))
              if e.employment_status == EmploymentStatus.ACTIVE]

    def first(title: str) -> Employee | None:
        return next((e for e in active if e.job_title == title), None)

    eng = db.scalar(select(Department).where(Department.organisation_id == org.id,
                                             Department.code == "ENG"))
    eng_head = db.get(Employee, eng.head_employee_id) if eng and eng.head_employee_id else None
    report = next((e for e in active if eng_head and e.manager_id == eng_head.id), None)
    _link(db, users.get("admin"), first("Chief Executive Officer"))
    _link(db, users.get("hr.manager"), first("HR Manager"))
    _link(db, users.get("hr.officer"), first("HR Officer"))
    _link(db, users.get("manager"), eng_head)
    _link(db, users.get("employee"), report)
    audit.record(db, system, action="fixtures.loaded", category="admin",
                 summary="Development fixtures: leave types, UK bank holidays and account links")
    db.commit()

    emp_user, mgr_user = users.get("employee"), users.get("manager")
    if not (emp_user and mgr_user and report and eng_head):
        return True
    al = db.scalar(select(LeaveType).where(LeaveType.organisation_id == org.id,
                                           LeaveType.code == "AL"))
    sick = db.scalar(select(LeaveType).where(LeaveType.organisation_id == org.id,
                                             LeaveType.code == "SICK"))
    today = date.today()
    monday = today - timedelta(days=today.weekday())

    def actor(u: User) -> Actor:
        return Actor(ActorType.USER, u.id, u.full_name, org.id)

    def book(u: User, lt: LeaveType, start: date, end: date, reason: str,
             emp: Employee | None = None):
        if start.year != end.year or start < (emp or report).hire_date:
            return None
        try:
            return leave.submit_request(
                db, actor(u), frozenset({"leave.request"}),
                LeaveRequestCreate(leave_type_id=lt.id, start_date=start, end_date=end,
                                   reason=reason))
        except Exception as exc:  # fixture data must never block start-up
            db.rollback()
            print(f"  skipped sample leave request: {exc}")
            return None

    # Earlier this year: approved by the manager
    past = book(emp_user, al, monday - timedelta(weeks=10), monday - timedelta(weeks=10, days=-4),
                "Family holiday")
    if past and past.approval_id:
        decide(db, actor(mgr_user), frozenset({"approvals.decide"}), past.approval_id,
               "approve", "Enjoy the break")
        db.commit()
    book(emp_user, sick, monday - timedelta(weeks=3, days=-1),
         monday - timedelta(weeks=3, days=-1), "Unwell")
    # Upcoming: awaiting the line manager
    book(emp_user, al, monday + timedelta(weeks=2), monday + timedelta(weeks=2, days=2),
         "Short break")
    return True


HISTORY_REASON = "Past leave (development fixture)"


def seed_leave_history(db, org: Organisation) -> bool:
    """Phase 6 fixtures: a year of past leave for the people analytics. HR records each
    request for the employee and the HR manager approves it, through the same services
    as the app, so balances, approvals and the audit trail stay consistent. Idempotent:
    skipped once any request carries HISTORY_REASON. Needs the HR accounts (tenant A)."""
    if db.scalar(select(LeaveRequest.id).where(LeaveRequest.organisation_id == org.id,
                                               LeaveRequest.reason == HISTORY_REASON).limit(1)):
        return False
    users = {u.email.split("@")[0]: u for u in
             db.scalars(select(User).where(User.organisation_id == org.id))}
    officer, manager = users.get("hr.officer"), users.get("hr.manager")
    types = {lt.code: lt for lt in db.scalars(select(LeaveType).where(
        LeaveType.organisation_id == org.id))}
    if not (officer and manager and "AL" in types and "SICK" in types):
        return False
    rng = random.Random(f"leave-history-{org.slug}")
    today = date.today()
    hr = Actor(ActorType.USER, officer.id, officer.full_name, org.id)
    approver = Actor(ActorType.USER, manager.id, manager.full_name, org.id)
    hr_perms = frozenset(ROLE_TEMPLATES["hr_officer"]["permissions"])
    approver_perms = frozenset(ROLE_TEMPLATES["hr_manager"]["permissions"])
    linked = {u.employee_id for u in users.values()}  # their own leave is left to them
    people = [e for e in db.scalars(select(Employee).where(Employee.organisation_id == org.id)
                                    .order_by(Employee.employee_number))
              if e.employment_status == EmploymentStatus.ACTIVE and e.id not in linked]
    booked = 0
    for emp in people:
        plan = [(types["AL"], rng.randint(1, 5)) for _ in range(rng.randint(1, 3))]
        if rng.random() < 0.35:
            plan.append((types["SICK"], rng.randint(1, 2)))
        for lt, days in plan:
            start = today - timedelta(days=rng.randint(14, 330))
            start -= timedelta(days=start.weekday())  # a Monday
            end = start + timedelta(days=days - 1)
            if start < emp.hire_date or start.year != end.year:
                continue
            try:
                req = leave.submit_request(db, hr, hr_perms, LeaveRequestCreate(
                    employee_id=emp.id, leave_type_id=lt.id, start_date=start, end_date=end,
                    reason=HISTORY_REASON))
                if req.approval_id:
                    decide(db, approver, approver_perms, req.approval_id, "approve", None)
                db.commit()
                booked += 1
            except Exception:  # noqa: BLE001 - overlaps or balance rules: skip that one
                db.rollback()
    print(f"  {org.name}: {booked} past leave requests for analytics")
    return booked > 0


CANDIDATES = [
    # first, last, source, stage, note
    ("Ifeoma", "Chukwu", "referral", "offer", "Excellent pairing session; references checked."),
    ("Tomas", "Lindqvist", "job_board", "interview", "Panel interview booked."),
    ("Mei", "Chen", "careers_site", "interview", None),
    ("Bayo", "Adewale", "agency", "screening", None),
    ("Sara", "Haddad", "careers_site", "screening", None),
    ("Jack", "Morrison", "job_board", "applied", None),
    ("Lucia", "Ferreira", "direct", "applied", None),
    ("Pavel", "Horak", "job_board", "rejected",
     "Strong candidate, but the role needs production Postgres experience."),
]


def seed_recruitment(db, org: Organisation) -> bool:
    """Recruitment fixtures: an approved requisition with an open vacancy and candidates at
    every stage, plus one requisition awaiting approval. Idempotent."""
    from app.models import JobRequisition
    from app.schemas.recruitment import (
        ApplicationCreate,
        CandidateCreate,
        RequisitionCreate,
        StageMove,
        VacancyCreate,
    )
    from app.services import recruitment

    if db.scalar(select(JobRequisition.id).where(JobRequisition.organisation_id == org.id)
                 .limit(1)):
        return False
    users = {u.email.split("@")[0]: u for u in
             db.scalars(select(User).where(User.organisation_id == org.id))}
    mgr, hr_mgr, hr_off = users.get("manager"), users.get("hr.manager"), users.get("hr.officer")
    if not (mgr and hr_mgr and hr_off):
        return False
    db.info["org_id"] = org.id

    def actor(u: User) -> Actor:
        return Actor(ActorType.USER, u.id, u.full_name, org.id)

    manage = frozenset({"recruitment.manage", "recruitment.request"})
    eng = db.scalar(select(Department).where(Department.organisation_id == org.id,
                                             Department.code == "ENG"))
    swe = db.scalar(select(Position).where(Position.organisation_id == org.id,
                                           Position.code == "ENG-02"))
    req = recruitment.create_requisition(db, actor(mgr), RequisitionCreate(
        title="Software Engineer", department_id=eng.id if eng else None,
        position_id=swe.id if swe else None, headcount=2, location="London / hybrid",
        justification="Two open Software Engineer seats after last quarter's leavers; "
                      "the platform roadmap needs them filled by spring.",
        salary_min=55000, salary_max=72000))
    decide(db, actor(hr_mgr), frozenset({"approvals.decide"}), req.approval_id, "approve",
           "Within the approved headcount plan.")
    vac = recruitment.create_vacancy(db, actor(hr_off), manage, VacancyCreate(
        requisition_id=req.id,
        description="Join the platform team building RayHR's core services: APIs, data "
                    "pipelines and the reliability work behind them.",
        requirements="Python and SQL in production; comfortable owning services end to end."))
    recruitment.change_vacancy_status(db, actor(hr_off), manage, vac.id, "open")
    path = ["screening", "interview", "offer"]
    for first, last, source, stage, note in CANDIDATES:
        app = recruitment.add_application(db, actor(hr_off), manage, vac.id, ApplicationCreate(
            candidate=CandidateCreate(first_name=first, last_name=last,
                                      email=f"{first}.{last}@example.com".lower(),
                                      source=source, location="London")))
        steps = (path[:path.index(stage) + 1] if stage in path
                 else ["screening", "rejected"] if stage == "rejected" else [])
        for i, step in enumerate(steps):
            last_step = i == len(steps) - 1
            recruitment.move_application(db, actor(hr_off), manage, app.id, StageMove(
                to_stage=step, note=note if last_step else None))
        if stage == "interview" and first == "Tomas":
            recruitment.add_note(db, actor(mgr), frozenset({"recruitment.request"}), app.id,
                                 "First interview: clear communicator, solid on testing.")
    recruitment.create_requisition(db, actor(mgr), RequisitionCreate(
        title="QA Engineer", department_id=eng.id if eng else None, headcount=1,
        justification="Release cadence has doubled; we need dedicated test automation.",
        salary_min=45000, salary_max=55000))
    return True


def seed_performance(db, org: Organisation) -> bool:
    """Performance fixtures: an active year-end cycle, goals with check-ins, and reviews at
    different stages for the engineering manager's team. Idempotent."""
    from app.models import PerformanceCycle
    from app.schemas.performance import (
        CheckInCreate,
        CycleCreate,
        GoalCreate,
        ManagerAssessmentInput,
        SelfAssessmentInput,
    )
    from app.services import performance

    if db.scalar(select(PerformanceCycle.id).where(PerformanceCycle.organisation_id == org.id)
                 .limit(1)):
        return False
    users = {u.email.split("@")[0]: u for u in
             db.scalars(select(User).where(User.organisation_id == org.id))}
    hr, mgr, emp = users.get("hr.manager"), users.get("manager"), users.get("employee")
    if not (hr and mgr and emp and mgr.employee_id and emp.employee_id):
        return False
    db.info["org_id"] = org.id

    def actor(u: User) -> Actor:
        return Actor(ActorType.USER, u.id, u.full_name, org.id)

    hr_perms = frozenset({"performance.manage", "performance.participate"})
    me_perms = frozenset({"performance.participate"})
    year = date.today().year
    cycle = performance.create_cycle(db, actor(hr), CycleCreate(
        name=f"{year} year-end review", starts_on=date(year, 1, 1), ends_on=date(year, 12, 31),
        self_review_due=date(year, 12, 19), manager_review_due=date(year + 1, 1, 16)))
    performance.activate_cycle(db, actor(hr), hr_perms, cycle.id)

    goals = [
        (emp, emp, "Ship the self-service payslip download", 60, "on_track",
         "API done; UI in review."),
        (emp, emp, "Cut p95 API latency below 300 ms", 30, "at_risk",
         "Blocked on the database upgrade."),
        (emp, mgr, "Mentor a new joiner through their first quarter", 100, "completed",
         "Great feedback from the joiner."),
    ]
    for owner, author, title, progress, status, note in goals:
        g = performance.create_goal(db, actor(author), me_perms, GoalCreate(
            employee_id=owner.employee_id, cycle_id=cycle.id, title=title,
            due_date=date(year, 12, 31)))
        performance.check_in(db, actor(owner), me_perms, g.id, CheckInCreate(
            progress=progress, status=status, note=note))

    reviews, _ = performance.list_reviews(db, actor(mgr), me_perms, scope="team",
                                          cycle_id=cycle.id)
    mine = next((r for r in reviews if r.employee_id == emp.employee_id), None)
    if mine:
        performance.save_self(db, actor(emp), me_perms, mine.id, SelfAssessmentInput(
            text="Delivered the payslip API and mentored a new joiner. Latency work slipped "
                 "behind the database upgrade; I want to finish it early next year.",
            self_rating=4, submit=True))
        performance.save_manager(db, actor(mgr), me_perms, mine.id, ManagerAssessmentInput(
            text="Draft: strong delivery on payslips; agree latency was outside their control."))
    return True


def seed_attendance(db, org: Organisation) -> bool:
    """Attendance fixtures: tracking from two weeks ago, generated clock records for every
    active employee on working days (skipping leave, holidays and a few random days, which
    then show as absences), and one pending correction from employee@. Idempotent."""
    from zoneinfo import ZoneInfo

    from app.models import AttendanceRecord, LeaveRequest
    from app.models.enums import AttendanceSource, LeaveRequestStatus
    from app.schemas.attendance import AttendanceSettings, CorrectionCreate
    from app.services import attendance

    if db.scalar(select(AttendanceRecord.id).where(AttendanceRecord.organisation_id == org.id)
                 .limit(1)):
        return False
    users = {u.email.split("@")[0]: u for u in
             db.scalars(select(User).where(User.organisation_id == org.id))}
    hr, emp_user = users.get("hr.manager"), users.get("employee")
    if not (hr and emp_user and emp_user.employee_id):
        return False
    db.info["org_id"] = org.id

    def actor(u: User) -> Actor:
        return Actor(ActorType.USER, u.id, u.full_name, org.id)

    tz = ZoneInfo(org.timezone or "UTC")
    today = datetime.now(tz).date()
    start = today - timedelta(days=14)
    attendance.update_settings(db, actor(hr), AttendanceSettings(tracking_from=start))
    holidays = set(db.scalars(select(PublicHoliday.holiday_date).where(
        PublicHoliday.organisation_id == org.id)))
    on_leave = set()
    for req in db.scalars(select(LeaveRequest).where(
            LeaveRequest.organisation_id == org.id,
            LeaveRequest.status == LeaveRequestStatus.APPROVED,
            LeaveRequest.end_date >= start, LeaveRequest.start_date < today)):
        d = req.start_date
        while d <= req.end_date:
            on_leave.add((req.employee_id, d))
            d += timedelta(days=1)
    rng = random.Random(f"attendance-{org.slug}")
    gap_day = next(d for d in (today - timedelta(days=i) for i in range(3, 10))
                   if d.weekday() < 5 and d not in holidays
                   and (emp_user.employee_id, d) not in on_leave)
    staff = db.scalars(select(Employee).where(
        Employee.organisation_id == org.id,
        Employee.employment_status == EmploymentStatus.ACTIVE)).all()
    for e in staff:
        d = start
        while d < today:
            skip = (d.weekday() >= 5 or d in holidays or (e.id, d) in on_leave
                    or d < e.hire_date or (e.id == emp_user.employee_id and d == gap_day)
                    or rng.random() < 0.03)
            if not skip:
                t_in = datetime(d.year, d.month, d.day, 8, rng.choice([0, 15, 30, 45]), tzinfo=tz)
                t_out = t_in + timedelta(hours=8, minutes=rng.choice([0, 15, 30, 45, 60]))
                db.add(AttendanceRecord(organisation_id=org.id, employee_id=e.id, work_date=d,
                                        clock_in=t_in, clock_out=t_out,
                                        break_minutes=rng.choice([30, 45, 60]),
                                        source=AttendanceSource.CLOCK))
            d += timedelta(days=1)
    db.commit()
    g = gap_day
    attendance.request_correction(db, actor(emp_user), CorrectionCreate(
        clock_in=datetime(g.year, g.month, g.day, 9, 0, tzinfo=tz),
        clock_out=datetime(g.year, g.month, g.day, 17, 30, tzinfo=tz), break_minutes=45,
        reason="Worked at the client site all day and forgot to clock in."))
    return True


def seed_learning(db, org: Organisation) -> bool:
    """Learning fixtures: a small course catalogue with three mandatory courses, completion
    history recorded by HR (some expiring or expired, so the compliance report has gaps),
    a completion from employee@ waiting for their manager, and open assignments. Idempotent."""
    from app.models import Course
    from app.models.enums import CourseDelivery
    from app.schemas.learning import (
        AssignInput,
        CompleteInput,
        CourseCreate,
        EnrolInput,
        RecordCompletionInput,
    )
    from app.services import learning

    if db.scalar(select(Course.id).where(Course.organisation_id == org.id).limit(1)):
        return False
    users = {u.email.split("@")[0]: u for u in
             db.scalars(select(User).where(User.organisation_id == org.id))}
    hr, mgr, emp = users.get("hr.manager"), users.get("manager"), users.get("employee")
    if not (hr and mgr and emp and mgr.employee_id and emp.employee_id):
        return False
    db.info["org_id"] = org.id

    def actor(u: User) -> Actor:
        return Actor(ActorType.USER, u.id, u.full_name, org.id)

    hr_perms = frozenset({"learning.manage", "learning.participate"})
    me_perms = frozenset({"learning.participate"})
    D = CourseDelivery
    catalogue = [
        ("SEC-101", "Information security essentials", D.ONLINE, "Security", 45, 12, False,
         True, "Phishing, passwords, device security and reporting incidents."),
        ("DP-101", "Data protection basics", D.ONLINE, "Compliance", 30, 24, False, True,
         "Handling personal data lawfully, subject access requests and breach reporting."),
        ("FIRE-1", "Fire safety and evacuation", D.CLASSROOM, "Health & safety", 60, 12, True,
         True, "Fire wardens, evacuation routes and extinguisher use. Bring your badge."),
        ("LEAD-201", "Leading your first team", D.VIRTUAL, "Leadership", 240, None, False,
         False, "Four live sessions on one-to-ones, feedback and delegation."),
        ("ENG-310", "Writing good design documents", D.SELF_STUDY, "Engineering", 90, None,
         False, False, "Reading list and a practice design doc reviewed by a peer."),
        ("EXT-CLOUD", "Cloud architecture certification", D.EXTERNAL, "Engineering", None, 36,
         True, False, "An external certification. Upload proof to HR when you pass."),
    ]
    courses = {}
    for code, title, delivery, cat, mins, valid, verify, mandatory, desc in catalogue:
        courses[code] = learning.create_course(db, actor(hr), CourseCreate(
            code=code, title=title, delivery=delivery, category=cat, duration_minutes=mins,
            validity_months=valid, verification_required=verify, mandatory=mandatory,
            self_enrol=code not in ("LEAD-201",), description=desc,
            provider="External provider" if delivery == D.EXTERNAL else None))
    today = learning.today(db, org.id)
    rng = random.Random(f"learning-{org.slug}")
    staff = db.scalars(select(Employee).where(
        Employee.organisation_id == org.id,
        Employee.employment_status == EmploymentStatus.ACTIVE)).all()
    for code, share, max_age in (("SEC-101", 0.75, 420), ("DP-101", 0.6, 800)):
        for e in staff:
            if e.id in (hr.employee_id, emp.employee_id) or rng.random() > share:
                continue
            done = max(today - timedelta(days=rng.randint(20, max_age)), e.hire_date)
            if done > today:
                continue
            learning.record_completion(db, actor(hr), RecordCompletionInput(
                course_id=courses[code].id, employee_id=e.id, completed_on=done,
                note="Imported from the previous learning system"))
    # employee@: a fire-safety course from their manager, completed and awaiting
    # verification; security training assigned by HR; a self-study course under way.
    fire = learning.assign(db, actor(mgr), me_perms, AssignInput(
        course_id=courses["FIRE-1"].id, employee_ids=[emp.employee_id],
        note="Everyone on the third floor, please."))["created"][0]
    learning.complete(db, actor(emp), me_perms, fire.id, CompleteInput(
        completed_on=today - timedelta(days=1), note="Session with the building warden."))
    learning.assign(db, actor(hr), hr_perms, AssignInput(
        course_id=courses["SEC-101"].id, employee_ids=[emp.employee_id],
        due_date=today + timedelta(days=5)))
    doc = learning.enrol(db, actor(emp), courses["ENG-310"].id, EnrolInput())
    learning.start(db, actor(emp), me_perms, doc.id)
    learning.assign(db, actor(hr), hr_perms, AssignInput(
        course_id=courses["LEAD-201"].id, employee_ids=[mgr.employee_id],
        due_date=today + timedelta(days=60), note="Part of the new-manager programme."))
    return True


HANDBOOK_TEXT = """WORKING HOURS

Standard hours are 37.5 a week, Monday to Friday. Core hours are 10:00 to 16:00; agree any
other pattern with your line manager. You can work from home up to two days a week.

ANNUAL LEAVE

Full-time employees get 25 days of annual leave a year plus public holidays, pro-rated for
part-time staff and joiners. Book leave in RayHR at least two weeks ahead for more than
two days. Up to five unused days carry over into the next year and must be used by
31 March.

SICKNESS ABSENCE

Tell your line manager before 10:00 on your first day of absence. Record the absence in
RayHR when you return. A fit note from a doctor is needed after seven calendar days.

EXPENSES

Claim expenses within 30 days with a receipt. Travel is booked at standard class. Meals
while travelling are reimbursed up to 25 a day.

RAISING A CONCERN

Raise a concern with your line manager or HR. If that isn't appropriate, contact the
confidential speak-up line. Nobody is treated unfairly for raising a concern in good
faith."""

SECURITY_TEXT = """PASSWORDS

Use a password manager and a different password for every system. Turn on two-step
sign-in wherever it is offered. Never share a password, including with IT.

DEVICES

Lock your screen when you step away. Keep company data on company devices and approved
cloud storage only. Report a lost or stolen device to IT within one hour.

REPORTING INCIDENTS

Report suspected phishing, malware or data loss to security straight away, even if you
are unsure. Don't try to investigate it yourself."""

SECURITY_AI_TEXT = """

AI TOOLS

Only use AI tools that IT has approved. Never paste employee, customer or financial data
into any other AI tool."""


def seed_documents(db, org: Organisation) -> bool:
    """Documents fixtures: two letter templates, five company documents (two asking for
    acknowledgement, partly acknowledged; four in the policy library as two policies with
    two versions each), and a handful of documents on employee records,
    some with expiry dates. Every file says it is development fixture data. Idempotent."""
    from app.models import Document, DocumentAcknowledgement
    from app.models.enums import DocumentCategory as C
    from app.models.enums import DocumentVisibility as V
    from app.schemas.documents import TemplateInput
    from app.services import documents, knowledge
    from app.services.pdf import render_text_pdf

    if db.scalar(select(Document.id).where(Document.organisation_id == org.id).limit(1)):
        return False
    users = {u.email.split("@")[0]: u for u in
             db.scalars(select(User).where(User.organisation_id == org.id))}
    hr, emp = users.get("hr.manager"), users.get("employee")
    if not (hr and emp and emp.employee_id):
        return False
    db.info["org_id"] = org.id
    hr_actor = Actor(ActorType.USER, hr.id, hr.full_name, org.id)
    emp_actor = Actor(ActorType.USER, emp.id, emp.full_name, org.id)
    hr_perms = frozenset({"documents.manage", "documents.access"})
    note = "\n\n[Development fixture: sample text, not a real document.]"

    def pdf(title: str, body: str) -> bytes:
        return render_text_pdf(title, body + note)

    confirmation = documents.save_template(db, hr_actor, TemplateInput(
        name="Employment confirmation letter", category=C.LETTER,
        description="Confirms employment for banks, landlords and visa applications.",
        body="{{today}}\n\nTo whom it may concern,\n\nThis letter confirms that "
             "{{employee.full_name}} has been employed by {{organisation.name}} since "
             "{{employee.hire_date}} as {{employee.job_title}} on a {{employee.employment_type}} "
             "basis.\n\nPlease contact the HR team if you need anything further.\n\n"
             "Yours faithfully,\n\nHR team\n{{organisation.name}}"))
    documents.save_template(db, hr_actor, TemplateInput(
        name="Probation confirmation", category=C.LETTER,
        description="Sent when a new joiner passes probation.",
        body="{{today}}\n\nDear {{employee.first_name}},\n\nWe are pleased to confirm that "
             "you have completed your probationary period as {{employee.job_title}} in "
             "{{employee.department}}. {{manager.full_name}} will continue as your line "
             "manager.\n\nCongratulations,\n\nHR team"))

    today = documents.today(db, org.id)
    # The policy library keeps versions: last year's handbook, replaced on 1 January.
    old_handbook = documents.upload(
        db, hr_actor, hr_perms, filename=f"employee-handbook-{today.year - 1}.pdf",
        employee_id=None, data=pdf(f"Employee handbook {today.year - 1}", HANDBOOK_TEXT
                                   .replace("25 days of annual leave", "23 days of annual leave")
                                   .replace("up to two days a week", "up to one day a week")),
        title=f"Employee handbook {today.year - 1}", category=C.POLICY, visibility=V.COMPANY,
        requires_ack=False)
    handbook = documents.upload(
        db, hr_actor, hr_perms, filename=f"employee-handbook-{today.year}.pdf", employee_id=None,
        data=pdf(f"Employee handbook {today.year}", HANDBOOK_TEXT),
        title=f"Employee handbook {today.year}", category=C.POLICY, visibility=V.COMPANY,
        requires_ack=True)
    security = documents.upload(
        db, hr_actor, hr_perms, filename="information-security-policy.pdf", employee_id=None,
        data=pdf("Information security policy", SECURITY_TEXT),
        title="Information security policy", category=C.POLICY, visibility=V.COMPANY,
        requires_ack=True)
    next_security = documents.upload(
        db, hr_actor, hr_perms, filename=f"information-security-policy-{today.year + 1}.pdf",
        employee_id=None, data=pdf(f"Information security policy from {today.year + 1}",
                                   SECURITY_TEXT.replace("within one hour", "within 30 minutes")
                                   + SECURITY_AI_TEXT),
        title=f"Information security policy from {today.year + 1}", category=C.POLICY,
        visibility=V.COMPANY, requires_ack=False)
    # All go in the policy library; the worker reads them on its next pass. The handbook
    # has an earlier version and the security policy a new version taking effect next year.
    old = knowledge.add_source(db, hr_actor, document_id=old_handbook.id, effective_from=None,
                               policy_name="Employee handbook")
    knowledge.add_source(db, hr_actor, document_id=handbook.id, policy_id=old.policy_id,
                         effective_from=date(today.year, 1, 1))
    sec = knowledge.add_source(db, hr_actor, document_id=security.id, effective_from=None)
    knowledge.add_source(db, hr_actor, document_id=next_security.id, policy_id=sec.policy_id,
                         effective_from=date(today.year + 1, 1, 1))
    documents.upload(
        db, hr_actor, hr_perms, filename="holidays.txt", employee_id=None,
        data=f"Public holidays {today.year + 1}\n(Development fixture)\n".encode(),
        title=f"Public holiday calendar {today.year + 1}", category=C.OTHER,
        visibility=V.COMPANY)

    # Acknowledgements from roughly two thirds of current staff for the handbook.
    rng = random.Random(f"documents-{org.slug}")
    staff = db.scalars(select(Employee).where(
        Employee.organisation_id == org.id,
        Employee.employment_status == EmploymentStatus.ACTIVE)).all()
    for e in staff:
        if e.id != emp.employee_id and rng.random() < 0.65:
            db.add(DocumentAcknowledgement(
                organisation_id=org.id, document_id=handbook.id, employee_id=e.id,
                acknowledged_at=datetime.now(UTC) - timedelta(days=rng.randint(1, 40))))
    db.commit()

    # employee@'s record.
    me = emp.employee_id
    documents.upload(db, hr_actor, hr_perms, filename="employment-contract.pdf",
                     employee_id=me, data=pdf("Employment contract", "Terms of employment."),
                     title="Employment contract", category=C.CONTRACT, visibility=V.PRIVATE)
    documents.upload(db, hr_actor, hr_perms, filename="right-to-work.pdf", employee_id=me,
                     data=pdf("Right to work check", "Document checked and copied by HR."),
                     title="Right to work check", category=C.IDENTITY, visibility=V.PRIVATE,
                     expires_on=today + timedelta(days=45))
    documents.generate(db, hr_actor, confirmation.id, employee_id=me, title=None,
                       visibility=V.PRIVATE, requires_ack=False)
    documents.upload(db, emp_actor, frozenset({"documents.access"}),
                     filename="aws-certificate.pdf", employee_id=me,
                     data=pdf("Cloud certification", "Certificate of achievement."),
                     title="Cloud certification", category=C.QUALIFICATION,
                     visibility=V.SHARED, expires_on=today + timedelta(days=700))
    # Identity checks on a few other records, some expiring soon.
    for e in rng.sample(list(staff), k=min(6, len(staff))):
        if e.id == me:
            continue
        documents.upload(db, hr_actor, hr_perms, filename="right-to-work.pdf", employee_id=e.id,
                         data=pdf("Right to work check", f"Checked for {e.full_name}."),
                         title="Right to work check", category=C.IDENTITY, visibility=V.PRIVATE,
                         expires_on=today + timedelta(days=rng.choice([20, 50, 200, 400])))
    return True


def seed_automation(db, org: Organisation) -> bool:
    """Automation fixtures: the Studio's starter workflows, most switched on. No run
    history is invented: runs appear when the worker processes real events. Idempotent."""
    from app.automation.catalogue import TEMPLATES
    from app.models import Workflow
    from app.schemas.automation import WorkflowInput
    from app.services import automation

    if db.scalar(select(Workflow.id).where(Workflow.organisation_id == org.id).limit(1)):
        return False
    hr = db.scalar(select(User).where(User.organisation_id == org.id,
                                      User.email.startswith("hr.manager@")))
    if not hr:
        return False
    db.info["org_id"] = org.id
    actor = Actor(ActorType.USER, hr.id, hr.full_name, org.id)
    switched_off = {"Leaver checklist"}
    for t in TEMPLATES:
        data = WorkflowInput.model_validate(
            t | {"description": t["description"] + " (Development fixture.)"})
        wf = automation.create_workflow(db, actor, data)
        if t["name"] not in switched_off:
            automation.set_active(db, actor, wf.id, True)
    return True


def seed_custom_reports(db, org: Organisation) -> bool:
    """Two custom reports the HR manager shares, built on the standard leave balances and
    employee list reports. Idempotent."""
    from app.models import CustomReport
    from app.schemas.reports import CustomReportInput
    from app.services import reports

    if db.scalar(select(CustomReport.id).where(CustomReport.organisation_id == org.id)
                 .limit(1)):
        return False
    hr = db.scalar(select(User).where(User.organisation_id == org.id,
                                      User.email.startswith("hr.manager@")))
    if not hr:
        return False
    db.info["org_id"] = org.id
    actor = Actor(ActorType.USER, hr.id, hr.full_name, org.id)
    permissions = frozenset(hr.permission_codes)
    for body in (
        {"name": "Annual leave still to take",
         "description": "People with 10 or more days of annual leave left this year, most "
                        "first. (Development fixture.)",
         "report_key": "leave_balances", "shared": True,
         "spec": {"columns": ["employee", "department", "available", "pending"],
                  "filters": [{"column": "leave_type", "op": "is", "value": ["Annual leave"]},
                              {"column": "available", "op": "ge", "value": 10}],
                  "sort": [{"column": "available", "descending": True}]}},
        {"name": "People per department",
         "description": "How many people each department has now, largest first. "
                        "(Development fixture.)",
         "report_key": "employees", "shared": True,
         "spec": {"group_by": [{"column": "department"}],
                  "sort": [{"column": "rows", "descending": True}]}},
    ):
        reports.create_custom(db, actor, permissions, CustomReportInput.model_validate(body))
    return True


def main() -> None:
    if get_settings().is_production:
        sys.exit("Refusing to load development fixtures in production.")
    with system_session() as db:
        existing = db.scalar(select(Organisation).where(Organisation.slug == "northwind"))
        if existing:
            added = False
            for org in db.scalars(select(Organisation).where(
                    Organisation.slug.in_(["northwind", "contoso"]))).all():
                added = seed_people_and_leave(db, org) or added
                added = seed_leave_history(db, org) or added
                added = seed_recruitment(db, org) or added
                added = seed_performance(db, org) or added
                added = seed_attendance(db, org) or added
                added = seed_learning(db, org) or added
                added = seed_documents(db, org) or added
                added = seed_automation(db, org) or added
                added = seed_custom_reports(db, org) or added
            print("Added missing fixtures to the existing development data." if added
                  else "Fixtures already present; nothing to do.")
            return
        rng = random.Random(20261210)
        _seed_org(db, name="Northwind People Co. (Dev Fixture)", slug="northwind", size=62,
                  rng=rng, email_domain="northwind.test", with_users=True)
        _seed_org(db, name="Contoso Tenant B (Dev Fixture)", slug="contoso", size=14, rng=rng,
                  email_domain="contoso.test", with_users=False)
        # A single user in tenant B so isolation can be checked by hand.
        contoso = db.scalar(select(Organisation).where(Organisation.slug == "contoso"))
        admin_role = db.scalar(select(Role).where(Role.organisation_id == contoso.id,
                                                  Role.key == "org_admin"))
        db.add(User(organisation_id=contoso.id, email="admin@contoso.test",
                    full_name="Cora Contoso-Admin",
                    password_hash=hash_password(os.environ.get("RAYHR_SEED_PASSWORD",
                                                               DEFAULT_PASSWORD)),
                    roles=[admin_role]))
        db.commit()
        for org in db.scalars(select(Organisation).where(
                Organisation.slug.in_(["northwind", "contoso"]))).all():
            seed_people_and_leave(db, org)
            seed_leave_history(db, org)
            seed_recruitment(db, org)
            seed_performance(db, org)
            seed_attendance(db, org)
            seed_learning(db, org)
            seed_documents(db, org)
            seed_automation(db, org)
            seed_custom_reports(db, org)
    pw = "$RAYHR_SEED_PASSWORD" if "RAYHR_SEED_PASSWORD" in os.environ else DEFAULT_PASSWORD
    print("Development fixtures loaded.")
    print("Sign in as admin@northwind.test, hr.manager@, hr.officer@, manager@ or employee@"
          f" (password: {pw}); tenant B: admin@contoso.test")


if __name__ == "__main__":
    main()
