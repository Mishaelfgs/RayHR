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
from datetime import date, timedelta

from sqlalchemy import select

from app.approvals.service import create_approval
from app.core.config import get_settings
from app.core.security import hash_password
from app.database.session import system_session
from app.models import Department, Employee, Organisation, Position, Role, User
from app.models.enums import ActorType, EmploymentStatus, EmploymentType, RiskLevel
from app.services import audit, notifications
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


def main() -> None:
    if get_settings().is_production:
        sys.exit("Refusing to load development fixtures in production.")
    with system_session() as db:
        if db.scalar(select(Organisation).where(Organisation.slug == "northwind")):
            print("Fixtures already present; nothing to do.")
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
    pw = "$RAYHR_SEED_PASSWORD" if "RAYHR_SEED_PASSWORD" in os.environ else DEFAULT_PASSWORD
    print("Development fixtures loaded.")
    print("Sign in as admin@northwind.test, hr.manager@, hr.officer@, manager@ or employee@"
          f" (password: {pw}); tenant B: admin@contoso.test")


if __name__ == "__main__":
    main()
