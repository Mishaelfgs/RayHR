"""Email delivery: an outbox the worker drains over SMTP.

A notification marked for email is rendered into an `EmailMessage` row in the same
transaction as the business change, so an email is queued only if the change commits.
The worker claims due messages with a lease, sends them outside any transaction, and
records the outcome. Delivery is at-least-once: if the worker dies after the SMTP server
accepted a message but before the outcome is saved, the message is sent again when the
lease expires.

Nothing here decides *whether* something happens in HR terms; it only carries
notifications that business logic already created.
"""

import logging
import re
import smtplib
import ssl
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage as MimeMessage
from email.utils import formatdate, make_msgid, parseaddr

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import BusinessRuleError, NotFoundError
from app.database.session import system_session
from app.models import EmailMessage, Organisation, User
from app.models.enums import EmailStatus
from app.services import audit
from app.services.audit import Actor

log = logging.getLogger("rayhr.email")

MAX_ATTEMPTS = 5
BACKOFF = [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15),
           timedelta(minutes=60)]
LEASE = timedelta(minutes=5)
NOT_CONFIGURED = ("Email delivery isn't configured. Set RAYHR_SMTP_HOST and "
                  "RAYHR_EMAIL_FROM for the worker.")


def now_utc() -> datetime:
    return datetime.now(UTC)


_LINE_BREAKS = re.compile(r"[\r\n\t\f\v  ]+")


def clean_header(value: str, limit: int = 250) -> str:
    """Header values never carry line breaks (no header injection)."""
    return re.sub(r" {2,}", " ", _LINE_BREAKS.sub(" ", value)).strip()[:limit]


def absolute_link(link: str | None) -> str | None:
    if not link:
        return None
    if link.startswith("/"):
        return get_settings().app_url.rstrip("/") + link
    return None  # only in-app links are put in emails


def _render_body(org_name: str, user: User, title: str, body: str | None,
                 link: str | None) -> str:
    base = get_settings().app_url.rstrip("/")
    parts = [f"Hello {user.full_name},", "", title]
    if body:
        parts += ["", body.strip()]
    url = absolute_link(link)
    if url:
        parts += ["", f"Open in RayHR: {url}"]
    parts += ["", "--",
              f"Sent by RayHR for {org_name}. You receive these emails because email "
              f"notifications are switched on for your account.",
              f"Change this in your settings: {base}/settings"]
    return "\n".join(parts)


def enqueue(db: Session, *, organisation_id: uuid.UUID, user: User, category: str,
            title: str, body: str | None = None, link: str | None = None,
            notification_id: uuid.UUID | None = None, force: bool = False
            ) -> EmailMessage | None:
    """Queue an email copy of a notification. Respects the person's preference unless
    `force` (used only for a test email the person asked for themselves)."""
    if not user.is_active or not user.email:
        return None
    if not force and not user.email_notifications:
        return None
    org = db.get(Organisation, organisation_id)
    msg = EmailMessage(
        organisation_id=organisation_id, user_id=user.id, notification_id=notification_id,
        to_address=clean_header(user.email, 320), subject=clean_header(title) or "RayHR",
        body_text=_render_body(org.name if org else "your organisation", user, title, body,
                               link),
        category=category[:40], attempts=0,
    )
    if get_settings().email_mode == "not_configured":
        msg.status = EmailStatus.SKIPPED
        msg.last_error = NOT_CONFIGURED
    else:
        msg.status = EmailStatus.QUEUED
        msg.next_attempt_at = now_utc()
    db.add(msg)
    return msg


ACCOUNT_CATEGORY = "account"
SCRUBBED_BODY = ("[This email held a single-use link to set a password. The link was removed "
                 "from RayHR's copy once the email left the outbox.]")


