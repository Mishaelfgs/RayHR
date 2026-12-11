"""Email delivery against a real SMTP server (aiosmtpd) on localhost."""

import socket
from datetime import date, timedelta
from email import message_from_bytes
from email.policy import default as default_policy

import pytest
from aiosmtpd.controller import Controller
from sqlalchemy import select

from app.automation import engine
from app.core.config import get_settings
from app.database.session import system_session
from app.models import AuditEvent, EmailMessage, Employee, User
from app.models.enums import EmailStatus
from app.services import email as email_service

SETTINGS = ("email_backend", "smtp_host", "smtp_port", "smtp_security", "smtp_username",
            "smtp_password", "email_from", "app_url", "smtp_timeout_seconds")


class Inbox:
    def __init__(self) -> None:
        self.messages = []
        self.reject: set[str] = set()

    async def handle_RCPT(self, server, session, envelope, address, rcpt_options):  # noqa: N802
        if address in self.reject:
            return "550 5.1.1 Mailbox unavailable"
        envelope.rcpt_tos.append(address)
        return "250 OK"

    async def handle_DATA(self, server, session, envelope):  # noqa: N802
        self.messages.append(message_from_bytes(envelope.content, policy=default_policy))
        return "250 Message accepted"

    def to(self, address):
        return [m for m in self.messages if m["To"] == address]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def mail_settings():
    s = get_settings()
    saved = {k: getattr(s, k) for k in SETTINGS}
    yield s
    for k, v in saved.items():
        setattr(s, k, v)


@pytest.fixture
def smtp(mail_settings):
    inbox = Inbox()
    port = _free_port()
    controller = Controller(inbox, hostname="127.0.0.1", port=port)
    controller.start()
    mail_settings.email_backend = "smtp"
    mail_settings.smtp_host = "127.0.0.1"
    mail_settings.smtp_port = port
    mail_settings.smtp_security = "none"
    mail_settings.smtp_username = None
    mail_settings.email_from = "RayHR <hr-notifications@rayhr.test>"
    mail_settings.app_url = "https://hr.example.test/"
    mail_settings.smtp_timeout_seconds = 5
    yield inbox
    controller.stop()


@pytest.fixture
def org(make_tenant, login):
    """manager = employees[0] (line_manager user); employee = employees[1] (employee user)."""
    t = make_tenant(n_employees=2)
    with system_session() as db:
        db.get(Employee, t.employees[1].id).manager_id = t.employees[0].id
        db.get(User, t.users["line_manager"].id).employee_id = t.employees[0].id
        db.get(User, t.users["employee"].id).employee_id = t.employees[1].id
        db.commit()
    hr = login(t.users["hr_manager"])
    t.annual = hr.post("/api/v1/leave/types", json={
        "code": "AL", "name": "Annual leave", "annual_entitlement_days": 20}).json()
    return t


def emails_for(user):
    with system_session() as db:
        return list(db.scalars(select(EmailMessage).where(EmailMessage.user_id == user.id)
                               .order_by(EmailMessage.created_at)))


def request_leave(client, org):
    d = date.today() + timedelta(weeks=3)
    d += timedelta(days=(7 - d.weekday()) % 7)
    r = client.post("/api/v1/leave/requests", json={
        "leave_type_id": org.annual["id"], "start_date": d.isoformat(),
        "end_date": (d + timedelta(days=1)).isoformat(), "reason": "Private medical reason"})
    assert r.status_code == 201, r.text
    return r.json()


