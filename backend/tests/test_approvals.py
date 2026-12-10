from sqlalchemy import select

from app.approvals.service import create_approval
from app.database.session import system_session
from app.models import AuditEvent, Notification
from app.models.enums import ActorType, RiskLevel
from app.services.audit import Actor


def _approval(tenant, requester_key="line_manager", risk=RiskLevel.MEDIUM):
    u = tenant.users[requester_key]
    with system_session() as db:
        a = create_approval(db, Actor(ActorType.USER, u.id, u.full_name, tenant.org.id),
                            approval_type="test", title="Test request", risk_level=risk)
        db.commit()
        return a.id


def test_approve_records_audit_and_notifies_requester(login, make_tenant):
    t = make_tenant()
    aid = _approval(t)
    c = login(t.users["hr_officer"])
    listed = c.get("/api/v1/approvals?status=pending").json()["items"]
    assert listed[0]["id"] == str(aid) and listed[0]["can_decide"] is True
    r = c.post(f"/api/v1/approvals/{aid}/decision", json={"decision": "approve"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert r.json()["decided_by"]["id"] == str(t.users["hr_officer"].id)
    with system_session() as db:
        actions = set(db.scalars(select(AuditEvent.action)
                                 .where(AuditEvent.entity_id == aid)))
        notes = list(db.scalars(select(Notification)
                                .where(Notification.user_id == t.users["line_manager"].id)))
    assert {"approval.requested", "approval.approved"} <= actions
    assert len(notes) == 1 and notes[0].title.startswith("Approved")
    # Decisions are final.
    again = c.post(f"/api/v1/approvals/{aid}/decision", json={"decision": "reject",
                                                               "note": "changed my mind"})
    assert again.status_code == 422


def test_requester_cannot_decide_own_request(login, make_tenant):
    t = make_tenant()
    aid = _approval(t, requester_key="hr_manager")
    c = login(t.users["hr_manager"])
    assert c.get("/api/v1/approvals").json()["items"][0]["can_decide"] is False
    r = c.post(f"/api/v1/approvals/{aid}/decision", json={"decision": "approve"})
    assert r.status_code == 403


def test_high_risk_requires_sensitive_permission(login, make_tenant):
    t = make_tenant()
    aid = _approval(t, risk=RiskLevel.HIGH)
    r = login(t.users["hr_officer"]).post(f"/api/v1/approvals/{aid}/decision",
                                          json={"decision": "approve"})
    assert r.status_code == 403
    r = login(t.users["hr_manager"]).post(f"/api/v1/approvals/{aid}/decision",
                                          json={"decision": "approve"})
    assert r.status_code == 200


def test_reject_requires_reason(login, make_tenant):
    t = make_tenant()
    aid = _approval(t)
    c = login(t.users["hr_officer"])
    assert c.post(f"/api/v1/approvals/{aid}/decision",
                  json={"decision": "reject"}).status_code == 422
    r = c.post(f"/api/v1/approvals/{aid}/decision",
               json={"decision": "reject", "note": "Budget not approved"})
    assert r.status_code == 200 and r.json()["status"] == "rejected"


def test_cannot_decide_other_tenant_approval(login, make_tenant):
    a, b = make_tenant(), make_tenant()
    aid = _approval(b)
    r = login(a.users["org_admin"]).post(f"/api/v1/approvals/{aid}/decision",
                                         json={"decision": "approve"})
    assert r.status_code == 404
