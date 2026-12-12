"""Reports: exports, runs and schedules.

What matters: a report shows only what the person's permissions already open, files carry
data and never formulas, figures match the pages they come from, runs are audited and
expire, and a schedule runs with its owner's current permissions, sends a link (never the
data) and runs each slot once.
"""

import csv
import io
import re
import uuid
import zipfile
from datetime import UTC, date, datetime, timedelta
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.database.session import SessionLocal, system_session
from app.models import (
    Application,
    AuditEvent,
    Candidate,
    EmailMessage,
    Employee,
    JobRequisition,
    LeaveAdjustment,
    LeaveRequest,
    LeaveType,
    Notification,
    PerformanceCycle,
    PerformanceReview,
    ReportFile,
    ReportRun,
    ReportSchedule,
    Role,
    User,
    Vacancy,
)
from app.models.enums import (
    ApplicationStage,
    CandidateSource,
    CycleStatus,
    EmploymentStatus,
    EmploymentType,
    LeaveRequestStatus,
    ReportFrequency,
    ReportRunStatus,
    RequisitionStatus,
    ReviewStatus,
    VacancyStatus,
)
from app.services import exports, reports
from app.services import report_catalogue as cat
from app.services.audit import Actor
from app.services.leave import balance_date, compute_balance

R = "/api/v1/reports"
NS = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _tenant_db(t):
    db = SessionLocal()
    db.info["org_id"] = t.org.id
    return db


def _csv(data: bytes) -> list[list[str]]:
    assert data.startswith(b"\xef\xbb\xbf"), "UTF-8 with a byte-order mark, for Excel"
    return list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))


