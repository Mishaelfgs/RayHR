"""Policy versions: a policy's versions replace one another on the dates they take effect."""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.automation.jobs import JOBS
from app.database.session import system_session
from app.knowledge import embeddings
from app.models import AuditEvent, EmailMessage, KnowledgePolicy, KnowledgeSource, Notification
from app.services import knowledge
from app.services.audit import Actor
from app.services.pdf import render_text_pdf
from tests.test_knowledge import API, DOCS, index, upload


@pytest.fixture
def org(make_tenant):
    return make_tenant(n_employees=1)


@pytest.fixture(autouse=True)
def no_embeddings():
    embeddings.set_embedder(None)
    yield
    embeddings.set_embedder(None)


@pytest.fixture
def travel(monkeypatch):
    """Move the policy library's clock forward by some days."""
    def to(days: int) -> date:
        moved = datetime.now(UTC) + timedelta(days=days)
        monkeypatch.setattr(knowledge, "_now", lambda: moved)
        return moved.date()
    return to


def leave_text(days: int) -> bytes:
    return (f"# Annual leave\n\nFull-time employees get {days} days of annual leave a year. "
            "Book it in RayHR two weeks ahead.\n").encode()


def add(client, doc, **body):
    r = client.post(f"{API}/sources", json={"document_id": doc, **body})
    assert r.status_code == 201, r.text
    return r.json()


def iso(d: date) -> str:
    return d.isoformat()


def search(client, q="annual leave"):
    return client.get(f"{API}/search", params={"q": q}).json()["hits"]


def run_job(org, today: date):
    with system_session() as db:
        db.info["org_id"] = org.org.id
        return JOBS["policy_versions"].run(db, Actor.system(org.org.id, "test"), today)


def audit_actions(org, prefix="knowledge."):
    with system_session() as db:
        return list(db.execute(select(AuditEvent.action, AuditEvent.summary, AuditEvent.details)
                               .where(AuditEvent.organisation_id == org.org.id,
                                      AuditEvent.action.like(f"{prefix}%"))
                               .order_by(AuditEvent.occurred_at)))


def test_versions_replace_one_another_on_their_date(login, org, travel):
    hr = login(org.users["hr_manager"])
    today = date.today()
    v1 = add(hr, upload(hr, "Leave policy 2026", "l26.txt", leave_text(25), "text/plain"),
             policy_name="Leave policy")
    v2_doc = upload(hr, "Leave policy 2027", "l27.txt", leave_text(28), "text/plain")
    # A new version needs its date, and two versions can't start on the same day.
    r = hr.post(f"{API}/sources", json={"document_id": v2_doc, "policy_id": v1["policy_id"]})
    assert r.status_code == 422 and "date this version takes effect" in r.json()["detail"]
    change = today + timedelta(days=10)
    v2 = add(hr, v2_doc, policy_id=v1["policy_id"], effective_from=iso(change))
    assert v2["policy_name"] == "Leave policy" and v2["state"] == "scheduled"
    assert v2["version"] == 2 and v2["in_effect"] is False
    clash = upload(hr, "Leave policy draft", "d.txt", leave_text(30), "text/plain")
    r = hr.post(f"{API}/sources", json={"document_id": clash, "policy_id": v1["policy_id"],
                                        "effective_from": iso(change)})
    assert r.status_code == 409 and "already takes effect" in r.json()["detail"]
    index()

    # Today the first version is in effect, and search says when it changes.
    [hit] = search(hr)
    assert "25 days" in hit["text"] and hit["policy"] == "Leave policy"
    assert hit["changes_on"] == iso(change)
    [policy] = hr.get(f"{API}/policies").json()
    assert policy["name"] == "Leave policy"
    assert [(v["title"], v["state"], v["replaced_on"]) for v in policy["versions"]] == [
        ("Leave policy 2026", "current", iso(change)), ("Leave policy 2027", "scheduled", None)]
    assert hr.get(f"{API}/summary").json()["policies"] == 1
    assert run_job(org, today)[0] == "No new policy version took effect"

    # On its date the new version replaces it, with no one having to do anything.
    later = travel(10)
    assert later == change
    [hit] = search(hr)
    assert "28 days" in hit["text"] and hit["title"] == "Leave policy 2027"
    assert hit["changes_on"] is None
    states = [(v["title"], v["state"]) for v in hr.get(f"{API}/policies").json()[0]["versions"]]
    assert states == [("Leave policy 2026", "superseded"), ("Leave policy 2027", "current")]

    # The daily job records it once and tells HR.
    summary, details = run_job(org, later)
    assert "Leave policy 2027 (Leave policy)" in summary and details["versions"] == 1
    assert run_job(org, later)[0] == "No new policy version took effect"
    with system_session() as db:
        notes = list(db.scalars(select(Notification).where(
            Notification.organisation_id == org.org.id,
            Notification.title == "Policy updated: Leave policy")))
    assert {n.user_id for n in notes} >= {org.users["hr_manager"].id}
    assert org.users["employee"].id not in {n.user_id for n in notes}
    assert all(n.severity.value == "info" and "now use it" in n.body for n in notes)
    [(_, text, details)] = [a for a in audit_actions(org) if a[0] == "knowledge.version_in_effect"]
    assert "replacing 'Leave policy 2026'" in text and details["searchable"] is True


