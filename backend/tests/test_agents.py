"""The AI assistant, run through the real OpenAI Agents SDK loop against a scripted model.

The scripted model stands in for OpenAI only in tests: it decides which tools to call,
and everything else (tools, permissions, proposals, guardrails, records) is RayHR's real
code.
"""

import itertools
from datetime import UTC, date, datetime, timedelta

import httpx
import openai
import pytest
from agents.testing import ModelStep, ScriptedModel, assistant_message, function_call
from sqlalchemy import select

from app.agents import runtime
from app.database.session import system_session
from app.models import (
    AgentAction,
    AgentConversation,
    AgentRun,
    AuditEvent,
    CourseAssignment,
    Employee,
    LeaveRequest,
    User,
)
from app.models.enums import LeaveRequestStatus
from app.services import agents as agent_svc
from app.services import knowledge

API = "/api/v1/agents"
_ids = itertools.count()


def call(name: str, **args) -> list:
    return [function_call(name, args, call_id=f"call_{next(_ids)}")]


def say(text: str) -> list:
    return [assistant_message(text)]


def next_monday() -> date:
    """A Monday in early March next year: within the booking window, never across a
    year end, and the same weekday rules whenever the tests run."""
    d = date(date.today().year + 1, 3, 7)
    return d - timedelta(days=d.weekday())


@pytest.fixture(autouse=True)
def _limits():
    agent_svc._minute_limiter.reset()
    yield
    runtime.set_model_factory(None)


@pytest.fixture
def model():
    m = ScriptedModel()
    runtime.set_model_factory(lambda: m)
    return m


@pytest.fixture
def org(make_tenant, login):
    """employee -> employees[1], who reports to employees[0] (line_manager)."""
    t = make_tenant(n_employees=3)
    with system_session() as db:
        db.get(Employee, t.employees[1].id).manager_id = t.employees[0].id
        db.get(User, t.users["line_manager"].id).employee_id = t.employees[0].id
        db.get(User, t.users["employee"].id).employee_id = t.employees[1].id
        db.commit()
    hr = login(t.users["hr_manager"])
    assert hr.post("/api/v1/leave/types", json={
        "code": "AL", "name": "Annual leave", "annual_entitlement_days": 25}).status_code == 201
    r = hr.post("/api/v1/learning/courses", json={
        "code": "SEC1", "title": "Security basics", "delivery": "online", "self_enrol": True})
    assert r.status_code == 201, r.text
    t.course_id = r.json()["id"]
    return t


def ask(client, text: str, conversation_id: str | None = None) -> dict:
    r = client.post(f"{API}/ask", json={"instruction": text,
                                        "conversation_id": conversation_id})
    assert r.status_code == 200, r.text
    return r.json()


def set_policy(client, **kw) -> None:
    body = {"enabled": True, "default_level": "execute_with_approval", "role_levels": {},
            "daily_run_limit": 50} | kw
    r = client.put(f"{API}/policy", json=body)
    assert r.status_code == 200, r.text


# --- Availability -----------------------------------------------------------------------

def test_unconfigured_assistant_says_so(login, org):
    c = login(org.users["employee"])
    s = c.get(f"{API}/status").json()
    assert s["configured"] is False and s["can_use"] is True
    r = c.post(f"{API}/ask", json={"instruction": "How much leave do I have?"})
    assert r.status_code == 503 and r.json()["code"] == "ai_unavailable"
    caps = c.get("/api/v1/system/capabilities").json()
    assert caps["ai"]["mode"] == "unavailable"
    assert {m["key"]: m["status"] for m in caps["modules"]}["agents"] == "not_configured"
    with system_session() as db:  # nothing recorded, nothing simulated
        assert db.scalar(select(AgentRun).where(AgentRun.organisation_id == org.org.id)) is None


def test_permission_needed(login, org, model):
    with system_session() as db:
        u = db.get(User, org.users["employee"].id)
        u.roles = []
        db.commit()
    r = login(org.users["employee"]).post(f"{API}/ask", json={"instruction": "hi"})
    assert r.status_code == 403


# --- Answers ----------------------------------------------------------------------------

