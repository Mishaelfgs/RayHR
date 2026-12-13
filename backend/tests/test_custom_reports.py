"""Custom reports: a standard report's rows, narrowed and rearranged.

What matters: a custom report can never show more than its standard report (it starts
from that report's rows and can only name its columns), filters and totals are worked out
exactly, a private report stays private and a shared one can be run but not changed by
others, and schedules run the definition as it is when they run.
"""
# ruff: noqa: F811

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select

from app.core.errors import BusinessRuleError, NotFoundError
from app.database.session import system_session
from app.models import AuditEvent, CustomReport, Notification, ReportRun, ReportSchedule, User
from app.models.enums import ActorType, ReportRunStatus
from app.schemas.reports import CustomSpec
from app.services import report_builder as builder
from app.services import reports
from app.services.audit import Actor
from app.services.exports import Column

# The reports tests' data: importing the fixture makes it available here, so the test
# arguments named ``org`` look like redefinitions to the linter.
from tests.test_reports import R, _csv, _due, _tenant_db, _xlsx_cells, org  # noqa: F401

TODAY = date(2026, 12, 12)


@dataclass(frozen=True)
class FakeReport:
    name: str
    columns: tuple[Column, ...]


PEOPLE = FakeReport("People", (
    Column("name", "Name"), Column("team", "Team"), Column("joined", "Joined", "date"),
    Column("days", "Days", "number"), Column("visits", "Visits", "integer")))
ROWS = [
    ["Ada", "Platform", date(2026, 12, 1), 1.0, 3],
    ["bea", "platform", date(2025, 6, 30), 2.0, None],
    ["Cy", None, date(2026, 11, 20), 2.0, 5],
    ["Dee", "Data", None, None, 1],
]


def spec(**kw) -> CustomSpec:
    return builder.normalise(PEOPLE, CustomSpec.model_validate(kw))


def run(**kw):
    return builder.apply(PEOPLE, spec(**kw), [list(r) for r in ROWS], TODAY)


def names(built) -> list:
    return [r[0] for r in built.rows]


# --- The building blocks -------------------------------------------------------------------

def test_filters_are_exact_and_ignore_case():
    f = lambda **x: names(run(columns=["name"], filters=[x]))  # noqa: E731
    assert f(column="team", op="is", value=["PLATFORM"]) == ["Ada", "bea"]
    # Blanks match the negative tests: a person with no team isn't "in Platform".
    assert f(column="team", op="is_not", value=["platform"]) == ["Cy", "Dee"]
    assert f(column="team", op="contains", value="ATA") == ["Dee"]
    assert f(column="team", op="empty") == ["Cy"]
    assert f(column="days", op="ge", value=2) == ["bea", "Cy"]
    assert f(column="days", op="ne", value=2) == ["Ada", "Dee"]
    assert f(column="visits", op="lt", value="4") == ["Ada", "Dee"]  # typed as a number
    assert f(column="joined", op="on_or_after", value="2026-11-20") == ["Ada", "Cy"]
    assert f(column="joined", op="last_days", value=30) == ["Ada", "Cy"]  # from the run date
    assert f(column="joined", op="next_days", value=30) == []
    # Every filter must match.
    built = run(columns=["name"], filters=[{"column": "days", "op": "eq", "value": 2},
                                           {"column": "team", "op": "not_empty"}])
    assert names(built) == ["bea"]


def test_columns_and_sorting():
    built = run(columns=["visits", "name"], sort=[{"column": "visits", "descending": True}])
    assert [c.key for c in built.columns] == ["visits", "name"]
    assert built.rows == [[5, "Cy"], [3, "Ada"], [1, "Dee"], [None, "bea"]]  # blanks last
    built = run(columns=["name", "days"], sort=[{"column": "days"}, {"column": "name",
                                                                      "descending": True}])
    assert names(built) == ["Ada", "Cy", "bea", "Dee"]
    assert names(run(columns=["name"], sort=[{"column": "name"}])) == ["Ada", "bea", "Cy",
                                                                        "Dee"]