def enqueue_account_email(db: Session, *, organisation_id: uuid.UUID, user: User,
                          subject: str, body: str) -> EmailMessage:
    """Queue an account email (invitation or password link). These go out whatever the
    person's notification preference, because they are how the person gets into RayHR.
    The body is removed from the outbox once delivered, so the link isn't kept."""
    org = db.get(Organisation, organisation_id)
    org_name = org.name if org else "your organisation"
    text_body = "\n".join([f"Hello {user.full_name},", "", body.strip(), "", "--",
                           f"Sent by RayHR for {org_name}. If you weren't expecting this "
                           "email, you can ignore it."])
    msg = EmailMessage(
        organisation_id=organisation_id, user_id=user.id, to_address=clean_header(user.email, 320),
        subject=clean_header(subject) or "RayHR", body_text=text_body,
        category=ACCOUNT_CATEGORY, attempts=0,
    )
    if get_settings().email_mode == "not_configured":
        msg.status = EmailStatus.SKIPPED
        msg.last_error = NOT_CONFIGURED
        msg.body_text = SCRUBBED_BODY  # never sent, so there's no reason to keep the link
    else:
        msg.status = EmailStatus.QUEUED
        msg.next_attempt_at = now_utc()
    db.add(msg)
    return msg


# --- Sending ------------------------------------------------------------------------------

@dataclass
class SendFailure(Exception):
    reason: str
    permanent: bool


def _mime(to: str, subject: str, body: str) -> MimeMessage:
    settings = get_settings()
    sender = settings.email_from or ""
    domain = parseaddr(sender)[1].rpartition("@")[2] or "rayhr.local"
    m = MimeMessage()
    m["From"] = sender
    m["To"] = to
    m["Subject"] = clean_header(subject)
    m["Date"] = formatdate(localtime=False, usegmt=True)
    m["Message-ID"] = make_msgid(domain=domain)
    m["Auto-Submitted"] = "auto-generated"
    m.set_content(body)
    return m


def _text(value: bytes | str) -> str:
    return value.decode(errors="replace") if isinstance(value, bytes) else str(value)


def _smtp_send(m: MimeMessage) -> None:
    s = get_settings()
    password = s.smtp_password.get_secret_value() if s.smtp_password else None
    try:
        if s.smtp_security == "ssl":
            conn: smtplib.SMTP = smtplib.SMTP_SSL(
                s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds,
                context=ssl.create_default_context())
        else:
            conn = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds)
        with conn:
            conn.ehlo()
            if s.smtp_security == "starttls":
                conn.starttls(context=ssl.create_default_context())
                conn.ehlo()
            if s.smtp_username:
                conn.login(s.smtp_username, password or "")
            conn.send_message(m)
    except smtplib.SMTPAuthenticationError as e:
        # A configuration problem an administrator can fix: keep retrying.
        raise SendFailure(f"SMTP login was refused ({e.smtp_code})", permanent=False) from e
    except smtplib.SMTPRecipientsRefused as e:
        codes = [code for code, _ in e.recipients.values()]
        detail = "; ".join(f"{code} {_text(resp)}" for code, resp in e.recipients.values())
        raise SendFailure(f"Recipient refused: {detail}"[:500],
                          permanent=all(c >= 500 for c in codes)) from e
    except smtplib.SMTPResponseException as e:
        raise SendFailure(f"Mail server answered {e.smtp_code}: {_text(e.smtp_error)}"[:500],
                          permanent=e.smtp_code >= 500) from e
    except (smtplib.SMTPException, OSError) as e:
        raise SendFailure(f"Could not reach the mail server: {e.__class__.__name__}: {e}"[:500],
                          permanent=False) from e


def _claim(now: datetime, limit: int) -> list[tuple]:
    with system_session() as db:
        rows = db.execute(text("""
            UPDATE email_messages
               SET status = 'sending', lease_until = :lease, attempts = attempts + 1
             WHERE id IN (
                SELECT id FROM email_messages
                 WHERE (status = 'queued' AND next_attempt_at <= :now)
                    OR (status = 'sending' AND lease_until < :now)
                 ORDER BY next_attempt_at NULLS FIRST
                 LIMIT :limit
                 FOR UPDATE SKIP LOCKED)
            RETURNING id, to_address, subject, body_text, attempts
        """), {"now": now, "lease": now + LEASE, "limit": limit}).all()
        db.commit()
    return list(rows)


def _finish(msg_id: uuid.UUID, **values) -> None:
    with system_session() as db:
        msg = db.get(EmailMessage, msg_id)
        if msg and msg.status == EmailStatus.SENDING:
            for k, v in values.items():
                setattr(msg, k, v)
            msg.lease_until = None
            if (msg.category == ACCOUNT_CATEGORY
                    and msg.status in (EmailStatus.SENT, EmailStatus.LOGGED, EmailStatus.FAILED)
                    and not msg.next_attempt_at):
                msg.body_text = SCRUBBED_BODY
            db.commit()