def test_handoff_tools_and_follow_up(login, org, model):
    model.extend([
        call("transfer_to_time_off"),
        call("my_leave_balances"),
        say("You have 25 days of Annual leave."),
        call("public_holidays"),
        say("There are no public holidays set up."),
    ])
    c = login(org.users["employee"])
    run = ask(c, "How much annual leave do I have?")
    assert run["status"] == "completed"
    assert run["answer"] == "You have 25 days of Annual leave."
    assert run["agents"] == ["assistant", "time_off"]
    assert [(s["kind"], s["name"], s["status"]) for s in run["steps"]] == [
        ("handoff", "assistant → time_off", "ok"), ("tool", "my_leave_balances", "ok")]
    assert run["steps"][1]["agent"] == "time_off"
    # The balance the model saw is RayHR's own calculation.
    tool_output = [i for i in model.calls[2].input if i.get("type") == "function_call_output"]
    assert '"leave_type": "Annual leave"' in tool_output[-1]["output"]

    # A follow-up in the same conversation continues with the same specialist, with history.
    run2 = ask(c, "And holidays?", run["conversation_id"])
    assert run2["agents"] == ["time_off"]
    assert "Time off" in model.calls[3].system_instructions
    assert any(i.get("content") == "How much annual leave do I have?"
               for i in model.calls[3].input if isinstance(i, dict))
    conv = c.get(f"{API}/conversations/{run['conversation_id']}").json()
    assert conv["title"] == "How much annual leave do I have?" and len(conv["runs"]) == 2
    model.assert_complete()


def test_tools_respect_permissions_and_hide_sensitive_fields(login, org, model):
    model.extend([
        call("transfer_to_recruitment"), call("open_vacancies"), say("No access."),
    ])
    c = login(org.users["employee"])
    run = ask(c, "Which vacancies are open?")
    step = run["steps"][-1]
    assert (step["name"], step["status"]) == ("open_vacancies", "denied")

    model.extend([call("transfer_to_assistant")])  # hand back from recruitment
    model.extend([call("transfer_to_people"), call("search_people", query="First2"), say("ok")])
    run = ask(c, "Find First2", run["conversation_id"])
    out = [i for i in model.calls[-1].input if i.get("type") == "function_call_output"][-1]
    assert "First2" in out["output"]
    for private in ("private2@example.com", "1990-05-01", "+44 1"):
        assert private not in out["output"]


# --- Actions ----------------------------------------------------------------------------

def test_leave_proposal_needs_confirmation(login, org, model):
    start = next_monday()
    end = start + timedelta(days=2)
    model.extend([
        call("transfer_to_time_off"),
        call("propose_leave_request", leave_type="Annual leave", start_date=start.isoformat(),
             end_date=end.isoformat(), reason="Family visit"),
        say("I've prepared it: please confirm the card."),
    ])
    c = login(org.users["employee"])
    run = ask(c, "Book me three days of annual leave")
    [action] = run["actions"]
    assert action["status"] == "proposed" and action["risk"] == "medium"
    # Figures shown on the card come from RayHR's rules.
    assert action["details"]["days"] == 3
    assert action["details"]["balance_after"] == action["details"]["balance_before"] - 3
    assert action["details"]["approver"] == org.users["line_manager"].full_name
    with system_session() as db:  # nothing has changed yet
        assert db.scalar(select(LeaveRequest).where(
            LeaveRequest.employee_id == org.employees[1].id)) is None

    # Someone else can't confirm it.
    other = login(org.users["hr_manager"])
    assert other.post(f"{API}/actions/{action['id']}/confirm").status_code == 404

    c = login(org.users["employee"])
    r = c.post(f"{API}/actions/{action['id']}/confirm")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "executed"
    with system_session() as db:
        req = db.scalar(select(LeaveRequest).where(LeaveRequest.employee_id ==
                                                   org.employees[1].id))
        assert req.status == LeaveRequestStatus.PENDING and float(req.days) == 3
        audit = db.scalar(select(AuditEvent).where(
            AuditEvent.organisation_id == org.org.id,
            AuditEvent.action == "agent.action_executed"))
        assert audit.details["mode"] == "confirmed"
    assert c.post(f"{API}/actions/{action['id']}/confirm").status_code == 422


def test_rule_failures_and_other_peoples_records(login, org, model):
    feb = date(date.today().year + 1, 2, 7)
    start = feb - timedelta(days=feb.weekday())  # a Monday in early February, next year
    model.extend([
        call("transfer_to_time_off"),
        # 40 working days is more than the balance: RayHR refuses, no proposal is made.
        call("propose_leave_request", leave_type="AL", start_date=start.isoformat(),
             end_date=(start + timedelta(days=55)).isoformat()),
        call("propose_leave_request", leave_type="Sabbatical", start_date=start.isoformat(),
             end_date=start.isoformat()),
        say("That isn't possible."),
    ])
    c = login(org.users["employee"])
    run = ask(c, "Take two months off")
    assert run["actions"] == []
    errors = [s for s in run["steps"] if s["status"] == "error"]
    assert len(errors) == 2 and "Insufficient" in errors[0]["summary"]
    assert "No leave type 'Sabbatical'" in errors[1]["summary"]

    # The line manager's own request can't be cancelled through the employee's assistant.
    mgr = login(org.users["line_manager"])
    r = mgr.post("/api/v1/leave/requests", json={
        "leave_type_id": mgr.get("/api/v1/leave/types").json()[0]["id"],
        "start_date": start.isoformat(), "end_date": start.isoformat()})
    assert r.status_code == 201, r.text
    model.extend([call("propose_cancel_leave", leave_request_id=r.json()["id"]), say("No.")])
    run = ask(login(org.users["employee"]), "Cancel request", run["conversation_id"])
    assert run["actions"] == [] and run["steps"][-1]["status"] == "error"


