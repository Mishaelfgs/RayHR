"""Engine/session management with per-transaction tenant context.

Every transaction opened by a session that carries ``session.info["org_id"]`` runs
``set_config('app.current_org_id', <org>, true)`` first. Postgres Row-Level Security
policies on tenant tables use that setting, so even a buggy query that forgets its
``organisation_id`` filter cannot read another organisation's rows.

``session.info["rls_bypass"] = True`` is reserved for trusted system code paths
(authentication lookups, seeding, migrations) and is never derived from user input.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

engine = create_engine(get_settings().database_url, pool_pre_ping=True, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@event.listens_for(Session, "after_begin")
def _apply_tenant_context(session: Session, transaction, connection) -> None:  # noqa: ANN001
    org_id = session.info.get("org_id")
    bypass = "on" if session.info.get("rls_bypass") else "off"
    connection.execute(
        text(
            "SELECT set_config('app.current_org_id', :org, true),"
            " set_config('app.rls_bypass', :bypass, true)"
        ),
        {"org": str(org_id) if org_id else "", "bypass": bypass},
    )


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def system_session() -> Iterator[Session]:
    """A session that bypasses RLS. Only for trusted, non-request system code."""
    db = SessionLocal()
    db.info["rls_bypass"] = True
    try:
        yield db
    finally:
        db.close()
