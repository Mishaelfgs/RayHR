import uuid
from datetime import date, datetime

from pydantic import BaseModel, EmailStr, Field, model_validator

from app.models.enums import EmploymentStatus, EmploymentType
from app.schemas.common import ORMModel


class DepartmentRef(ORMModel):
    id: uuid.UUID
    name: str
    code: str


class EmployeeRef(ORMModel):
    id: uuid.UUID
    full_name: str
    job_title: str


class EmployeeSummary(ORMModel):
    """Directory view: safe for anyone with employees.read."""

    id: uuid.UUID
    employee_number: str
    first_name: str
    last_name: str
    preferred_name: str | None
    full_name: str
    work_email: str
    job_title: str
    employment_status: EmploymentStatus
    employment_type: EmploymentType
    hire_date: date
    work_location: str | None
    department: DepartmentRef | None
    manager: EmployeeRef | None


class EmployeeDetail(EmployeeSummary):
    position_id: uuid.UUID | None
    termination_date: date | None
    created_at: datetime
    updated_at: datetime


class EmployeeSensitive(EmployeeDetail):
    """Only for holders of employees.read_sensitive."""

    personal_email: str | None
    phone: str | None
    date_of_birth: date | None


class EmployeeCreate(BaseModel):
    employee_number: str = Field(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9\-_/]+$")
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    preferred_name: str | None = Field(default=None, max_length=100)
    work_email: EmailStr
    job_title: str = Field(min_length=1, max_length=160)
    department_id: uuid.UUID | None = None
    position_id: uuid.UUID | None = None
    manager_id: uuid.UUID | None = None
    employment_status: EmploymentStatus = EmploymentStatus.ONBOARDING
    employment_type: EmploymentType = EmploymentType.FULL_TIME
    hire_date: date
    work_location: str | None = Field(default=None, max_length=120)
    personal_email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    date_of_birth: date | None = None

    @model_validator(mode="after")
    def _status_rules(self) -> "EmployeeCreate":
        if self.employment_status == EmploymentStatus.TERMINATED:
            raise ValueError("New employees cannot be created in 'terminated' status")
        if self.date_of_birth and self.date_of_birth >= self.hire_date:
            raise ValueError("date_of_birth must be before hire_date")
        return self


class DepartmentRead(ORMModel):
    id: uuid.UUID
    name: str
    code: str
    description: str | None
    parent_id: uuid.UUID | None
    head_employee_id: uuid.UUID | None
    is_active: bool
    employee_count: int = 0


class DepartmentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    code: str = Field(min_length=1, max_length=20, pattern=r"^[A-Z0-9\-_]+$")
    description: str | None = Field(default=None, max_length=2000)
    parent_id: uuid.UUID | None = None
