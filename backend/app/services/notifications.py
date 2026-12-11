"""In-app notifications. With `email=True` an email copy is queued in the outbox
(`app.services.email`), subject to the person's preference; the worker delivers it."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.models import Notification, User
from app.models.enums import NotificationSeverity


def notify(
    db: Session, *, organisation_id: uuid.UUID, user_id: uuid.UUID, category: str, title: str,
    body: str | None = None, link: str | None = None,
    severity: NotificationSeverity = NotificationSeverity.INFO, email: bool = False,
) -> Notification:
    n = Notification(id=uuid.uuid4(), organisation_id=organisation_id, user_id=user_id,
                     category=category, title=title, body=body, link=link, severity=severity)
    db.add(n)
    if email:
        from app.services import email as email_service

        db.flush()  # the email row references the notification
        user = db.get(User, user_id)
        if user is not None:
            email_service.enqueue(db, organisation_id=organisation_id, user=user,
                                  category=category, title=title, body=body, link=link,
                                  notification_id=n.id)
    return n


def list_for_user(db: Session, user_id: uuid.UUID, limit: int = 30) -> tuple[list, int]:
    items = list(db.scalars(
        select(Notification).where(Notification.user_id == user_id)
        .order_by(Notification.created_at.desc()).limit(limit)
    ))
    unread = db.scalar(select(func.count()).where(Notification.user_id == user_id,
                                                  Notification.read_at.is_(None))) or 0
    return items, unread


def mark_read(db: Session, user_id: uuid.UUID, notification_id: uuid.UUID) -> None:
    n = db.scalar(select(Notification).where(Notification.id == notification_id,
                                             Notification.user_id == user_id))
    if not n:
        raise NotFoundError("Notification not found")
    n.read_at = n.read_at or datetime.now(UTC)
    db.commit()


def mark_all_read(db: Session, user_id: uuid.UUID) -> None:
    db.execute(update(Notification)
               .where(Notification.user_id == user_id, Notification.read_at.is_(None))
               .values(read_at=datetime.now(UTC)))
    db.commit()
