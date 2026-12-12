"""Operator commands: preflight check, migrations, first organisation, recovery links."""

import json
import tomllib
import uuid
from pathlib import Path

import pytest
from alembic import command
from pydantic import SecretStr
from sqlalchemy import create_engine, select, text

from app import __version__, manage
from app.core.config import Settings
from app.core.errors import BusinessRuleError, ConflictError, NotFoundError
from app.database.session import system_session
from app.models import AccountToken, AuditEvent, Organisation, Role, User
from app.models.enums import AccountTokenPurpose, ActorType
from tests.conftest import TEST_DB


def _settings(**kw) -> Settings:
    return Settings(**({"environment": "test", "database_url": TEST_DB} | kw))


def _levels(report: manage.Report) -> dict[str, str]:
    return {message: level for level, message in report.lines}


def test_check_passes_against_the_migrated_test_database():
    report = manage.check(_settings())
    assert not report.failed, report.lines
    lines = _levels(report)
    assert lines["Row-level security applies to the database role"] == "ok"
    assert any(m.startswith("Schema is current") and lv == "ok" for m, lv in lines.items())
    assert any(m.startswith("Database reachable") for m in lines)


def test_check_reports_every_unsafe_production_setting_at_once():
    report = manage.check(_settings(environment="production", app_url="http://hr.example.com"))
    assert report.failed
    failures = [m for lv, m in report.lines if lv == "FAIL"]
    assert any("RAYHR_JWT_SECRET" in m for m in failures)
    assert any("RAYHR_AUTH_COOKIE_SECURE" in m for m in failures)
    assert any("https://" in m for m in failures)
    # It still checks the rest instead of stopping at the settings.
    assert any(m.startswith("Database reachable") for _, m in report.lines)


def test_check_fails_when_the_database_is_unreachable():
    report = manage.check(_settings(
        database_url="postgresql+psycopg://rayhr:rayhr@127.0.0.1:1/nowhere"))
    assert report.failed
    assert any(lv == "FAIL" and m.startswith("Database unreachable") for lv, m in report.lines)


def test_check_flags_a_bad_secrets_key_and_an_incomplete_ai_provider():
    report = manage.check(_settings(secrets_key=SecretStr("not-a-key"),
                                    RAYHR_AI_API_KEY=SecretStr("k"),
                                    ai_base_url="https://llm.example.com/v1"))
    failures = [m for lv, m in report.lines if lv == "FAIL"]
    assert "RAYHR_SECRETS_KEY isn't a valid Fernet key" in failures
    assert any("RAYHR_AI_MODEL" in m for m in failures)


def _slug() -> str:
    return f"acme-{uuid.uuid4().hex[:8]}"


def test_create_organisation_invites_its_first_administrator():
    slug = _slug()
    org, user, link = manage.create_organisation(
        name=" Acme Ltd ", slug=slug.upper(), admin_email=f"Ada@{slug}.example",
        admin_name="Ada Lovelace", country_code="gb", timezone="Europe/London")
    assert (org.name, org.slug, org.country_code, org.timezone) == \
        ("Acme Ltd", slug, "GB", "Europe/London")
    assert "/set-password#token=" in link.url
    assert link.token is not None and link.token.purpose == AccountTokenPurpose.INVITE
    with system_session() as db:
        roles = set(db.scalars(select(Role.key).where(Role.organisation_id == org.id)))
        assert {"org_admin", "hr_manager", "employee"} <= roles
        admin = db.get(User, user.id)
        assert admin.email == f"ada@{slug}.example" and admin.password_hash is None
        assert [r.key for r in admin.roles] == ["org_admin"]
        events = db.scalars(select(AuditEvent).where(AuditEvent.organisation_id == org.id)
                            .order_by(AuditEvent.occurred_at)).all()
    assert [e.action for e in events] == ["organisation.created", "user.invited"]
    assert all(e.actor_type == ActorType.SYSTEM and e.actor_label == manage.OPERATOR
               for e in events)


def test_create_organisation_keeps_nothing_when_the_invitation_fails():
    slug = _slug()
    manage.create_organisation(name="First", slug=slug, admin_email=f"a@{slug}.example",
                               admin_name="A")
    with pytest.raises(ConflictError, match="slug"):
        manage.create_organisation(name="Again", slug=slug, admin_email=f"b@{slug}.example",
                                   admin_name="B")
    other = _slug()
    with pytest.raises(ConflictError, match="already has a RayHR account"):
        manage.create_organisation(name="Clash", slug=other, admin_email=f"a@{slug}.example",
                                   admin_name="A")
    with system_session() as db:
        assert db.scalar(select(Organisation).where(Organisation.slug == other)) is None