def test_an_unreadable_new_version_never_brings_back_the_old_one(login, org, travel):
    hr = login(org.users["hr_manager"])
    v1 = add(hr, upload(hr, "Expenses policy", "e.txt", b"# Expenses\n\nClaim expenses "
                        b"within 30 days with a receipt.", "text/plain"))
    scan = upload(hr, "Expenses policy (scanned)", "scan.pdf",
                  render_text_pdf("Expenses policy", ""), "application/pdf")
    add(hr, scan, policy_id=v1["policy_id"], effective_from=iso(date.today() + timedelta(days=5)))
    index()
    assert search(hr, "expenses receipt")
    later = travel(5)
    # The old rule is no longer in force, so it isn't presented as current.
    assert search(hr, "expenses receipt") == []
    current = [v for v in hr.get(f"{API}/policies").json()[0]["versions"] if v["in_effect"]]
    assert current[0]["status"] == "unsupported"
    summary, details = run_job(org, later)
    assert details == {"versions": 1, "not_searchable": 1} and "can't be searched" in summary
    with system_session() as db:
        note = db.scalar(select(Notification).where(
            Notification.organisation_id == org.org.id,
            Notification.user_id == org.users["hr_manager"].id,
            Notification.title == "Policy updated: Expenses policy"))
        emailed = db.scalar(select(EmailMessage.id).where(
            EmailMessage.organisation_id == org.org.id,
            EmailMessage.subject.contains("Policy updated: Expenses policy")))
    assert note.severity.value == "warning" and "couldn't be read" in note.body
    assert emailed is not None


def test_version_dates(login, org, travel):
    hr = login(org.users["hr_manager"])
    today = date.today()
    v1 = add(hr, upload(hr, "Travel 2025", "t1.txt", b"Travel is booked at standard class "
                        b"through the portal.", "text/plain"),
             effective_from=iso(today - timedelta(days=100)))
    v2 = add(hr, upload(hr, "Travel 2026", "t2.txt", b"Travel is booked at standard class "
                        b"through the new booking tool.", "text/plain"),
             policy_id=v1["policy_id"], effective_from=iso(today - timedelta(days=10)))
    assert v2["state"] == "current"
    # Only the first version can be in effect from the start.
    r = hr.put(f"{API}/sources/{v2['id']}", json={"effective_from": None})
    assert r.status_code == 422 and "Only the first version" in r.json()["detail"]
    r = hr.put(f"{API}/sources/{v1['id']}", json={"effective_from": None})
    assert r.status_code == 200 and r.json()["state"] == "superseded"
    assert r.json()["replaced_on"] == iso(today - timedelta(days=10))
    # A version dated in the past is in effect at once, with nothing for the job to say.
    assert run_job(org, today)[0] == "No new policy version took effect"
    # Moved into the future, it's scheduled again and the earlier one is back.
    future = today + timedelta(days=3)
    r = hr.put(f"{API}/sources/{v2['id']}", json={"effective_from": iso(future)})
    assert r.json()["state"] == "scheduled"
    index()
    assert "portal" in search(hr, "travel booked")[0]["text"]
    with system_session() as db:
        assert db.get(KnowledgeSource, v2["id"]).effect_noted_at is None
    assert "Travel 2026" in run_job(org, travel(3))[0]