def deliver_due(now: datetime | None = None, limit: int = 20) -> int:
    """Send due emails. Called by the worker on every tick."""
    now = now or now_utc()
    mode = get_settings().email_mode
    claimed = _claim(now, limit)
    for msg_id, to, subject, body, attempts in claimed:
        if mode == "not_configured":
            _finish(msg_id, status=EmailStatus.SKIPPED, last_error=NOT_CONFIGURED,
                    next_attempt_at=None)
            continue
        m = _mime(to, subject, body)
        if mode == "log":
            log.info("email (log backend, not sent) to=%s subject=%s\n%s", to, subject, body)
            _finish(msg_id, status=EmailStatus.LOGGED, sent_at=now_utc(), last_error=None,
                    message_id=m["Message-ID"], next_attempt_at=None)
            continue
        try:
            _smtp_send(m)
        except SendFailure as f:
            final = f.permanent or attempts >= MAX_ATTEMPTS
            log.warning("email to %s failed (attempt %s): %s", to, attempts, f.reason)
            _finish(msg_id,
                    status=EmailStatus.FAILED if final else EmailStatus.QUEUED,
                    last_error=f.reason,
                    next_attempt_at=None if final else
                    now_utc() + BACKOFF[min(attempts - 1, len(BACKOFF) - 1)])
            continue
        _finish(msg_id, status=EmailStatus.SENT, sent_at=now_utc(), last_error=None,
                message_id=m["Message-ID"], next_attempt_at=None)
    return len(claimed)


# --- Administration -----------------------------------------------------------------------

def list_messages(db: Session, org_id: uuid.UUID, *, status: EmailStatus | None,
                  q: str | None, page: int, page_size: int) -> tuple[list[EmailMessage], int]:
    stmt = select(EmailMessage).where(EmailMessage.organisation_id == org_id)
    if status:
        stmt = stmt.where(EmailMessage.status == status)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(EmailMessage.to_address.ilike(like),
                              EmailMessage.subject.ilike(like)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = list(db.scalars(stmt.order_by(EmailMessage.created_at.desc())
                            .offset((page - 1) * page_size).limit(page_size)))
    return items, total


def retry(db: Session, actor: Actor, message_id: uuid.UUID) -> EmailMessage:
    msg = db.scalar(select(EmailMessage).where(
        EmailMessage.id == message_id, EmailMessage.organisation_id == actor.organisation_id,
    ).with_for_update())
    if not msg:
        raise NotFoundError("Email not found")
    if msg.status not in (EmailStatus.FAILED, EmailStatus.SKIPPED):
        raise BusinessRuleError("Only failed or unsent emails can be retried")
    if msg.category == ACCOUNT_CATEGORY:
        raise BusinessRuleError("Account emails carry single-use links and aren't resent. "
                                "Send a new link from Settings, Users.")
    if get_settings().email_mode == "not_configured":
        raise BusinessRuleError(NOT_CONFIGURED)
    msg.status = EmailStatus.QUEUED
    msg.attempts = 0
    msg.next_attempt_at = now_utc()
    msg.last_error = None
    audit.record(db, actor, action="email.retried", category="automation",
                 entity_type="email_message", entity_id=msg.id,
                 summary=f"Retried email to {msg.to_address}: {msg.subject}"[:1000])
    db.commit()
    db.refresh(msg)
    return msg


def send_test(db: Session, actor: Actor, user: User) -> EmailMessage:
    if get_settings().email_mode == "not_configured":
        raise BusinessRuleError(NOT_CONFIGURED)
    msg = enqueue(db, organisation_id=actor.organisation_id, user=user, category="test",
                  title="RayHR test email",
                  body="This is a test email you asked for from RayHR settings. "
                       "If you can read it, email delivery works.",
                  link="/settings", force=True)
    if msg is None:
        raise BusinessRuleError("Your account has no email address to send to")
    audit.record(db, actor, action="email.test_sent", category="automation",
                 entity_type="email_message", entity_id=msg.id,
                 summary=f"Queued a test email to {msg.to_address}")
    db.commit()
    db.refresh(msg)
    return msg


def failed_since(db: Session, org_id: uuid.UUID, since: datetime) -> int:
    return db.scalar(select(func.count()).where(
        EmailMessage.organisation_id == org_id, EmailMessage.status == EmailStatus.FAILED,
        EmailMessage.created_at >= since)) or 0