@pytest.mark.parametrize("kw, message", [
    ({"slug": "-bad-"}, "slug"),
    ({"slug": "has space"}, "slug"),
    ({"name": "  "}, "name"),
    ({"country_code": "GBR"}, "country code"),
    ({"timezone": "Mars/Olympus"}, "time zone"),
    ({"admin_email": "not-an-email"}, "valid email"),
])
def test_create_organisation_validates_its_input(kw, message):
    args = dict(name="Acme", slug=_slug(), admin_email="x@example.com", admin_name="X") | kw
    with pytest.raises(BusinessRuleError, match=message):
        manage.create_organisation(**args)


def test_issue_link_gives_an_invitation_then_a_reset(make_tenant):
    slug = _slug()
    _, user, first = manage.create_organisation(
        name="Links", slug=slug, admin_email=f"ada@{slug}.example", admin_name="Ada")
    again, second = manage.issue_link(email=f"ADA@{slug}.example")
    assert again.id == user.id and second.token.purpose == AccountTokenPurpose.INVITE
    with system_session() as db:  # the earlier link stops working
        assert db.get(AccountToken, first.token.id).revoked_at is not None

    tenant = make_tenant(n_employees=0)  # an account that already has a password
    admin = tenant.users["org_admin"]
    _, reset = manage.issue_link(email=admin.email)
    assert reset.token.purpose == AccountTokenPurpose.RESET
    with system_session() as db:
        actions = db.scalars(select(AuditEvent.action).where(
            AuditEvent.organisation_id == tenant.org.id,
            AuditEvent.actor_label == manage.OPERATOR)).all()
    assert actions == ["user.reset_link_issued"]

    with pytest.raises(NotFoundError):
        manage.issue_link(email="nobody@nowhere.example")


def test_command_line(capsys):
    slug = _slug()
    code = manage.main(["create-organisation", "--name", "CLI Ltd", "--slug", slug,
                        "--admin-email", f"ops@{slug}.example", "--admin-name", "Ops"])
    out = capsys.readouterr().out
    assert code == 0
    assert f"Created CLI Ltd ({slug})" in out and "/set-password#token=" in out

    assert manage.main(["create-organisation", "--name", "CLI Ltd", "--slug", slug,
                        "--admin-email", f"x@{slug}.example", "--admin-name", "X"]) == 1
    assert "already exists" in capsys.readouterr().err

    assert manage.main(["issue-link", "--email", f"ops@{slug}.example"]) == 0
    assert "Invitation link for" in capsys.readouterr().out

    assert manage.main(["check"]) == 0
    assert "Preflight passed." in capsys.readouterr().out


def test_commands_refuse_unsafe_production_settings(monkeypatch, capsys):
    monkeypatch.setenv("RAYHR_ENVIRONMENT", "production")
    assert manage.main(["issue-link", "--email", "x@example.com"]) == 1
    assert "RAYHR_JWT_SECRET" in capsys.readouterr().err


def test_versions_agree():
    root = Path(__file__).resolve().parents[2]
    backend = tomllib.loads((root / "backend/pyproject.toml").read_text())["project"]["version"]
    frontend = json.loads((root / "frontend/package.json").read_text())["version"]
    assert __version__ == backend == frontend


def test_migrate_upgrades_but_leaves_a_newer_schema_alone(monkeypatch, capsys):
    # The real upgrade runs in CI's deployment job; here, what migrate decides to do.
    calls = []
    monkeypatch.setattr(command, "upgrade", lambda cfg, rev: calls.append(rev))
    assert manage.migrate(_settings()) == "current"
    assert calls == ["head"]

    engine = create_engine(TEST_DB)
    with engine.begin() as conn:  # as if a newer release had migrated, then rolled back
        conn.execute(text("INSERT INTO alembic_version VALUES ('9999_from_the_future')"))
    try:
        assert manage.migrate(_settings()) == "ahead"
        assert calls == ["head"]
        assert "newer release" in capsys.readouterr().out
    finally:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM alembic_version "
                              "WHERE version_num = '9999_from_the_future'"))
        engine.dispose()