def test_summaries_count_and_total_exactly():
    built = run(group_by=[{"column": "team"}], totals=[
        {"column": "days", "fn": "sum"}, {"column": "visits", "fn": "sum"},
        {"column": "days", "fn": "avg"}, {"column": "joined", "fn": "min"}])
    assert [c.label for c in built.columns] == ["Team", "Rows", "Total days", "Total visits",
                                                "Average days", "Earliest joined"]
    assert [c.kind for c in built.columns] == ["text", "integer", "number", "integer",
                                               "number", "date"]
    # Groups are exact values, so two spellings are two groups (a filter ignores case, a
    # grouping shows what's there). Text sorts ignoring case; blanks come last.
    assert built.rows == [["Data", 1, 0.0, 1, None, None],
                          ["Platform", 1, 1.0, 3, 1.0, date(2026, 12, 1)],
                          ["platform", 1, 2.0, 0, 2.0, date(2025, 6, 30)],
                          [None, 1, 2.0, 5, 2.0, date(2026, 11, 20)]]
    by_month = run(group_by=[{"column": "joined", "by": "month"}],
                   sort=[{"column": "rows", "descending": True}])
    assert by_month.columns[0].label == "Joined (month)"
    assert by_month.rows[-1] == [None, 1]
    by_year = run(group_by=[{"column": "joined", "by": "year"}])
    assert by_year.rows == [[2025, 1], [2026, 2], [None, 1]]
    # Averages round half-up to two places; a summary with no grouping is one row.
    rows = [["a", None, None, 0.125, 1], ["b", None, None, 0.0, 2]]
    built = builder.apply(PEOPLE, spec(totals=[{"column": "days", "fn": "avg"},
                                               {"column": "visits", "fn": "avg"}]),
                          rows, TODAY)
    assert built.rows == [[2, 0.06, 1.5]]
    rows = [["a", None, None, 0.005, 1], ["b", None, None, 0.0, 1], ["c", None, None, 0.0, 1]]
    assert builder.apply(PEOPLE, spec(totals=[{"column": "days", "fn": "sum"}]), rows,
                         TODAY).rows == [[3, 0.01]]
    assert builder.apply(PEOPLE, spec(totals=[{"column": "visits", "fn": "max"}]), [],
                         TODAY).rows == [[0, None]]


def test_definitions_are_checked():
    bad = [
        ({"columns": ["salary"]}, "has no column 'salary'"),
        ({"columns": []}, "at least one column"),
        ({"columns": ["name", "name"]}, "each column once"),
        ({"columns": ["name"], "filters": [{"column": "days", "op": "contains",
                                            "value": "1"}]}, "can't be filtered"),
        ({"columns": ["name"], "filters": [{"column": "days", "op": "gt"}]}, "Give a number"),
        ({"columns": ["name"], "filters": [{"column": "joined", "op": "on_or_after",
                                            "value": "soon"}]}, "Give a date"),
        ({"columns": ["name"], "filters": [{"column": "joined", "op": "last_days",
                                            "value": 0}]}, "number of days"),
        ({"columns": ["name"], "filters": [{"column": "team", "op": "is", "value": [" "]}]},
         "at least one value"),
        ({"totals": [{"column": "name", "fn": "max"}]}, "is text"),
        ({"totals": [{"column": "joined", "fn": "sum"}]}, "isn't a number"),
        ({"group_by": [{"column": "team", "by": "month"}]}, "Only dates"),
        ({"columns": ["name"], "sort": [{"column": "days"}]}, "a column the report shows"),
        ({"group_by": [{"column": "team"}], "sort": [{"column": "name"}]}, "a grouping"),
    ]
    for body, message in bad:
        with pytest.raises(BusinessRuleError, match=message):
            spec(**body)
    tidy = spec(columns=["name"], filters=[
        {"column": "team", "op": "is", "value": ["  Data ", "Data", "Platform"]},
        {"column": "team", "op": "empty", "value": "ignored"},
        {"column": "visits", "op": "eq", "value": "5"}])
    assert [f.value for f in tidy.filters] == [["Data", "Platform"], None, 5]


# --- Saving and running --------------------------------------------------------------------

def _body(**kw):
    return {"name": "Who's on the platform team", "report_key": "employees",
            "spec": {"columns": ["employee_number", "last_name", "status"],
                     "filters": [{"column": "status", "op": "is", "value": ["active"]}],
                     "sort": [{"column": "employee_number", "descending": True}]},
            "params": {}} | kw


