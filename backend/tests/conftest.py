"""Test harness: a dedicated Postgres database migrated from scratch once per session.

Set RAYHR_TEST_DATABASE_URL to point elsewhere (default: local rayhr_test database).
RLS is only meaningful when the database role is NOT a superuser — the default `rayhr`
role used in development and CI is not.
"""

import os
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date

TEST_DB = os.environ.get("RAYHR_TEST_DATABASE_URL",
                         "postgresql+psycopg://rayhr:rayhr@localhost:5432/rayhr_test")
os.environ["RAYHR_DATABASE_URL"] = TEST_DB
os.environ["RAYHR_ENVIRONMENT"] = "test"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, select, text  # noqa: E402

from app.api.deps import api_limiter  # noqa: E402
from app.api.v1.auth import account_limiter, login_limiter, password_limiter  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.database.session import system_session  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Department, Employee, Organisation, Role, User  # noqa: E402
from app.models.enums import EmploymentStatus, EmploymentType  # noqa: E402
from app.services.organisations import provision_organisation  # noqa: E402

PASSWORD = "Correct-Horse-9"
_PW_HASH = hash_password(PASSWORD)
BACKEND_DIR = os.path.dirname(os.path.dirname(__file__))


# Empties the test database of everything the test role owns, and keeps extensions
# (pgvector), which belong to a superuser and couldn't be created again by this role.
RESET_SQL = """
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT c.oid::regclass::text AS name,
                  CASE c.relkind WHEN 'v' THEN 'VIEW' WHEN 'S' THEN 'SEQUENCE'
                    ELSE 'TABLE' END AS kind
           FROM pg_class c
           WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p', 'v', 'S')
             AND pg_get_userbyid(c.relowner) = current_user
             AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_class'::regclass
                               AND d.objid = c.oid AND d.deptype = 'e')
           ORDER BY c.relkind = 'S'
  LOOP
    EXECUTE format('DROP %s IF EXISTS %s CASCADE', r.kind, r.name);
  END LOOP;
  FOR r IN SELECT p.oid::regprocedure::text AS name FROM pg_proc p
           WHERE p.pronamespace = 'public'::regnamespace
             AND pg_get_userbyid(p.proowner) = current_user
             AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass
                               AND d.objid = p.oid AND d.deptype = 'e')
  LOOP
    EXECUTE format('DROP ROUTINE IF EXISTS %s CASCADE', r.name);
  END LOOP;
END $$;
"""


@pytest.fixture(scope="session", autouse=True)
def _migrated_database() -> Iterator[None]:
    engine = create_engine(TEST_DB)
    with engine.begin() as conn:
        conn.execute(text("SET client_min_messages = warning"))
        conn.execute(text(RESET_SQL))
        if not conn.scalar(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")):
            pytest.exit("The test database needs pgvector. As a PostgreSQL superuser, run "
                        "CREATE EXTENSION vector; in it (and in the restore-test database).",
                        returncode=2)
    engine.dispose()
    cfg = Config(os.path.join(BACKEND_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BACKEND_DIR, "migrations"))
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> None:
    for limiter in (login_limiter, account_limiter, password_limiter, api_limiter):
        limiter.reset()


@dataclass
class Tenant:
    org: Organisation
    users: dict[str, User]  # role key -> user
    department: Department
    employees: list[Employee]


@pytest.fixture
def make_tenant() -> Callable[..., Tenant]:
    def factory(n_employees: int = 3) -> Tenant:
        suffix = uuid.uuid4().hex[:8]
        with system_session() as db:
            org = provision_organisation(db, name=f"Org {suffix}", slug=f"org-{suffix}")
            roles = {r.key: r for r in db.scalars(select(Role)
                                                   .where(Role.organisation_id == org.id))}
            users = {}
            for key in roles:
                u = User(organisation_id=org.id, email=f"{key}-{suffix}@example.com",
                         full_name=f"{key} {suffix}", password_hash=_PW_HASH,
                         roles=[roles[key]])
                db.add(u)
                users[key] = u
            dept = Department(organisation_id=org.id, name="Engineering", code="ENG")
            db.add(dept)
            db.flush()
            emps = []
            for i in range(n_employees):
                e = Employee(
                    organisation_id=org.id, employee_number=f"E{i:03d}", first_name=f"First{i}",
                    last_name=f"Last{i}", work_email=f"e{i}-{suffix}@example.com",
                    job_title="Engineer", department_id=dept.id,
                    employment_status=EmploymentStatus.ACTIVE,
                    employment_type=EmploymentType.FULL_TIME,
                    hire_date=date(2024, 1, 15),
                    personal_email=f"private{i}@example.com", phone="+44 1",
                    date_of_birth=date(1990, 5, 1),
                )
                db.add(e)
                emps.append(e)
            db.commit()
            return Tenant(org=org, users=users, department=dept, employees=emps)

    return factory


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:
        c.headers["X-Requested-With"] = "RayHR"
        yield c


@pytest.fixture
def login(client: TestClient) -> Callable[[User], TestClient]:
    def do_login(user: User) -> TestClient:
        client.cookies.clear()
        r = client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        return client

    return do_login