def test_autonomy_levels(login, org, model):
    admin = login(org.users["org_admin"])
    set_policy(admin, default_level="assist")
    model.extend([call("transfer_to_learning"), say("Use the Learning page.")])
    c = login(org.users["employee"])
    run = ask(c, "Enrol me in security basics")
    assert run["autonomy_level"] == "assist"
    tool_names = {t.name for t in model.calls[-1].tools}
    assert "search_courses" in tool_names and "propose_course_enrolment" not in tool_names

    # Recommend: a suggestion the person acts on themselves; it can't be confirmed.
    set_policy(login(org.users["org_admin"]), default_level="recommend")
    model.extend([call("propose_course_enrolment", course_id=org.course_id), say("Suggested.")])
    run = ask(login(org.users["employee"]), "Enrol me", run["conversation_id"])
    [action] = run["actions"]
    assert action["status"] == "suggested" and action["href"] == "/learning"
    c = login(org.users["employee"])
    assert c.post(f"{API}/actions/{action['id']}/confirm").status_code == 422
    assert c.post(f"{API}/actions/{action['id']}/dismiss").json()["status"] == "dismissed"

    # Controlled autonomy for employees only: low-risk enrolment runs at once, as the person.
    set_policy(login(org.users["org_admin"]), default_level="execute_with_approval",
               role_levels={"employee": "controlled_autonomy"})
    start = next_monday()
    model.extend([
        call("propose_course_enrolment", course_id=org.course_id),
        call("transfer_to_assistant"), call("transfer_to_time_off"),
        call("propose_leave_request", leave_type="AL", start_date=start.isoformat(),
             end_date=start.isoformat()),
        say("Enrolled; please confirm the leave."),
    ])
    run = ask(login(org.users["employee"]), "Enrol me and book Monday off",
              run["conversation_id"])
    assert run["autonomy_level"] == "controlled_autonomy"
    statuses = {a["action"]: a["status"] for a in run["actions"]}
    assert statuses == {"enrol_course": "executed", "request_leave": "proposed"}
    with system_session() as db:
        assert db.scalar(select(CourseAssignment).where(
            CourseAssignment.employee_id == org.employees[1].id)) is not None
        audit = db.scalar(select(AuditEvent).where(
            AuditEvent.organisation_id == org.org.id,
            AuditEvent.action == "agent.action_executed"))
        assert audit.actor_label.endswith("(via RayHR Assistant)")
        assert audit.details["mode"] == "automatic"
    # The line manager's role isn't listed, so the default applies.
    assert login(org.users["line_manager"]).get(f"{API}/status").json()["level"] == \
        "execute_with_approval"


# --- Guardrails and failures ------------------------------------------------------------

def test_output_guardrail_and_failures(login, org, model):
    model.extend([say("The key is sk-abcdefghijklmnopqrstuvwxyz123456")])
    c = login(org.users["employee"])
    run = ask(c, "What's the API key?")
    assert run["status"] == "blocked" and "sk-" not in run["answer"]
    assert run["steps"][-1]["kind"] == "guardrail"
    with system_session() as db:  # the follow-up history doesn't carry the blocked answer
        conv = db.get(AgentConversation, run["conversation_id"])
        assert "sk-" not in str(conv.items)

    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    model.extend([ModelStep.raise_error(openai.APIConnectionError(request=request))])
    run = ask(c, "Hello")
    assert run["status"] == "failed" and "couldn't be reached" in run["error"]

    model.extend([call("about_me") for _ in range(20)])
    run = ask(c, "Loop")
    assert run["status"] == "failed" and "too many steps" in run["error"]
    assert len(run["steps"]) > 3  # the trail up to the failure is kept


# --- Policy questions --------------------------------------------------------------------

HANDBOOK = b"""# Annual leave

Up to five unused days of annual leave can be carried over to the next year.

# Sick leave

A fit note is needed after seven calendar days of sickness.
"""


