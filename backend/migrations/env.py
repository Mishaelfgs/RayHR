from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool, text

import app.models  # noqa: F401  (registers tables)
from app.core.config import get_settings
from app.database.base import Base

config = context.config
if config.config_file_name is not None:
    # Keep loggers created before migrations run (the API's, when tests migrate in-process).
    fileConfig(config.config_file_name, disable_existing_loggers=False)

config.set_main_option("sqlalchemy.url", get_settings().database_url.replace("%", "%%"))
target_metadata = Base.metadata

# Held for the whole run, so two processes upgrading at once (a migrate job and an API
# container, or two replicas) take turns: the second sees the first's revision and has
# nothing to do. Any constant works; this one spells "RAYHRMIG" in hex.
MIGRATION_LOCK_KEY = 0x524159_48524D4947


def run_migrations_offline() -> None:
    context.configure(url=config.get_main_option("sqlalchemy.url"),
                      target_metadata=target_metadata, literal_binds=True,
                      compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}), prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        # A session lock outlives the transaction that took it, and NullPool really closes
        # this connection when the block ends, which releases it, error or not.
        connection.execute(text("SELECT pg_advisory_lock(:k)"), {"k": MIGRATION_LOCK_KEY})
        connection.commit()
        context.configure(connection=connection, target_metadata=target_metadata,
                          compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