def _xlsx_cells(data: bytes) -> list[list[tuple[str | None, str | None]]]:
    """Each row's cells as (type, text) from the worksheet XML."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert {"[Content_Types].xml", "xl/workbook.xml", "xl/worksheets/sheet1.xml",
                "xl/styles.xml"} <= set(z.namelist())
        for name in z.namelist():
            ElementTree.fromstring(z.read(name))  # every part is well-formed XML
        sheet = ElementTree.fromstring(z.read("xl/worksheets/sheet1.xml"))
    assert not sheet.findall(".//x:f", NS), "no cell is ever a formula"
    rows = []
    for row in sheet.findall(".//x:row", NS):
        cells: dict[int, tuple] = {}
        for c in row.findall("x:c", NS):
            letters = re.match(r"[A-Z]+", c.get("r")).group(0)
            index = 0
            for ch in letters:
                index = index * 26 + ord(ch) - 64
            t = c.find(".//x:t", NS)
            v = c.find("x:v", NS)
            cells[index - 1] = (c.get("t"), t.text if t is not None else
                                (v.text if v is not None else None))
        width = max(cells) + 1 if cells else 0
        rows.append([cells.get(i, (None, None)) for i in range(width)])  # empty cells: blank
    return rows


@pytest.fixture
def org(make_tenant):
    """Six engineers (one with a formula-like job title, one who has left), annual and sick
    leave, an open vacancy with applications, and a review cycle with a rating."""
    t = make_tenant(n_employees=6)
    with system_session() as db:
        emps = db.scalars(select(Employee).where(Employee.organisation_id == t.org.id)
                          .order_by(Employee.employee_number)).all()
        emps[0].job_title = '=HYPERLINK("http://evil.example","x")'
        emps[5].employment_status = EmploymentStatus.TERMINATED
        emps[5].termination_date = date(2026, 3, 31)
        al = LeaveType(organisation_id=t.org.id, code="AL", name="Annual leave",
                       annual_entitlement_days=25)
        sick = LeaveType(organisation_id=t.org.id, code="SK", name="Sick leave",
                         annual_entitlement_days=0, tracks_balance=False)
        db.add_all([al, sick])
        db.flush()
        # Thursday 29 Oct to Tuesday 3 Nov 2026: 4 working days, 2 of them in November.
        db.add(LeaveRequest(organisation_id=t.org.id, employee_id=emps[1].id,
                            leave_type_id=al.id, start_date=date(2026, 10, 29),
                            end_date=date(2026, 11, 3), days=4,
                            status=LeaveRequestStatus.APPROVED, reason="Family wedding"))
        db.add(LeaveRequest(organisation_id=t.org.id, employee_id=emps[2].id,
                            leave_type_id=sick.id, start_date=date(2026, 11, 10),
                            end_date=date(2026, 11, 10), days=0.5, half_day=True,
                            status=LeaveRequestStatus.APPROVED))
        db.add(LeaveRequest(organisation_id=t.org.id, employee_id=emps[2].id,
                            leave_type_id=al.id, start_date=date(2026, 11, 16),
                            end_date=date(2026, 11, 17), days=2,
                            status=LeaveRequestStatus.PENDING))
        db.add(LeaveRequest(organisation_id=t.org.id, employee_id=emps[3].id,
                            leave_type_id=al.id, start_date=date(2026, 11, 20),
                            end_date=date(2026, 11, 20), days=1,
                            status=LeaveRequestStatus.REJECTED))
        db.add(LeaveAdjustment(organisation_id=t.org.id, employee_id=emps[1].id,
                               leave_type_id=al.id, year=date.today().year, days=1.5,
                               reason="Correction", created_by_label="HR"))
        req = JobRequisition(organisation_id=t.org.id, reference="REQ-1", title="Engineer",
                             department_id=t.department.id,
                             employment_type=EmploymentType.FULL_TIME, justification="Growth",
                             status=RequisitionStatus.APPROVED)
        db.add(req)
        db.flush()
        vac = Vacancy(organisation_id=t.org.id, requisition_id=req.id, title="Platform engineer",
                      description="Build things", status=VacancyStatus.OPEN,
                      opened_at=datetime.now(UTC) - timedelta(days=10))
        db.add(vac)
        db.flush()
        for name, stage in (("Zed", "applied"), ("Yan", "interview"), ("Xia", "interview"),
                            ("Wim", "rejected")):
            cand = Candidate(organisation_id=t.org.id, first_name=name, last_name="Candidate",
                             email=f"{name}@example.com", source=CandidateSource.JOB_BOARD)
            db.add(cand)
            db.flush()
            db.add(Application(organisation_id=t.org.id, vacancy_id=vac.id,
                               candidate_id=cand.id, stage=ApplicationStage(stage)))
        cycle = PerformanceCycle(organisation_id=t.org.id, name="2026 year-end",
                                 starts_on=date(2026, 1, 1), ends_on=date(2026, 12, 31),
                                 status=CycleStatus.ACTIVE)
        db.add(cycle)
        db.flush()
        db.add(PerformanceReview(organisation_id=t.org.id, cycle_id=cycle.id,
                                 employee_id=emps[1].id, reviewer_id=emps[0].id,
                                 status=ReviewStatus.COMPLETED, rating=5,
                                 manager_assessment="Exceptional SECRET-ASSESSMENT",
                                 self_submitted_at=datetime(2026, 11, 2, 10, tzinfo=UTC),
                                 manager_submitted_at=datetime(2026, 11, 9, 10, tzinfo=UTC)))
        db.commit()
    t.employees = list(emps)
    return t


def _run(client, key, fmt="csv", **params):
    r = client.post(f"{R}/runs", json={"report_key": key, "format": fmt, "params": params})
    assert r.status_code == 201, r.text
    run = r.json()
    d = client.get(f"{R}/runs/{run['id']}/download")
    assert d.status_code == 200, d.text
    return run, d


# --- Permissions ---------------------------------------------------------------------------

def test_catalogue_follows_permissions(org, login):
    keys = {r["key"] for r in login(org.users["hr_manager"]).get(f"{R}/catalogue").json()}
    assert keys == set(cat.REPORTS)
    assert {r["key"] for r in login(org.users["hr_officer"]).get(f"{R}/catalogue").json()} \
        == set(cat.REPORTS)
    c = login(org.users["line_manager"])
    assert c.get(f"{R}/catalogue").status_code == 403
    assert c.post(f"{R}/runs", json={"report_key": "employees"}).status_code == 403
    # Each report needs its data's own permission on top of reports.run.
    assert [r.key for r in cat.available(frozenset({"reports.run", "leave.read_all"}))] == \
        ["leave_taken", "leave_balances"]
    assert cat.available(frozenset({"leave.read_all"})) == []


# --- Files ---------------------------------------------------------------------------------

def test_employee_list_has_directory_fields_only(org, login):
    c = login(org.users["hr_manager"])
    run, d = _run(c, "employees")
    assert d.headers["content-type"].startswith("text/csv")
    assert d.headers["content-disposition"].startswith("attachment;")
    assert d.headers["cache-control"] == "private, no-store"
    rows = _csv(d.content)
    assert rows[0][:3] == ["Employee number", "First name", "Last name"]
    assert [r[0] for r in rows[1:]] == ["E000", "E001", "E002", "E003", "E004"]  # E005 left
    assert run["row_count"] == 5 and run["status"] == "succeeded"
    text = d.content.decode("utf-8-sig")
    for private in ("private0@example.com", "+44 1", "1990-05-01"):
        assert private not in text
    _, d = _run(c, "employees", include_former=True)
    assert [r[0] for r in _csv(d.content)[1:]][-1] == "E005"
    with system_session() as db:
        actions = {e.action for e in db.scalars(select(AuditEvent).where(
            AuditEvent.organisation_id == org.org.id, AuditEvent.category == "reports"))}
    assert actions == {"reports.generated", "reports.downloaded"}


def test_files_never_carry_formulas(org, login):
    c = login(org.users["hr_manager"])
    _, d = _run(c, "employees")
    cells = {row[4] for row in _csv(d.content)[1:]}
    assert "'=HYPERLINK(\"http://evil.example\",\"x\")" in cells
    _, x = _run(c, "employees", fmt="xlsx")
    assert x.headers["content-type"] == exports.XLSX_TYPE
    rows = _xlsx_cells(x.content)
    assert rows[0][0] == ("inlineStr", "Employee number")
    title = next(r[4] for r in rows[1:] if r[0][1] == "E000")
    assert title == ("inlineStr", '=HYPERLINK("http://evil.example","x")')  # text, not formula
    hire = next(r[9] for r in rows[1:] if r[0][1] == "E000")
    assert hire == (None, str((date(2024, 1, 15) - date(1899, 12, 30)).days))  # a real date


def test_writers_handle_awkward_values():
    cols = [exports.Column("a", "A"), exports.Column("n", "N", "number"),
            exports.Column("d", "D", "date")]
    rows = [["+1 call me", -2.5, date(2026, 1, 2)], ["bell\x07 and ￾", 3.0, None],
            ["@SUM(A1)", None, date(1900, 3, 1)]]
    out = _csv(exports.to_csv(cols, rows))
    assert out[1] == ["'+1 call me", "-2.5", "2026-01-02"]  # numbers aren't touched
    assert out[3][0] == "'@SUM(A1)" and out[2][1] == "3"
    cells = _xlsx_cells(exports.to_xlsx(cols, rows, title="Odd: [title]/with*chars?"))
    assert cells[2][0] == ("inlineStr", "bell and ")  # characters XML can't hold are dropped
    assert cells[1][1] == (None, "-2.5")
    assert exports.sheet_name("Odd: [title]/with*chars?") == "Odd   title  with chars"


# --- Figures -------------------------------------------------------------------------------

def test_leave_taken_counts_only_days_inside_the_period(org, login):
    c = login(org.users["hr_officer"])
    r = c.post(f"{R}/preview", json={"report_key": "leave_taken", "params": {
        "period": "custom", "start": "2026-11-01", "end": "2026-11-30"}})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["total_rows"] == 2  # pending and rejected requests aren't leave taken
    wedding, sick = p["rows"]
    assert wedding[:2] == ["E001", "First1 Last1"]
    assert wedding[4:] == ["2026-10-29", "2026-11-03", "No", 4.0, 2.0]
    assert sick[3:] == ["Sick leave", "2026-11-10", "2026-11-10", "Yes", 0.5, 0.5]
    assert "Family wedding" not in str(p)  # reasons stay out
    assert (p["period_start"], p["period_end"]) == ("2026-11-01", "2026-11-30")


def test_leave_balances_match_the_leave_pages(org, login):
    rows = login(org.users["hr_manager"]).post(f"{R}/preview", json={
        "report_key": "leave_balances"}).json()["rows"]
    with system_session() as db:
        types = {lt.name: lt for lt in db.scalars(select(LeaveType).where(
            LeaveType.organisation_id == org.org.id))}
        year = date.today().year
        through = balance_date(year, reports._today(db, org.org.id))
        checked = 0
        for row in rows:
            emp = db.scalar(select(Employee).where(Employee.organisation_id == org.org.id,
                                                   Employee.employee_number == row[0]))
            b = compute_balance(db, emp, types[row[3]], year, through=through)
            assert row[5:] == [b.entitlement, b.accrued, b.adjustments, b.taken, b.pending,
                               b.available], row
            checked += 1
    assert checked == 5 * 2  # current employees × active leave types


def test_vacancy_and_review_reports_leave_out_people_details(org, login):
    c = login(org.users["hr_manager"])
    p = c.post(f"{R}/preview", json={"report_key": "vacancies"}).json()
    [row] = p["rows"]
    labels = [col["label"] for col in p["columns"]]
    assert row[0] == "Platform engineer" and row[4] == 10
    counts = dict(zip(labels[6:], row[6:], strict=True))
    assert counts == {"Applications": 4, "Applied": 1, "Screening": 0, "Interview": 2,
                      "Offer": 0, "Hired": 0, "Rejected": 1, "Withdrawn": 0}
    assert not re.search(r"Zed|Yan|Xia|Wim|@example\.com", str(p))
    p = c.post(f"{R}/preview", json={"report_key": "reviews", "params": {
        "period": "custom", "start": "2026-01-01", "end": "2026-12-31"}}).json()
    [row] = p["rows"]
    assert row[0] == "2026 year-end" and row[4] == "First0 Last0" and row[5] == "Completed"
    assert row[6:8] == ["2026-11-02", "2026-11-09"]
    assert "SECRET-ASSESSMENT" not in str(p) and 5 not in row  # no assessment, no rating


@pytest.mark.parametrize("key", sorted(cat.REPORTS))
def test_every_report_runs_in_both_formats(org, login, key):
    c = login(org.users["hr_manager"])
    for fmt in ("csv", "xlsx"):
        run, d = _run(c, key, fmt)
        assert run["filename"].endswith(f".{fmt}")
        lines = (_csv(d.content) if fmt == "csv" else _xlsx_cells(d.content))
        assert len(lines) == run["row_count"] + 1  # a header and every row


def test_periods_resolve_from_the_run_date():
    today = date(2026, 3, 15)
    assert cat.resolve_period("this_month", today) == (date(2026, 3, 1), today)
    assert cat.resolve_period("last_month", today) == (date(2026, 2, 1), date(2026, 2, 28))
    assert cat.resolve_period("last_3_months", today) == (date(2025, 12, 1), date(2026, 2, 28))
    assert cat.resolve_period("last_12_months", today) == (date(2025, 3, 1), date(2026, 2, 28))
    assert cat.resolve_period("this_year", today) == (date(2026, 1, 1), today)
    assert cat.resolve_period("last_year", today) == (date(2025, 1, 1), date(2025, 12, 31))
    assert cat.resolve_period("last_month", date(2026, 1, 5)) == (date(2025, 12, 1),
                                                                  date(2025, 12, 31))
    with pytest.raises(Exception, match="after the end"):
        cat.resolve_period("custom", today, date(2026, 3, 2), date(2026, 3, 1))
    with pytest.raises(Exception, match="three years"):
        cat.resolve_period("custom", today, date(2020, 1, 1), date(2026, 1, 1))


def test_parameters_are_checked(org, make_tenant, login):
    c = login(org.users["hr_manager"])

    def ask(key, **params):
        return c.post(f"{R}/preview", json={"report_key": key, "params": params})
    r = ask("absence", period="custom", start="2026-01-01", end="2026-03-31")
    assert r.status_code == 422 and "at most 62 days" in r.json()["detail"]
    assert ask("absence", period="last_12_months").status_code == 422
    assert ask("nope").status_code == 422
    other = make_tenant()
    assert ask("employees", department_id=str(other.department.id)).status_code == 404
    r = ask("employees", department_id=str(org.department.id))
    assert r.json()["title"] == "Employee list, Engineering"


# --- Runs ----------------------------------------------------------------------------------

def test_runs_are_shared_by_permission_and_never_across_organisations(org, make_tenant,
                                                                      login):
    run, _ = _run(login(org.users["hr_manager"]), "leave_taken", period="last_month")
    c = login(org.users["hr_officer"])  # can run leave reports too
    assert run["id"] in {r["id"] for r in c.get(f"{R}/runs").json()}
    assert c.get(f"{R}/runs/{run['id']}/download").status_code == 200
    db = _tenant_db(org)
    try:
        with pytest.raises(Exception, match="not found"):
            reports.get_run(db, frozenset({"reports.run", "employees.read"}),
                            uuid.UUID(run["id"]))
    finally:
        db.close()
    other = make_tenant()
    c = login(other.users["hr_manager"])
    assert c.get(f"{R}/runs/{run['id']}").status_code == 404
    assert c.get(f"{R}/runs/{run['id']}/download").status_code == 404
    assert c.get(f"{R}/runs").json() == []


def test_expired_files_are_deleted_and_the_run_stays(org, login):
    c = login(org.users["hr_manager"])
    run, _ = _run(c, "employees")
    with system_session() as db:
        db.get(ReportRun, uuid.UUID(run["id"])).expires_at = datetime.now(UTC) - timedelta(
            minutes=1)
        db.commit()
    from app.automation.jobs import JOBS
    db = _tenant_db(org)
    try:
        summary, details = JOBS["report_retention"].run(db, Actor.system(org.org.id),
                                                        date.today())
    finally:
        db.close()
    assert details == {"deleted": 1}, summary
    r = c.get(f"{R}/runs/{run['id']}").json()
    assert r["status"] == "expired" and not r["can_download"]
    d = c.get(f"{R}/runs/{run['id']}/download")
    assert d.status_code == 404 and "deleted after 30 days" in d.json()["detail"]
    with system_session() as db:
        assert db.get(ReportFile, uuid.UUID(run["id"])) is None


# --- Schedules -----------------------------------------------------------------------------

def _schedule(client, org, **kw):
    body = {"name": "Monthly leave", "report_key": "leave_taken", "format": "xlsx",
            "params": {"period": "last_month"}, "frequency": "monthly", "day_of_month": 1,
            "hour": 7, "recipient_user_ids": [str(org.users["hr_manager"].id),
                                              str(org.users["hr_officer"].id)]} | kw
    return client.post(f"{R}/schedules", json=body)


def _due(schedule_id, when=None) -> datetime:
    when = when or datetime.now(UTC) - timedelta(minutes=5)
    with system_session() as db:
        db.get(ReportSchedule, schedule_id).next_run_at = when
        db.commit()
    return when


def test_schedule_checks_recipients_and_period(org, login):
    c = login(org.users["hr_officer"])
    r = _schedule(c, org, recipient_user_ids=[str(org.users["line_manager"].id)])
    assert r.status_code == 422 and "can't run the leave taken report" in r.json()["detail"]
    r = _schedule(c, org, params={"period": "custom", "start": "2026-01-01",
                                  "end": "2026-01-31"})
    assert r.status_code == 422 and "moves with it" in r.json()["detail"]
    r = _schedule(c, org, day_of_month=None)
    assert r.status_code == 422
    names = {p["name"] for p in c.get(f"{R}/recipients", params={
        "report_key": "leave_taken"}).json()}
    assert org.users["hr_manager"].full_name in names
    assert org.users["line_manager"].full_name not in names
    r = _schedule(c, org)
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["owner"]["name"] == org.users["hr_officer"].full_name
    local = datetime.fromisoformat(s["next_run_at"]).astimezone(ZoneInfo(s["timezone"]))
    assert (local.day, local.hour, local.minute) == (1, 7, 0)
    assert _schedule(c, org).status_code == 409  # names are unique


def test_scheduled_run_sends_a_link_not_the_data(org, login):
    s = _schedule(login(org.users["hr_officer"]), org).json()
    sid = uuid.UUID(s["id"])
    slot = _due(sid)
    assert reports.run_due(datetime.now(UTC)) == 1
    with system_session() as db:
        sched = db.get(ReportSchedule, sid)
        [run] = db.scalars(select(ReportRun).where(ReportRun.schedule_id == sid)).all()
        assert run.status == ReportRunStatus.SUCCEEDED and run.scheduled_for == slot
        assert run.requested_by_user_id is None and run.format.value == "xlsx"
        assert sorted(run.delivered_to) == sorted([org.users["hr_manager"].full_name,
                                                   org.users["hr_officer"].full_name])
        assert sched.last_run_id == run.id and sched.next_run_at > datetime.now(UTC)
        assert sched.lease_until is None
        notes = db.scalars(select(Notification).where(Notification.category == "reports",
                                                      Notification.organisation_id ==
                                                      org.org.id)).all()
        assert {n.user_id for n in notes} == {org.users["hr_manager"].id,
                                              org.users["hr_officer"].id}
        assert all(n.link == f"/reports?tab=history&run={run.id}" for n in notes)
        emails = db.scalars(select(EmailMessage).where(EmailMessage.category == "reports",
                                                       EmailMessage.organisation_id ==
                                                       org.org.id)).all()
        assert len(emails) == 2
        for e in emails:
            assert "First1" not in e.body_text and "Last1" not in e.body_text
            assert str(run.id) in e.body_text
        audit = db.scalar(select(AuditEvent).where(AuditEvent.entity_id == run.id,
                                                   AuditEvent.action == "reports.generated"))
        assert audit.actor_type.value == "system" and "Monthly leave" in audit.actor_label
    assert reports.run_due(datetime.now(UTC)) == 0  # not due again until next month
    c = login(org.users["hr_manager"])
    assert [r["id"] for r in c.get(f"{R}/runs", params={"schedule_id": str(sid)}).json()] \
        == [str(run.id)]


def test_each_slot_runs_once(org, login):
    s = _schedule(login(org.users["hr_officer"]), org).json()
    sid = uuid.UUID(s["id"])
    slot = _due(sid)
    assert reports.run_schedule(org.org.id, sid, slot, datetime.now(UTC)) == "succeeded"
    assert reports.run_schedule(org.org.id, sid, slot, datetime.now(UTC)) == "skipped"
    _due(sid, slot)  # as if the worker died after producing the run but before moving on
    assert reports.run_schedule(org.org.id, sid, slot, datetime.now(UTC)) == "duplicate"
    with system_session() as db:
        assert len(db.scalars(select(ReportRun).where(ReportRun.schedule_id == sid)).all()) == 1
        assert db.get(ReportSchedule, sid).next_run_at > datetime.now(UTC)


def test_schedule_pauses_when_its_owner_loses_permission(org, login):
    officer = org.users["hr_officer"]
    s = _schedule(login(officer), org).json()
    sid = uuid.UUID(s["id"])
    with system_session() as db:
        user = db.get(User, officer.id)
        user.roles = [db.scalar(select(Role).where(Role.organisation_id == org.org.id,
                                                   Role.key == "employee"))]
        db.commit()
    slot = _due(sid)
    assert reports.run_schedule(org.org.id, sid, slot, datetime.now(UTC)) == "paused"
    with system_session() as db:
        sched = db.get(ReportSchedule, sid)
        assert not sched.is_active and sched.next_run_at is None
        assert "can no longer run the leave taken report" in sched.paused_reason
        assert not db.scalars(select(ReportRun).where(ReportRun.schedule_id == sid)).all()
        note = db.scalar(select(Notification).where(Notification.user_id == officer.id,
                                                    Notification.category == "reports"))
        assert note.title == "Report schedule paused: Monthly leave"
    # Whoever changes it next becomes the owner, and it runs with their permissions.
    c = login(org.users["hr_manager"])
    body = {k: s[k] for k in ("name", "report_key", "format", "params", "frequency",
                              "day_of_month", "hour")}
    r = c.put(f"{R}/schedules/{sid}", json=body | {
        "recipient_user_ids": [str(org.users["hr_manager"].id)]})
    assert r.status_code == 200, r.text
    assert r.json()["owner"]["name"] == org.users["hr_manager"].full_name
    assert r.json()["is_active"] and r.json()["paused_reason"] is None


def test_a_failed_scheduled_run_is_recorded_and_the_owner_told(org, login, monkeypatch):
    s = _schedule(login(org.users["hr_officer"]), org).json()
    sid = uuid.UUID(s["id"])

    def broken(report, ctx):
        raise RuntimeError("database fell over: SELECT * FROM secrets")
    monkeypatch.setattr(cat, "build", broken)
    slot = _due(sid)
    assert reports.run_schedule(org.org.id, sid, slot, datetime.now(UTC)) == "failed"
    with system_session() as db:
        [run] = db.scalars(select(ReportRun).where(ReportRun.schedule_id == sid)).all()
        assert run.status == ReportRunStatus.FAILED
        assert run.error == "Something went wrong producing the report (RuntimeError)."
        assert db.get(ReportSchedule, sid).next_run_at > datetime.now(UTC)
        note = db.scalar(select(Notification).where(
            Notification.user_id == org.users["hr_officer"].id,
            Notification.category == "reports"))
        assert note.title == "Scheduled report failed: Monthly leave"


def test_next_occurrence_follows_local_time():
    tz = ZoneInfo("Europe/London")
    weekly = ReportSchedule(frequency=ReportFrequency.WEEKLY, weekday=0, hour=7)
    # Friday 27 March 2026; the clocks go forward on Sunday 29 March.
    after = datetime(2026, 3, 27, 12, tzinfo=UTC)
    assert reports.next_occurrence(weekly, tz, after) == datetime(2026, 3, 30, 6, tzinfo=UTC)
    monthly = ReportSchedule(frequency=ReportFrequency.MONTHLY, day_of_month=28, hour=0)
    assert reports.next_occurrence(monthly, tz, datetime(2026, 1, 28, 0, 0, tzinfo=UTC)) == \
        datetime(2026, 2, 28, 0, tzinfo=UTC)
    assert reports.next_occurrence(monthly, tz, datetime(2026, 1, 27, 23, tzinfo=UTC)) == \
        datetime(2026, 1, 28, 0, tzinfo=UTC)
