"""Backups: run records feed the metrics, and the rayhr-backup script makes encrypted
backups that restore with their row-level security intact.

The script tests need age, PostgreSQL's client tools and jq, and an empty scratch
database to restore into: set RAYHR_TEST_RESTORE_DATABASE_URL (CI does)."""

import json
import os
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select, text

from app.database.session import system_session
from app.models import BackupRun, Employee
from tests.conftest import RESET_SQL, TEST_DB
from tests.test_observability import _scrape, _value

SCRIPT = Path(__file__).resolve().parents[2] / "infrastructure" / "backup" / "rayhr-backup"
SCRATCH = os.environ.get("RAYHR_TEST_RESTORE_DATABASE_URL", "")
TOOLS = ("age", "age-keygen", "pg_dump", "pg_restore", "psql", "jq", "sha256sum")

needs_scratch = pytest.mark.skipif(
    not SCRATCH, reason="set RAYHR_TEST_RESTORE_DATABASE_URL to an empty scratch database")


def test_backup_runs_feed_the_metrics(client):
    failed_before = _value(_scrape(client), "rayhr_backups_failed_last_day")
    now = datetime.now(UTC)
    with system_session() as db:
        db.add_all([
            BackupRun(kind="backup", status="succeeded", finished_at=now,
                      file_name="rayhr-test.dump.age", size_bytes=12345),
            BackupRun(kind="verify", status="succeeded", finished_at=now - timedelta(days=2)),
            BackupRun(kind="backup", status="failed", finished_at=now, detail="test"),
            # Too old to count as a recent failure.
            BackupRun(kind="backup", status="failed", started_at=now - timedelta(days=2),
                      finished_at=now - timedelta(days=2)),
            # Unfinished runs are neither successes nor failures.
            BackupRun(kind="backup", status="running"),
        ])
        db.commit()
    scraped = _scrape(client)
    assert _value(scraped, "rayhr_backup_last_success_timestamp_seconds") == pytest.approx(
        now.timestamp(), abs=1)
    assert _value(scraped, "rayhr_backup_last_size_bytes") == 12345
    assert _value(scraped, "rayhr_backup_last_verified_timestamp_seconds") >= (
        now - timedelta(days=2)).timestamp() - 1
    assert _value(scraped, "rayhr_backups_failed_last_day") == failed_before + 1


# --- The script ------------------------------------------------------------------------

def _tables(url: str) -> int:
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return conn.scalar(text("SELECT count(*) FROM pg_tables WHERE schemaname = 'public'"))
    finally:
        engine.dispose()


def _reset_scratch() -> None:
    engine = create_engine(SCRATCH)
    try:
        with engine.begin() as conn:  # keeps extensions, as a real restore target has them
            conn.execute(text("SET client_min_messages = warning"))
            conn.execute(text(RESET_SQL))
    finally:
        engine.dispose()


