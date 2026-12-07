from sqlalchemy import Engine, event


def configure_sqlite(dbapi_connection, _connection_record=None) -> None:
    """Apply the Phase 1 SQLite safety and durability settings per connection."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.execute("PRAGMA synchronous=FULL")
        cursor.execute("PRAGMA journal_mode=WAL")
    finally:
        cursor.close()


def configure_sqlite_engine(engine: Engine) -> Engine:
    """Install the shared setup callback for each new SQLite DBAPI connection."""
    if engine.dialect.name == "sqlite" and not event.contains(
        engine, "connect", configure_sqlite
    ):
        event.listen(engine, "connect", configure_sqlite)
    return engine