def test_policy_answers_cite_the_library(login, org, model):
    hr = login(org.users["hr_manager"])
    r = hr.post("/api/v1/documents", data={"title": "Staff handbook", "category": "policy",
                                           "visibility": "company"},
                files={"file": ("handbook.txt", HANDBOOK, "text/plain")})
    assert r.status_code == 201, r.text
    assert hr.post("/api/v1/knowledge/sources",
                   json={"document_id": r.json()["id"]}).status_code == 201
    knowledge.index_due(datetime.now(UTC) + timedelta(minutes=1), limit=50)

    model.extend([
        call("transfer_to_policies"),
        call("search_policies", query="carry over annual leave"),
        say("You can carry over up to five days [P1]."),
    ])
    c = login(org.users["employee"])
    run = ask(c, "Can I carry over leave?")
    assert run["status"] == "completed" and run["agents"] == ["assistant", "policies"]
    assert run["steps"][1]["name"] == "search_policies" and run["steps"][1]["status"] == "ok"
    cited = [x for x in run["citations"] if x["cited"]]
    assert [(x["ref"], x["title"], x["heading"]) for x in cited] == [
        ("P1", "Staff handbook", "Annual leave")]
    assert "five unused days" in cited[0]["text"] and "chunk_id" not in cited[0]

    # A follow-up: earlier refs keep their meaning and new passages get new refs.
    model.extend([
        call("search_policies", query="fit note sickness"),
        say("A fit note is needed after seven days [P2]; carry-over is five days [P1]."),
    ])
    follow = ask(c, "And when do I need a fit note?", run["conversation_id"])
    assert follow["status"] == "completed"
    refs = {x["ref"]: x for x in follow["citations"]}
    assert refs["P2"]["heading"] == "Sick leave" and refs["P2"]["cited"]
    assert refs["P1"]["heading"] == "Annual leave" and refs["P1"]["cited"]

    # A citation the search never returned is withheld.
    model.extend([say("You get 40 days of leave [P7].")])
    blocked = ask(c, "How much leave?", run["conversation_id"])
    assert blocked["status"] == "blocked" and "40 days" not in blocked["answer"]
    assert blocked["steps"][-1]["name"] == "cited_sources"
    assert blocked["citations"] == []


def test_policy_search_without_matches(login, org, model):
    model.extend([call("transfer_to_policies"),
                  call("search_policies", query="company car allowance"),
                  say("The policies I can search don't cover a car allowance. Please ask HR.")])
    run = ask(login(org.users["employee"]), "Do I get a company car?")
    assert run["status"] == "completed" and run["citations"] == []
    assert run["steps"][-1]["summary"].startswith("No policy passages")


# --- Policy, limits, privacy ------------------------------------------------------------

def test_policy_limits_and_oversight(login, org, model, make_tenant):
    hr = login(org.users["hr_manager"])
    assert hr.put(f"{API}/policy", json={"enabled": False, "default_level": "assist",
                                         "daily_run_limit": 5}).status_code == 403
    admin = login(org.users["org_admin"])
    set_policy(admin, daily_run_limit=2)
    r = admin.put(f"{API}/policy", json={"enabled": True, "default_level": "assist",
                                         "role_levels": {"wizard": "assist"},
                                         "daily_run_limit": 2})
    assert r.status_code == 422

    model.extend([say("One."), say("Two.")])
    c = login(org.users["employee"])
    first = ask(c, "Private question about my health")
    ask(c, "Second")
    r = c.post(f"{API}/ask", json={"instruction": "Third"})
    assert r.status_code == 422 and "limit of 2" in r.json()["detail"]

    # Conversations are private to their author.
    mgr = login(org.users["line_manager"])
    assert mgr.get(f"{API}/conversations/{first['conversation_id']}").status_code == 404
    assert mgr.get(f"{API}/conversations").json() == []
    assert mgr.get(f"{API}/runs").status_code == 403

    # Oversight shows who and what happened, not what was said.
    admin = login(org.users["org_admin"])
    page = admin.get(f"{API}/runs").json()
    assert page["total"] == 2
    assert "health" not in str(page) and "One." not in str(page)
    assert admin.get(f"{API}/summary").json()["runs_7d"] == 2

    set_policy(admin, enabled=False)
    r = login(org.users["employee"]).post(f"{API}/ask", json={"instruction": "Hi"})
    assert r.status_code == 403
    with system_session() as db:
        assert db.scalar(select(AuditEvent).where(
            AuditEvent.organisation_id == org.org.id,
            AuditEvent.action == "agents.policy_updated")) is not None

    # Another organisation sees none of it.
    other = make_tenant(n_employees=1)
    o = login(other.users["org_admin"])
    assert o.get(f"{API}/runs").json()["total"] == 0
    with system_session() as db:
        action_ids = [a.id for a in db.scalars(select(AgentAction).where(
            AgentAction.organisation_id == org.org.id))]
    for aid in action_ids:
        assert o.post(f"{API}/actions/{aid}/confirm").status_code == 404