def test_save_preview_and_run(org, login):
    officer = org.users["hr_officer"]
    c = login(officer)
    # Preview before saving: the chosen columns, filtered and sorted.
    p = c.post(f"{R}/preview", json={"report_key": "employees",
                                     "spec": _body()["spec"]}).json()
    assert [col["label"] for col in p["columns"]] == ["Employee number", "Last name", "Status"]
    assert [r[0] for r in p["rows"]] == ["E004", "E003", "E002", "E001", "E000"]
    assert p["title"] == "Employee list (your version)"
    # Running needs it saved.
    r = c.post(f"{R}/runs", json={"report_key": "employees", "spec": _body()["spec"]})
    assert r.status_code == 422 and "Save the custom report" in r.json()["detail"]
    r = c.post(f"{R}/custom", json=_body(description="  For the quarterly review  "))
    assert r.status_code == 201, r.text
    saved = r.json()
    assert saved["owner"]["name"] == officer.full_name and saved["can_edit"]
    assert not saved["shared"] and saved["description"] == "For the quarterly review"
    assert saved["report_name"] == "Employee list" and saved["schedules"] == []
    assert c.post(f"{R}/custom", json=_body(name="WHO'S ON THE PLATFORM TEAM")).status_code \
        == 409  # names are unique, ignoring case
    run = c.post(f"{R}/runs", json={"report_key": "employees", "format": "csv",
                                    "custom_report_id": saved["id"],
                                    "params": {"include_former": True}}).json()
    assert run["title"] == "Who's on the platform team" and run["row_count"] == 5
    assert run["report_name"] == "Who's on the platform team"
    assert run["custom_report"] == {"id": saved["id"], "name": saved["name"]}
    rows = _csv(c.get(f"{R}/runs/{run['id']}/download").content)
    assert rows[0] == ["Employee number", "Last name", "Status"]
    assert all(len(r) == 3 for r in rows) and "E005" not in {r[0] for r in rows}  # has left
    assert [x["id"] for x in c.get(f"{R}/runs", params={
        "custom_report_id": saved["id"]}).json()] == [run["id"]]
    with system_session() as db:
        audit = db.scalar(select(AuditEvent).where(
            AuditEvent.entity_id == uuid.UUID(run["id"]),
            AuditEvent.action == "reports.generated"))
        assert audit.details["custom_report"]["name"] == saved["name"]
        assert audit.details["custom_report"]["spec"]["columns"] == _body()["spec"]["columns"]
        assert db.scalar(select(AuditEvent).where(
            AuditEvent.entity_id == uuid.UUID(saved["id"]),
            AuditEvent.action == "reports.custom_created")) is not None
    # Changing it: a report keeps the standard report it was built on.
    r = c.put(f"{R}/custom/{saved['id']}", json=_body(report_key="leave_taken"))
    assert r.status_code == 422 and "keeps the standard report" in r.json()["detail"]
    r = c.put(f"{R}/custom/{saved['id']}", json=_body(spec={"columns": ["last_name"]},
                                                      shared=True))
    assert r.status_code == 200 and r.json()["shared"]
    assert c.delete(f"{R}/custom/{saved['id']}").status_code == 204
    # The run stays in the history, under its own title.
    kept = c.get(f"{R}/runs/{run['id']}").json()
    assert kept["title"] == "Who's on the platform team" and kept["custom_report"] is None


def test_never_more_than_the_standard_report(org, login):
    c = login(org.users["hr_officer"])
    # Only the standard report's columns exist: no reasons, ratings or personal details.
    for key, column in (("employees", "date_of_birth"), ("employees", "personal_email"),
                        ("leave_taken", "reason"), ("reviews", "rating"),
                        ("vacancies", "candidate")):
        r = c.post(f"{R}/custom", json=_body(report_key=key, spec={"columns": [column]}))
        assert r.status_code == 422 and f"has no column '{column}'" in r.json()["detail"]
    # Every column of the standard report gives exactly the standard report's rows.
    [leave] = [r for r in c.get(f"{R}/catalogue").json() if r["key"] == "leave_taken"]
    everything = {"columns": [col["key"] for col in leave["columns"]]}
    params = {"period": "custom", "start": "2026-10-01", "end": "2026-11-30"}
    standard = c.post(f"{R}/preview", json={"report_key": "leave_taken", "params": params})
    custom = c.post(f"{R}/preview", json={"report_key": "leave_taken", "params": params,
                                          "spec": everything})
    assert custom.json()["rows"] == standard.json()["rows"] and standard.json()["rows"]
    # A line manager can't run reports at all, custom or not.
    saved = c.post(f"{R}/custom", json=_body(shared=True)).json()
    c = login(org.users["line_manager"])
    assert c.get(f"{R}/custom").status_code == 403
    assert c.post(f"{R}/preview", json={"report_key": "employees",
                                        "custom_report_id": saved["id"]}).status_code == 403


