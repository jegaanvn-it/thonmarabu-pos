from pathlib import Path

from sqlalchemy import create_engine  # type: ignore[import-not-found]
from sqlalchemy.orm import sessionmaker  # type: ignore[import-not-found]

from app.core.config import settings
from app.database.sqlite_pragmas import configure_sqlite_engine


def create_engine_for_database(database_path: Path | None = None):
    database_url = (
        settings.database_url
        if database_path is None
        else f"sqlite+pysqlite:///{database_path.expanduser().resolve().as_posix()}"
    )
    return configure_sqlite_engine(
        create_engine(
            database_url,
            connect_args={
                "check_same_thread": False,
                "timeout": 30,
            },
            future=True,
        )
    )


def create_session_factory(database_path: Path | None = None):
    selected_engine = create_engine_for_database(database_path)
    return sessionmaker(
        bind=selected_engine,
        autoflush=False,
        expire_on_commit=False,
    )


engine = create_engine_for_database()

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
)