def test_moving_and_renaming(login, org):
    hr = login(org.users["hr_manager"])
    today = date.today()
    a = add(hr, upload(hr, "Remote working", "r1.txt", b"Work from home two days a week.",
                       "text/plain"))
    b = add(hr, upload(hr, "Remote working 2027", "r2.txt", b"Work from home three days a "
                       b"week.", "text/plain"), effective_from=iso(today + timedelta(days=30)))
    assert len(hr.get(f"{API}/policies").json()) == 2
    # A document added as its own policy can't take a name already used.
    c_doc = upload(hr, "remote WORKING", "r3.txt", b"Work from anywhere.", "text/plain")
    r = hr.post(f"{API}/sources", json={"document_id": c_doc})
    assert r.status_code == 409 and "new version of it" in r.json()["detail"]

    # Filing the 2027 document under the first policy makes it its second version.
    r = hr.post(f"{API}/sources/{b['id']}/move", json={"policy_id": a["policy_id"]})
    assert r.status_code == 200, r.text
    assert r.json()["policy_name"] == "Remote working" and r.json()["version"] == 2
    [policy] = hr.get(f"{API}/policies").json()
    assert [v["title"] for v in policy["versions"]] == ["Remote working", "Remote working 2027"]
    with system_session() as db:
        assert db.get(KnowledgePolicy, b["policy_id"]) is None  # left empty, so removed
    assert hr.post(f"{API}/sources/{b['id']}/move",
                   json={"policy_id": a["policy_id"]}).status_code == 422

    # A document with the same date can't join.
    d = add(hr, upload(hr, "Remote draft", "r4.txt", b"Draft.", "text/plain"),
            effective_from=iso(today + timedelta(days=30)))
    r = hr.post(f"{API}/sources/{d['id']}/move", json={"policy_id": a["policy_id"]})
    assert r.status_code == 409

    # Renaming, and making a version a policy of its own again.
    assert hr.patch(f"{API}/policies/{a['policy_id']}",
                    json={"name": "remote draft"}).status_code == 409
    r = hr.patch(f"{API}/policies/{a['policy_id']}", json={"name": "  Hybrid   working "})
    assert r.status_code == 200 and r.json()["name"] == "Hybrid working"
    r = hr.post(f"{API}/sources/{b['id']}/move", json={"name": "Hybrid working 2027"})
    assert r.status_code == 200 and r.json()["policy_name"] == "Hybrid working 2027"
    names = sorted(p["name"] for p in hr.get(f"{API}/policies").json())
    assert names == ["Hybrid working", "Hybrid working 2027", "Remote draft"]
    actions = [x[0] for x in audit_actions(org)]
    assert actions.count("knowledge.version_moved") == 2
    assert "knowledge.policy_renamed" in actions


def test_removing_the_version_in_effect(login, org):
    hr = login(org.users["hr_manager"])
    v1 = add(hr, upload(hr, "Dress code", "d1.txt", b"Smart casual dress in the office, and a suit "
                        b"for client meetings.", "text/plain"))
    v2 = add(hr, upload(hr, "Dress code 2026", "d2.txt", b"Casual dress in the office, and "
                        b"smart casual for client meetings.", "text/plain"),
             policy_id=v1["policy_id"], effective_from=iso(date.today() - timedelta(days=1)))
    index()
    assert search(hr, "dress office")[0]["title"] == "Dress code 2026"
    assert hr.delete(f"{API}/sources/{v2['id']}").status_code == 204
    # The earlier version is the latest one in effect again, and the audit says so.
    assert search(hr, "dress office")[0]["title"] == "Dress code"
    removed = [x for x in audit_actions(org) if x[0] == "knowledge.source_removed"]
    assert "'Dress code' is in effect again" in removed[0][1]
    assert hr.delete(f"{API}/sources/{v1['id']}").status_code == 204
    assert hr.get(f"{API}/policies").json() == []
    with system_session() as db:
        assert db.get(KnowledgePolicy, v1["policy_id"]) is None


def test_policies_belong_to_their_organisation(login, org, make_tenant):
    other = make_tenant(n_employees=1)
    hr = login(org.users["hr_manager"])
    mine = add(hr, upload(hr, "Leave policy", "l.txt", leave_text(25), "text/plain"))
    emp = login(org.users["employee"])
    assert emp.get(f"{API}/policies").status_code == 403
    assert emp.patch(f"{API}/policies/{mine['policy_id']}", json={"name": "x"}).status_code \
        == 403
    them = login(other.users["hr_manager"])
    theirs = add(them, upload(them, "Their policy", "t.txt", leave_text(20), "text/plain"))
    assert them.get(f"{API}/policies").json()[0]["name"] == "Their policy"
    assert them.patch(f"{API}/policies/{mine['policy_id']}",
                      json={"name": "Taken over"}).status_code == 404
    doc = upload(them, "Their 2027", "t2.txt", leave_text(21), "text/plain")
    r = them.post(f"{API}/sources", json={"document_id": doc, "policy_id": mine["policy_id"],
                                          "effective_from": iso(date.today())})
    assert r.status_code == 404
    assert them.post(f"{API}/sources/{theirs['id']}/move",
                     json={"policy_id": mine["policy_id"]}).status_code == 404
    hr = login(org.users["hr_manager"])
    assert [p["name"] for p in hr.get(f"{API}/policies").json()] == ["Leave policy"]
    assert hr.get(DOCS, params={"scope": "company"}).status_code == 200