def test_summaries_through_the_api(org, login):
    c = login(org.users["hr_manager"])
    params = {"period": "custom", "start": "2026-10-01", "end": "2026-11-30"}
    body = _body(name="Leave by type", report_key="leave_taken", params=params, spec={
        "group_by": [{"column": "leave_type"}],
        "totals": [{"column": "days_in_period", "fn": "sum"}],
        "sort": [{"column": "sum_days_in_period", "descending": True}]})
    saved = c.post(f"{R}/custom", json=body).json()
    assert saved["params"] == params
    run = c.post(f"{R}/runs", json={"report_key": "leave_taken", "format": "xlsx",
                                    "custom_report_id": saved["id"], "params": params}).json()
    cells = _xlsx_cells(c.get(f"{R}/runs/{run['id']}/download").content)
    assert [t for _, t in cells[0]] == ["Leave type", "Rows", "Total days in period"]
    assert cells[1] == [("inlineStr", "Annual leave"), (None, "1"), (None, "4")]
    assert cells[2] == [("inlineStr", "Sick leave"), (None, "1"), (None, "0.5")]
    # Headcount adds its own "All departments" rows; a summary leaves them out, so its
    # total is the organisation's headcount, not double it.
    head = c.post(f"{R}/preview", json={"report_key": "headcount"}).json()
    standard = {r[0]: r[2] for r in head["rows"] if r[1] == "All departments"}
    summary = c.post(f"{R}/preview", json={"report_key": "headcount", "spec": {
        "group_by": [{"column": "month"}],
        "totals": [{"column": "headcount", "fn": "sum"}]}}).json()
    assert {r[0]: r[2] for r in summary["rows"]} == standard
    plain = c.post(f"{R}/preview", json={"report_key": "headcount", "spec": {
        "columns": ["month", "department", "headcount"]}}).json()
    assert any(r[1] == "All departments" for r in plain["rows"])  # kept when not summing


def test_private_shared_and_taking_over(org, make_tenant, login):
    officer, manager = org.users["hr_officer"], org.users["hr_manager"]
    c = login(officer)
    private = c.post(f"{R}/custom", json=_body()).json()
    shared = c.post(f"{R}/custom", json=_body(name="Team list", shared=True)).json()
    c = login(manager)
    assert [x["name"] for x in c.get(f"{R}/custom").json()] == ["Team list"]
    assert c.get(f"{R}/custom/{private['id']}").status_code == 404
    assert c.post(f"{R}/runs", json={"report_key": "employees",
                                     "custom_report_id": private["id"]}).status_code == 404
    seen = c.get(f"{R}/custom/{shared['id']}").json()
    assert not seen["can_edit"] and seen["owner"]["name"] == officer.full_name
    assert c.post(f"{R}/runs", json={"report_key": "employees",
                                     "custom_report_id": shared["id"]}).status_code == 201
    r = c.put(f"{R}/custom/{shared['id']}", json=_body(name="Mine now", shared=True))
    assert r.status_code == 403 and "Save a copy" in r.json()["detail"]
    assert c.delete(f"{R}/custom/{shared['id']}").status_code == 403
    # A copy is a report of your own.
    copy = c.post(f"{R}/custom", json=_body(name="Copy of Team list")).json()
    assert copy["can_edit"] and copy["owner"]["name"] == manager.full_name
    # When the owner leaves, anyone it's shared with can take it over.
    with system_session() as db:
        db.get(User, officer.id).is_active = False
        db.commit()
    assert c.get(f"{R}/custom/{shared['id']}").json()["can_edit"]
    r = c.put(f"{R}/custom/{shared['id']}", json=_body(name="Team list", shared=True))
    assert r.status_code == 200 and r.json()["owner"]["name"] == manager.full_name
    # Their private report stays private, and nothing crosses organisations.
    assert c.get(f"{R}/custom/{private['id']}").status_code == 404
    other = make_tenant()
    c = login(other.users["hr_manager"])
    assert c.get(f"{R}/custom").json() == []
    assert c.get(f"{R}/custom/{shared['id']}").status_code == 404
    # Seeing one also needs the permission for its standard report's data.
    db = _tenant_db(org)
    try:
        actor = Actor(ActorType.USER, manager.id, manager.full_name, org.org.id)
        assert reports.list_custom(db, actor, frozenset({"reports.run", "leave.read_all"})) \
            == []
        with pytest.raises(NotFoundError):
            reports.get_custom(db, actor, frozenset({"reports.run", "leave.read_all"}),
                               uuid.UUID(shared["id"]))
    finally:
        db.close()


