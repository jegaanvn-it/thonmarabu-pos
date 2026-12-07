"""Add unique business dates and shift cash closure evidence.

Revision ID: d4f8b12c6a90
Revises: a37d9c6e1b50
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy import MetaData, Table

revision: str = "d4f8b12c6a90"
down_revision: str | Sequence[str] | None = "a37d9c6e1b50"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    duplicate_date = bind.scalar(
        sa.text(
            "SELECT business_date FROM business_days "
            "GROUP BY business_date HAVING count(*) > 1 LIMIT 1"
        )
    )
    if duplicate_date is not None:
        raise RuntimeError(
            "Cannot add business-date uniqueness: duplicate rows already exist for "
            f"{duplicate_date}. Resolve duplicates before retrying this migration."
        )

    op.create_index(
        "uq_business_days_business_date",
        "business_days",
        ["business_date"],
        unique=True,
    )
    op.drop_index("ix_business_days_business_date", table_name="business_days")

    op.add_column(
        "shifts",
        sa.Column(
            "opening_cash_paise",
            sa.Integer(),
            sa.CheckConstraint(
                "opening_cash_paise IS NULL OR "
                "(typeof(opening_cash_paise) = 'integer' AND opening_cash_paise >= 0)",
                name="ck_shifts_opening_cash_paise",
            ),
            nullable=True,
        ),
    )
    op.add_column(
        "shifts",
        sa.Column(
            "counted_cash_paise",
            sa.Integer(),
            sa.CheckConstraint(
                "counted_cash_paise IS NULL OR "
                "(typeof(counted_cash_paise) = 'integer' AND counted_cash_paise >= 0)",
                name="ck_shifts_counted_cash_paise",
            ),
            nullable=True,
        ),
    )
    op.add_column(
        "shifts",
        sa.Column(
            "forced",
            sa.Boolean(),
            sa.CheckConstraint("forced IN (0, 1)", name="ck_shifts_forced"),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )

    # Existing manager closures were explicitly distinguished by the closer ID.
    # Preserve that evidence while leaving unknown historical cash amounts NULL.
    op.execute("DROP TRIGGER IF EXISTS shifts_closed_immutable")
    bind.execute(
        sa.text(
            "UPDATE shifts SET forced=1 "
            "WHERE status='closed' AND closed_by_user_id <> user_id"
        )
    )
    op.execute(
        """
        CREATE TRIGGER shifts_closed_immutable
        BEFORE UPDATE ON shifts
        FOR EACH ROW
        WHEN OLD.status = 'closed'
        BEGIN
            SELECT RAISE(ABORT, 'closed shifts are immutable');
        END;
        """
    )

    op.execute(
        """
        CREATE TRIGGER shifts_opening_cash_required
        BEFORE INSERT ON shifts
        FOR EACH ROW
        WHEN NEW.opening_cash_paise IS NULL
        BEGIN
            SELECT RAISE(ABORT, 'opening cash is required for a new shift');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER shifts_close_requires_cash_and_force_evidence
        BEFORE UPDATE OF status ON shifts
        FOR EACH ROW
        WHEN OLD.status = 'open' AND NEW.status = 'closed'
          AND (
              NEW.counted_cash_paise IS NULL
              OR (NEW.closed_by_user_id = OLD.user_id AND NEW.forced <> 0)
              OR (
                  NEW.closed_by_user_id <> OLD.user_id
                  AND (
                      NEW.forced <> 1
                      OR length(trim(COALESCE(NEW.close_reason, ''))) = 0
                  )
              )
          )
        BEGIN
            SELECT RAISE(ABORT, 'shift closure requires counted cash and valid closure evidence');
        END;
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS shifts_close_requires_cash_and_force_evidence")
    op.execute("DROP TRIGGER IF EXISTS shifts_opening_cash_required")
    # This trigger is attached to business_days but queries shifts. SQLite rejects
    # renaming the rebuilt shifts table while the trigger is temporarily invalid.
    op.execute("DROP TRIGGER IF EXISTS business_days_close_requires_no_open_shifts")

    # SQLite batch operations rebuild this table and do not preserve its triggers.
    # The legacy Stage 7A guards are re-created below after the three added columns
    # have been removed.
    with op.batch_alter_table(
        "shifts", copy_from=_stage7a1_shift_table()
    ) as batch_op:
        batch_op.drop_constraint("ck_shifts_forced", type_="check")
        batch_op.drop_constraint("ck_shifts_counted_cash_paise", type_="check")
        batch_op.drop_constraint("ck_shifts_opening_cash_paise", type_="check")
        batch_op.drop_column("forced")
        batch_op.drop_column("counted_cash_paise")
        batch_op.drop_column("opening_cash_paise")

    _create_stage7a_shift_triggers()
    op.execute(
        """
        CREATE TRIGGER business_days_close_requires_no_open_shifts
        BEFORE UPDATE OF status ON business_days
        FOR EACH ROW
        WHEN OLD.status = 'open'
          AND NEW.status = 'closed'
          AND EXISTS (
              SELECT 1 FROM shifts
              WHERE business_day_id = OLD.id AND status = 'open'
          )
        BEGIN
            SELECT RAISE(ABORT, 'business day cannot close while shifts are open');
        END;
        """
    )
    op.drop_index("uq_business_days_business_date", table_name="business_days")
    op.create_index(
        "ix_business_days_business_date",
        "business_days",
        ["business_date"],
        unique=False,
    )