def _run(env: dict[str, str], *args: str, ok: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run([str(SCRIPT), *args], env=env, capture_output=True, text=True,
                            timeout=300)
    if ok:
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode != 0, result.stderr
    return result


def _runs(name: str) -> set[tuple[str, str, str | None]]:
    with system_session() as db:
        return {(r.kind, r.status, r.detail) for r in db.scalars(
            select(BackupRun).where(BackupRun.file_name == name))}


@pytest.fixture
def backup_env(tmp_path: Path):
    missing = [tool for tool in TOOLS if not shutil.which(tool)]
    assert not missing, f"the backup tests need {', '.join(missing)}"
    key = tmp_path / "key.txt"
    subprocess.run(["age-keygen", "-o", str(key)], check=True, capture_output=True)
    public = subprocess.run(["age-keygen", "-y", str(key)], check=True, capture_output=True,
                            text=True).stdout.strip()
    _reset_scratch()
    yield {**os.environ,
           "RAYHR_BACKUP_DATABASE_URL": TEST_DB,
           "RAYHR_BACKUP_DIR": str(tmp_path / "backups"),
           "RAYHR_BACKUP_AGE_RECIPIENTS": public,
           "RAYHR_BACKUP_AGE_IDENTITY_FILE": str(key)}
    _reset_scratch()


@needs_scratch
def test_backup_restores_with_tenant_isolation(backup_env, make_tenant, tmp_path):
    tenant, other = make_tenant(n_employees=4), make_tenant(n_employees=2)
    _run(backup_env, "create")

    [backup] = (tmp_path / "backups").glob("rayhr-*.dump.age")
    assert backup.read_bytes().startswith(b"age-encryption.org/v1")  # never a plain dump
    assert backup.stat().st_mode & 0o077 == 0  # readable by its owner only
    manifest = json.loads(Path(f"{backup}.json").read_text())
    with system_session() as db:
        assert manifest["schema_revision"] == db.scalar(
            text("SELECT version_num FROM alembic_version"))
        assert manifest["row_counts"]["employees"] == db.scalar(
            select(func.count()).select_from(Employee))
        assert manifest["forced_rls_tables"] == db.scalar(text(
            "SELECT count(*) FROM pg_class WHERE relforcerowsecurity"))
    assert manifest["encrypted"] is True and manifest["recipients"] == [
        backup_env["RAYHR_BACKUP_AGE_RECIPIENTS"]]
    assert _runs(backup.name) == {("backup", "succeeded", None)}

    # The restore check restores into the scratch database, compares, then empties it.
    _run(backup_env, "verify", "latest", SCRATCH)
    assert ("verify", "succeeded", "restored and checked") in _runs(backup.name)
    assert _tables(SCRATCH) == 0

    # A real restore. Row-level security is back on afterwards: as the application role,
    # each organisation sees only its own employees.
    _run(backup_env, "restore", str(backup), SCRATCH, "--yes")
    engine = create_engine(SCRATCH)
    try:
        with engine.begin() as conn:
            assert conn.scalar(text("SELECT count(*) FROM employees")) == 0
            for org, expected in ((tenant.org.id, 4), (other.org.id, 2)):
                conn.execute(text("SELECT set_config('app.current_org_id', :org, true)"),
                             {"org": str(org)})
                orgs = conn.scalars(text("SELECT DISTINCT organisation_id FROM employees")).all()
                assert orgs == [org]
                assert conn.scalar(text("SELECT count(*) FROM employees")) == expected
    finally:
        engine.dispose()

    # Restoring over data needs --clean; a restore check needs an empty database.
    assert "add --clean" in _run(backup_env, "restore", str(backup), SCRATCH, "--yes",
                                 ok=False).stderr
    assert "isn't empty" in _run(backup_env, "verify", str(backup), SCRATCH, ok=False).stderr
    _run(backup_env, "restore", str(backup), SCRATCH, "--yes", "--clean")
    assert "add --yes" in _run(backup_env, "restore", str(backup), SCRATCH, ok=False).stderr


@needs_scratch
def test_backup_refusals_and_failures_are_recorded(backup_env, tmp_path):
    backups = tmp_path / "backups"
    # Backups hold personal data: no recipients, no backup.
    refused = _run({**backup_env, "RAYHR_BACKUP_AGE_RECIPIENTS": ""}, "create", ok=False)
    assert "RAYHR_BACKUP_AGE_RECIPIENTS" in refused.stderr
    assert not list(backups.glob("*"))

    # A failing dump is recorded and leaves no partial file behind.
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "pg_dump").write_text(
        "#!/bin/sh\n"
        '[ "$1" = --version ] && echo "pg_dump (PostgreSQL) $FAKE_PG_VERSION" && exit 0\n'
        "echo 'pg_dump: error: simulated' >&2\nexit 1\n")
    (fake / "pg_dump").chmod(0o755)

    def last_backup_run() -> BackupRun:
        with system_session() as db:
            return db.scalars(select(BackupRun).where(BackupRun.kind == "backup")
                              .order_by(BackupRun.started_at.desc()).limit(1)).one()

    faked = {**backup_env, "PATH": f"{fake}:{os.environ['PATH']}", "FAKE_PG_VERSION": "9.6"}
    _run(faked, "create", ok=False)
    assert not list(backups.glob("*"))
    failed = last_backup_run()
    assert failed.status == "failed" and failed.finished_at and "backup failed" in failed.detail

    # A pg_dump newer than the server would write an archive the server's own pg_restore
    # can't read, so it isn't used.
    newer = _run({**faked, "FAKE_PG_VERSION": "99.1"}, "create", ok=False)
    assert "pg_dump 99 is newer than the database server" in newer.stderr
    assert "newer than the database server" in last_backup_run().detail
    assert not list(backups.glob("*"))

    # A changed backup fails its checksum, and the failed restore check is recorded.
    _run(backup_env, "create")
    [backup] = backups.glob("rayhr-*.dump.age")
    with backup.open("ab") as f:
        f.write(b"x")
    assert "checksum mismatch" in _run(backup_env, "verify", str(backup), SCRATCH,
                                       ok=False).stderr
    assert ("verify", "failed", f"checksum mismatch: {backup.name} is damaged or was changed"
            ) in _runs(backup.name)
    assert _tables(SCRATCH) == 0