# --- Schedules -----------------------------------------------------------------------------

def _schedule(c, org, custom_id, **kw):
    body = {"name": "Monthly team list", "report_key": "employees", "format": "csv",
            "params": {}, "frequency": "monthly", "day_of_month": 1, "hour": 7,
            "recipient_user_ids": [str(org.users["hr_manager"].id)],
            "custom_report_id": custom_id} | kw
    return c.post(f"{R}/schedules", json=body)


def test_a_schedule_runs_the_custom_report(org, login):
    c = login(org.users["hr_officer"])
    saved = c.post(f"{R}/custom", json=_body(shared=True)).json()
    r = _schedule(c, org, saved["id"])
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["custom_report"]["name"] == saved["name"] and s["report_name"] == saved["name"]
    assert c.get(f"{R}/custom/{saved['id']}").json()["schedules"] == [
        {"id": s["id"], "name": "Monthly team list"}]
    # It can't be deleted while a schedule runs it.
    r = c.delete(f"{R}/custom/{saved['id']}")
    assert r.status_code == 409 and "'Monthly team list' runs this report" in r.json()["detail"]
    # The schedule runs the definition as it is when it runs.
    assert c.put(f"{R}/custom/{saved['id']}", json=_body(
        shared=True, spec={"columns": ["last_name"]})).status_code == 200
    sid = uuid.UUID(s["id"])
    assert reports.run_schedule(org.org.id, sid, _due(sid), datetime.now(UTC)) == "succeeded"
    with system_session() as db:
        [run] = db.scalars(select(ReportRun).where(ReportRun.schedule_id == sid)).all()
        assert run.custom_report_id == uuid.UUID(saved["id"]) and run.title == saved["name"]
    c = login(org.users["hr_manager"])
    rows = _csv(c.get(f"{R}/runs/{run.id}/download").content)
    assert rows[0] == ["Last name"] and len(rows) == 6


def test_a_schedule_pauses_or_fails_with_the_reason(org, login):
    officer, manager = org.users["hr_officer"], org.users["hr_manager"]
    c = login(officer)
    saved = c.post(f"{R}/custom", json=_body(shared=True)).json()
    c = login(manager)
    sid = uuid.UUID(_schedule(c, org, saved["id"]).json()["id"])
    # Its owner made the report private: the manager's schedule can't see it any more.
    c = login(officer)
    assert c.put(f"{R}/custom/{saved['id']}", json=_body(shared=False)).status_code == 200
    assert reports.run_schedule(org.org.id, sid, _due(sid), datetime.now(UTC)) == "paused"
    with system_session() as db:
        sched = db.get(ReportSchedule, sid)
        assert "is no longer shared with" in sched.paused_reason
        sched.is_active = True
        # A definition that no longer fits its standard report fails, and says why.
        db.get(CustomReport, uuid.UUID(saved["id"])).shared = True
        db.get(CustomReport, uuid.UUID(saved["id"])).spec = {"columns": ["salary"]}
        db.commit()
    assert reports.run_schedule(org.org.id, sid, _due(sid), datetime.now(UTC)) == "failed"
    with system_session() as db:
        run = db.scalar(select(ReportRun).where(ReportRun.schedule_id == sid,
                                                ReportRun.status == ReportRunStatus.FAILED))
        assert "can't run as it is" in run.error and "salary" in run.error
        assert run.custom_report_id == uuid.UUID(saved["id"])
        note = db.scalar(select(Notification).where(
            Notification.user_id == manager.id,
            Notification.title == "Scheduled report failed: Monthly team list"))
        assert note is not None
