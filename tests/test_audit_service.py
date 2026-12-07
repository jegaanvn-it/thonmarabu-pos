from sqlalchemy import event, select, text
from sqlalchemy.exc import IntegrityError

from app import models
from app.services import audit_service


def test_audit_log_appends_and_verifies_hash_chain(stage5_session):
    audit_service.log(
        stage5_session,
        user_id=None,
        action="login_failed",
        entity="users",
        entity_id="CASH001",
        old_value=None,
        new_value={"attempts": 1},
        reason="Invalid credentials",
    )
    audit_service.log(
        stage5_session,
        user_id=None,
        action="login_failed",
        entity="users",
        entity_id="CASH001",
        old_value={"attempts": 1},
        new_value={"attempts": 2},
        reason="Invalid credentials",
    )

    rows = stage5_session.scalars(select(models.AuditLog).order_by(models.AuditLog.id)).all()
    assert len(rows) == 2
    assert rows[0].prev_hash == audit_service.GENESIS_HASH
    assert rows[1].prev_hash == rows[0].row_hash
    assert audit_service.verify_chain(stage5_session) is None


def test_prev_hash_read_is_serialized_after_begin_immediate(stage5_session):
    statements = []
    engine = stage5_session.get_bind()

    def record_statement(_connection, _cursor, statement, _parameters, _context, _many):
        statements.append(statement.strip().upper())

    event.listen(engine, "before_cursor_execute", record_statement)
    try:
        audit_service.log(
            stage5_session,
            user_id=None,
            action="serialized_audit",
            entity="audit-test",
        )
    finally:
        event.remove(engine, "before_cursor_execute", record_statement)

    begin_index = statements.index("BEGIN IMMEDIATE")
    chain_read_index = next(
        index
        for index, statement in enumerate(statements)
        if statement.startswith("SELECT") and "FROM AUDIT_LOGS" in statement
    )
    assert begin_index < chain_read_index


def test_audit_verification_returns_first_tampered_row(stage5_session):
    row_ids = [
        audit_service.log(
            stage5_session,
            user_id=None,
            action=f"test_{index}",
            entity="test",
            entity_id=str(index),
        ).id
        for index in range(3)
    ]
    stage5_session.execute(text("DROP TRIGGER audit_logs_no_update"))
    stage5_session.commit()
    stage5_session.execute(
        text("UPDATE audit_logs SET action='tampered' WHERE id=:id"),
        {"id": row_ids[1]},
    )
    stage5_session.commit()

    broken = audit_service.verify_chain(stage5_session)
    assert broken is not None
    assert broken.id == row_ids[1]


def test_audit_rows_cannot_be_updated_or_deleted(stage5_session):
    row = audit_service.log(
        stage5_session,
        user_id=None,
        action="settings_changed",
        entity="settings",
        entity_id="1",
    )

    row.action = "rewritten"
    try:
        stage5_session.flush()
    except IntegrityError:
        stage5_session.rollback()
    else:
        raise AssertionError("audit UPDATE must be rejected by the database trigger")

    row = stage5_session.get(models.AuditLog, row.id)
    stage5_session.delete(row)
    try:
        stage5_session.flush()
    except IntegrityError:
        stage5_session.rollback()
    else:
        raise AssertionError("audit DELETE must be rejected by the database trigger")