def _stage7a1_shift_table() -> Table:
    metadata = MetaData()
    table = Table(
        "shifts",
        metadata,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_day_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by_user_id", sa.Integer(), nullable=True),
        sa.Column("close_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.Column("opening_cash_paise", sa.Integer(), nullable=True),
        sa.Column("counted_cash_paise", sa.Integer(), nullable=True),
        sa.Column("forced", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.CheckConstraint("status IN ('open', 'closed')", name="ck_shifts_status"),
        sa.CheckConstraint(
            "(status = 'open' AND closed_at IS NULL AND closed_by_user_id IS NULL) OR "
            "(status = 'closed' AND closed_at IS NOT NULL AND closed_by_user_id IS NOT NULL)",
            name="ck_shifts_close_state",
        ),
        sa.CheckConstraint(
            "opening_cash_paise IS NULL OR "
            "(typeof(opening_cash_paise) = 'integer' AND opening_cash_paise >= 0)",
            name="ck_shifts_opening_cash_paise",
        ),
        sa.CheckConstraint(
            "counted_cash_paise IS NULL OR "
            "(typeof(counted_cash_paise) = 'integer' AND counted_cash_paise >= 0)",
            name="ck_shifts_counted_cash_paise",
        ),
        sa.CheckConstraint("forced IN (0, 1)", name="ck_shifts_forced"),
        sa.ForeignKeyConstraint(
            ["business_day_id"],
            ["business_days.id"],
            name="fk_shifts_business_day_id_business_days",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_shifts_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["closed_by_user_id"],
            ["users.id"],
            name="fk_shifts_closed_by_user_id_users",
            ondelete="RESTRICT",
        ),
    )
    sa.Index(
        "uq_shifts_one_open_per_user",
        table.c.user_id,
        unique=True,
        sqlite_where=sa.text("status = 'open'"),
    )
    sa.Index("ix_shifts_business_day_id", table.c.business_day_id)
    sa.Index("ix_shifts_user_id", table.c.user_id)
    sa.Index("ix_shifts_status", table.c.status)
    return table


def _create_stage7a_shift_triggers() -> None:
    op.execute(
        """
        CREATE TRIGGER shifts_open_requires_active_business_day
        BEFORE INSERT ON shifts
        FOR EACH ROW
        WHEN NOT EXISTS (
            SELECT 1 FROM business_days
            WHERE id = NEW.business_day_id AND status = 'open'
        )
        BEGIN
            SELECT RAISE(ABORT, 'a shift requires the active business day');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER shifts_identity_immutable
        BEFORE UPDATE ON shifts
        FOR EACH ROW
        WHEN NEW.business_day_id IS NOT OLD.business_day_id
          OR NEW.user_id IS NOT OLD.user_id
          OR NEW.opened_at IS NOT OLD.opened_at
        BEGIN
            SELECT RAISE(ABORT, 'shift ownership and opening details are immutable');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER shifts_no_delete
        BEFORE DELETE ON shifts
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'shift history cannot be deleted');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER shifts_closed_immutable
        BEFORE UPDATE ON shifts
        FOR EACH ROW
        WHEN OLD.status = 'closed'
        BEGIN
            SELECT RAISE(ABORT, 'closed shifts are immutable');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER shifts_manager_close_requires_reason
        BEFORE UPDATE OF status ON shifts
        FOR EACH ROW
        WHEN OLD.status = 'open'
          AND NEW.status = 'closed'
          AND NEW.closed_by_user_id <> OLD.user_id
          AND length(trim(COALESCE(NEW.close_reason, ''))) = 0
        BEGIN
            SELECT RAISE(ABORT, 'a reason is required when closing another user shift');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER shifts_status_transition
        BEFORE UPDATE OF status ON shifts
        FOR EACH ROW
        WHEN OLD.status <> NEW.status
          AND NOT (OLD.status = 'open' AND NEW.status = 'closed')
        BEGIN
            SELECT RAISE(ABORT, 'shift can only transition from open to closed');
        END;
        """
    )
