from sqlalchemy.orm import Session


def begin_immediate(session: Session) -> None:
    """Acquire SQLite's write reservation before invariant-sensitive service reads."""
    connection = session.connection()
    if connection.dialect.name != "sqlite":
        raise RuntimeError("Phase 1 service transactions require SQLite")
    driver_connection = connection.connection.driver_connection
    if not driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