def test_approval_emails_are_delivered(smtp, org, login):
    emp = login(org.users["employee"])
    req = request_leave(emp, org)
    [queued] = emails_for(org.users["line_manager"])
    assert queued.status == EmailStatus.QUEUED and queued.category == "approval"
    assert email_service.deliver_due() >= 1

    manager_email = org.users["line_manager"].email
    [m] = smtp.to(manager_email)
    assert m["Subject"].startswith("Approval needed: Annual leave")
    assert m["From"] == "RayHR <hr-notifications@rayhr.test>"
    assert m["Message-ID"] and m["Auto-Submitted"] == "auto-generated"
    body = m.get_content()
    assert "https://hr.example.test/command-centre#approvals" in body
    assert f"Sent by RayHR for {org.org.name}" in body
    assert "https://hr.example.test/settings" in body
    assert "Private medical reason" not in body  # the leave reason stays in RayHR
    [sent] = emails_for(org.users["line_manager"])
    assert sent.status == EmailStatus.SENT and sent.sent_at and sent.attempts == 1

    mgr = login(org.users["line_manager"])
    assert mgr.post(f"/api/v1/approvals/{req['approval_id']}/decision",
                    json={"decision": "approve"}).status_code == 200
    engine.tick()  # the worker tick also sends emails
    [decided] = smtp.to(org.users["employee"].email)
    assert decided["Subject"].startswith("Approved: Annual leave")


def test_preference_is_respected(smtp, org, login):
    c = login(org.users["line_manager"])
    me = c.put("/api/v1/auth/me/preferences", json={"email_notifications": False})
    assert me.status_code == 200 and me.json()["email_notifications"] is False
    assert c.get("/api/v1/auth/me").json()["email_notifications"] is False
    request_leave(login(org.users["employee"]), org)
    assert emails_for(org.users["line_manager"]) == []  # in-app notification only
    with system_session() as db:
        assert db.scalar(select(AuditEvent).where(
            AuditEvent.action == "user.preferences_updated",
            AuditEvent.organisation_id == org.org.id))


def test_not_configured_is_recorded_as_skipped(mail_settings, org, login):
    mail_settings.smtp_host = None
    mail_settings.email_backend = "smtp"
    request_leave(login(org.users["employee"]), org)
    [msg] = emails_for(org.users["line_manager"])
    assert msg.status == EmailStatus.SKIPPED and "isn't configured" in msg.last_error
    hr = login(org.users["hr_manager"])
    assert hr.get("/api/v1/email/status").json()["mode"] == "not_configured"
    assert hr.post("/api/v1/email/test").status_code == 422
    assert hr.post(f"/api/v1/email/messages/{msg.id}/retry").status_code == 422


def test_log_backend_does_not_send(mail_settings, org, login):
    mail_settings.email_backend = "log"
    request_leave(login(org.users["employee"]), org)
    email_service.deliver_due()
    [msg] = emails_for(org.users["line_manager"])
    assert msg.status == EmailStatus.LOGGED and msg.sent_at


def test_unreachable_server_retries_then_fails(mail_settings, org, login):
    mail_settings.email_backend = "smtp"
    mail_settings.smtp_host = "127.0.0.1"
    mail_settings.smtp_port = _free_port()  # nothing listens here
    mail_settings.smtp_security = "none"
    mail_settings.email_from = "hr@rayhr.test"
    request_leave(login(org.users["employee"]), org)
    [msg] = emails_for(org.users["line_manager"])
    now = email_service.now_utc()
    for attempt in range(1, email_service.MAX_ATTEMPTS + 1):
        email_service.deliver_due(now)
        [msg] = emails_for(org.users["line_manager"])
        assert msg.attempts == attempt
        assert "Could not reach the mail server" in msg.last_error
        if attempt < email_service.MAX_ATTEMPTS:
            assert msg.status == EmailStatus.QUEUED and msg.next_attempt_at > now
            now = msg.next_attempt_at + timedelta(seconds=1)
    assert msg.status == EmailStatus.FAILED and msg.next_attempt_at is None

    hr = login(org.users["hr_manager"])
    assert hr.get("/api/v1/automation/summary").json()["emails_failed_7d"] == 1
    page = hr.get("/api/v1/email/messages", params={"status": "failed"}).json()
    assert [m["id"] for m in page["items"]] == [str(msg.id)]
    assert "body_text" not in page["items"][0]
    officer = login(org.users["hr_officer"])
    assert officer.get("/api/v1/email/messages").status_code == 200  # read-only
    assert officer.post(f"/api/v1/email/messages/{msg.id}/retry").status_code == 403
    hr = login(org.users["hr_manager"])
    r = hr.post(f"/api/v1/email/messages/{msg.id}/retry")
    assert r.status_code == 200 and r.json()["status"] == "queued" and r.json()["attempts"] == 0
    assert hr.post(f"/api/v1/email/messages/{msg.id}/retry").status_code == 422  # not failed


