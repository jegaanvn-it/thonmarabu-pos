from sqlalchemy import create_engine, event, text
from sqlalchemy.pool import NullPool

from app.database.session import engine as application_engine
from app.database.sqlite_pragmas import configure_sqlite_engine


def test_application_engine_registers_shared_sqlite_connection_setup():
    from app.database.sqlite_pragmas import configure_sqlite

    assert event.contains(application_engine, "connect", configure_sqlite)


def test_shared_sqlite_pragmas_are_applied_on_every_fresh_connection(tmp_path):
    database_path = tmp_path / "pragma-check.db"
    engine = create_engine(
        f"sqlite+pysqlite:///{database_path.as_posix()}",
        poolclass=NullPool,
    )
    configure_sqlite_engine(engine)

    try:
        for _ in range(2):
            with engine.connect() as connection:
                assert connection.scalar(text("PRAGMA foreign_keys")) == 1
                assert connection.scalar(text("PRAGMA journal_mode")).lower() == "wal"
                assert connection.scalar(text("PRAGMA synchronous")) == 2
                assert connection.scalar(text("PRAGMA busy_timeout")) == 30000
    finally:
        engine.dispose()
