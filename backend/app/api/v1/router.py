from fastapi import APIRouter

from app.api.v1 import (
    agents,
    analytics,
    attendance,
    auth,
    automation,
    documents,
    email,
    governance,
    knowledge,
    learning,
    leave,
    people,
    performance,
    recruitment,
    reports,
    sso,
    system,
    users,
)

api_router = APIRouter()
api_router.include_router(system.router)
api_router.include_router(auth.router)
api_router.include_router(users.users_router)
api_router.include_router(users.roles_router)
api_router.include_router(sso.router)
api_router.include_router(people.employees_router)
api_router.include_router(people.departments_router)
api_router.include_router(people.positions_router)
api_router.include_router(leave.router)
api_router.include_router(recruitment.router)
api_router.include_router(performance.router)
api_router.include_router(attendance.router)
api_router.include_router(learning.router)
api_router.include_router(documents.router)
api_router.include_router(knowledge.router)
api_router.include_router(automation.router)
api_router.include_router(email.router)
api_router.include_router(agents.router)
api_router.include_router(analytics.router)
api_router.include_router(reports.router)
api_router.include_router(governance.approvals_router)
api_router.include_router(governance.activity_router)
api_router.include_router(governance.notifications_router)
