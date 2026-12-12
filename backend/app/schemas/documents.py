import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field

from app.models.enums import DocumentCategory, DocumentSource, DocumentVisibility
from app.schemas.common import ORMModel
from app.schemas.people import EmployeeRef


class DocumentRead(ORMModel):
    id: uuid.UUID
    employee: EmployeeRef | None
    title: str
    description: str | None
    category: DocumentCategory
    visibility: DocumentVisibility
    source: DocumentSource
    filename: str
    content_type: str
    size_bytes: int
    requires_acknowledgement: bool
    expires_on: date | None
    created_at: datetime
    # Filled in per viewer.
    uploaded_by: str | None = None
    template_name: str | None = None
    acknowledged_at: datetime | None = None
    can_acknowledge: bool = False
    can_delete: bool = False
    expired: bool = False
    in_library: bool = False  # in the searchable policy library


class DeleteInput(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class AckRow(BaseModel):
    employee: EmployeeRef
    acknowledged_at: datetime | None


class AckStatus(BaseModel):
    document_id: uuid.UUID
    total: int
    acknowledged: int
    rows: list[AckRow]


class DocumentsSummary(BaseModel):
    today: date
    linked: bool
    my_documents: int = 0
    to_acknowledge: int = 0
    expiring_soon: int = 0  # within 60 days; organisation-wide for HR, else your own


# ---- Templates ----------------------------------------------------------------------------

class TemplateInput(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    category: DocumentCategory
    body: str = Field(min_length=10, max_length=20_000)


class TemplateRead(ORMModel):
    id: uuid.UUID
    name: str
    description: str | None
    category: DocumentCategory
    body: str
    is_active: bool
    created_at: datetime
    updated_at: datetime
    placeholders: list[str] = []


class PlaceholderInfo(BaseModel):
    key: str
    description: str


class RenderInput(BaseModel):
    employee_id: uuid.UUID


class Preview(BaseModel):
    title: str
    text: str


class GenerateInput(BaseModel):
    employee_id: uuid.UUID
    title: str | None = Field(default=None, min_length=2, max_length=200)
    visibility: DocumentVisibility = DocumentVisibility.PRIVATE
    requires_acknowledgement: bool = False