def test_permanent_rejection_fails_immediately(smtp, org, login):
    smtp.reject.add(org.users["line_manager"].email)
    request_leave(login(org.users["employee"]), org)
    email_service.deliver_due()
    [msg] = emails_for(org.users["line_manager"])
    assert msg.status == EmailStatus.FAILED and msg.attempts == 1
    assert "550" in msg.last_error


def test_workflow_notify_step_can_email(smtp, org, login):
    hr = login(org.users["hr_manager"])
    w = hr.post("/api/v1/automation/workflows", json={
        "name": "Mail HR", "trigger_type": "manual", "steps": [
            {"type": "notify", "recipients": [{"kind": "role", "role": "hr_officer"}],
             "title": "Hello from {{organisation.name}}", "body": "Line one", "email": True},
            {"type": "notify", "recipients": [{"kind": "role", "role": "org_admin"}],
             "title": "In-app only"},
        ]}).json()
    assert w["steps"][0]["email"] is True and w["steps"][1]["email"] is False
    hr.post(f"/api/v1/automation/workflows/{w['id']}/activate")
    assert hr.post(f"/api/v1/automation/workflows/{w['id']}/run", json={}).status_code == 201
    engine.tick()
    [m] = smtp.to(org.users["hr_officer"].email)
    assert m["Subject"] == f"Hello from {org.org.name}" and "Line one" in m.get_content()
    assert smtp.to(org.users["org_admin"].email) == []


def test_test_email_and_permissions(smtp, org, login):
    emp = login(org.users["employee"])
    assert emp.get("/api/v1/email/status").json()["mode"] == "smtp"
    assert emp.post("/api/v1/email/test").status_code == 403
    assert emp.get("/api/v1/email/messages").status_code == 403
    admin = login(org.users["org_admin"])
    # A test email goes out even with email notifications switched off: it was asked for.
    admin.put("/api/v1/auth/me/preferences", json={"email_notifications": False})
    r = admin.post("/api/v1/email/test")
    assert r.status_code == 202 and r.json()["to_address"] == org.users["org_admin"].email
    email_service.deliver_due()
    [m] = smtp.to(org.users["org_admin"].email)
    assert m["Subject"] == "RayHR test email"


def test_header_injection_is_stripped(smtp, org):
    with system_session() as db:
        user = db.get(User, org.users["hr_manager"].id)
        msg = email_service.enqueue(
            db, organisation_id=org.org.id, user=user, category="workflow",
            title="Hi\r\nBcc: victim@example.com\nX-Evil: 1", body="Body")
        db.commit()
        msg_id = msg.id
    email_service.deliver_due()
    [m] = smtp.to(org.users["hr_manager"].email)
    assert m["Bcc"] is None and m["X-Evil"] is None
    assert m["Subject"] == "Hi Bcc: victim@example.com X-Evil: 1"
    with system_session() as db:
        assert db.get(EmailMessage, msg_id).status == EmailStatus.SENT


def test_email_log_is_tenant_isolated(smtp, org, make_tenant, login):
    request_leave(login(org.users["employee"]), org)
    other = make_tenant(n_employees=1)
    hr = login(other.users["hr_manager"])
    assert hr.get("/api/v1/email/messages").json()["total"] == 0
    [msg] = emails_for(org.users["line_manager"])
    assert hr.post(f"/api/v1/email/messages/{msg.id}/retry").status_code == 404
