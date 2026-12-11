import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.models.enums import EmailStatus
from app.schemas.common import ORMModel


class EmailStatusRead(BaseModel):
    mode: Literal["smtp", "log", "not_configured"]
    description: str


class EmailMessageRead(ORMModel):
    id: uuid.UUID
    user_id: uuid.UUID | None
    to_address: str
    subject: str
    category: str
    status: EmailStatus
    attempts: int
    next_attempt_at: datetime | None
    last_error: str | None
    sent_at: datetime | None
    created_at: datetime

