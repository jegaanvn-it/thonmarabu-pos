from logging.config import fileConfig

from alembic import context  # pyright: ignore[reportMissingImports]
from sqlalchemy import engine_from_config, pool  # pyright: ignore[reportMissingImports]

import app.models  # noqa: F401  # Register model metadata for Alembic autogenerate.
from app.database.base import Base
from app.database.selection import get_database_path
from app.database.sqlite_pragmas import configure_sqlite_engine

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# Honour a URL supplied by a disposable migration/startup test. When Alembic is
# run directly, use the application database configured for this installation.
configured_url = config.get_main_option("sqlalchemy.url")
database_url = (
    configured_url
    if configured_url and configured_url.startswith("sqlite")
    else f"sqlite+pysqlite:///{get_database_path().resolve().as_posix()}"
)
config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))

# A direct Alembic invocation against a new LocalAppData path must have a parent
# directory before SQLite opens it. Application startup also creates this folder,
# but migration tests and explicit CLI upgrades can invoke env.py independently.
if not (configured_url and configured_url.startswith("sqlite")):
    get_database_path().parent.mkdir(parents=True, exist_ok=True)


def run_migrations_offline() -> None:
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    configure_sqlite_engine(connectable)

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )

        with context.begin_transaction():
            context.run_migrations()

    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
