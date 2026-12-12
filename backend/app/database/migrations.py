"""Whether the database schema matches the migrations this code was built with."""

import logging
from functools import lru_cache
from pathlib import Path
from typing import Literal

from sqlalchemy import text

log = logging.getLogger("rayhr.migrations")
MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"

SchemaState = Literal["current", "behind", "ahead", "unchecked"]


@lru_cache
def _script():  # noqa: ANN202
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    logging.getLogger("alembic").setLevel(logging.WARNING)  # no plugin chatter in API logs
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    return ScriptDirectory.from_config(cfg)


CURRENT_REVISIONS = text("SELECT version_num FROM alembic_version")


def schema_state(current: set[str] | None = None) -> SchemaState:
    """``behind``: migrations this code needs haven't run, so it shouldn't take traffic.
    ``ahead``: a newer release has migrated already (a rolling deploy); still served,
    because migrations are written to keep the previous release working.

    ``current`` is the database's revisions; read through the app's session if omitted."""
    try:
        script = _script()
        heads = set(script.get_heads())
    except Exception:  # noqa: BLE001 - migrations not shipped with this build
        return "unchecked"
    if current is None:
        from app.database.session import SessionLocal

        with SessionLocal() as db:
            current = set(db.scalars(CURRENT_REVISIONS).all())
    if current == heads:
        return "current"
    known = {r.revision for r in script.walk_revisions()}
    if current - known:
        return "ahead"
    return "behind"
