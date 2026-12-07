"""Add business-day and simplified shift foundation.

Revision ID: a37d9c6e1b50
Revises: b7a5c102d649
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a37d9c6e1b50"
down_revision: str | Sequence[str] | None = "b7a5c102d649"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "business_days",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("opened_by_user_id", sa.Integer(), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_by_user_id", sa.Integer(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.CheckConstraint(
            "status IN ('open', 'closed')",
            name="ck_business_days_status",
        ),
        sa.CheckConstraint(
            "(status = 'open' AND closed_at IS NULL AND closed_by_user_id IS NULL) OR "
            "(status = 'closed' AND closed_at IS NOT NULL AND closed_by_user_id IS NOT NULL)",
            name="ck_business_days_close_state",
        ),
        sa.ForeignKeyConstraint(
            ["opened_by_user_id"],
            ["users.id"],
            name="fk_business_days_opened_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["closed_by_user_id"],
            ["users.id"],
            name="fk_business_days_closed_by_user_id_users",
            ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "uq_business_days_one_open",
        "business_days",
        ["status"],
        unique=True,
        sqlite_where=sa.text("status = 'open'"),
    )
    op.create_index(
        "ix_business_days_business_date",
        "business_days",
        ["business_date"],
    )
    op.create_index("ix_business_days_status", "business_days", ["status"])

    op.create_table(
        "shifts",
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
        sa.CheckConstraint(
            "status IN ('open', 'closed')",
            name="ck_shifts_status",
        ),
        sa.CheckConstraint(
            "(status = 'open' AND closed_at IS NULL AND closed_by_user_id IS NULL) OR "
            "(status = 'closed' AND closed_at IS NOT NULL AND closed_by_user_id IS NOT NULL)",
            name="ck_shifts_close_state",
        ),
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
    op.create_index(
        "uq_shifts_one_open_per_user",
        "shifts",
        ["user_id"],
        unique=True,
        sqlite_where=sa.text("status = 'open'"),
    )
    op.create_index("ix_shifts_business_day_id", "shifts", ["business_day_id"])
    op.create_index("ix_shifts_user_id", "shifts", ["user_id"])
    op.create_index("ix_shifts_status", "shifts", ["status"])

    op.execute(
        """
        CREATE TRIGGER business_days_no_delete
        BEFORE DELETE ON business_days
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'business-day history cannot be deleted');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER business_days_opening_fields_immutable
        BEFORE UPDATE ON business_days
        FOR EACH ROW
        WHEN NEW.business_date IS NOT OLD.business_date
          OR NEW.opened_by_user_id IS NOT OLD.opened_by_user_id
          OR NEW.opened_at IS NOT OLD.opened_at
        BEGIN
            SELECT RAISE(ABORT, 'business-day opening details are immutable');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER business_days_closed_immutable
        BEFORE UPDATE ON business_days
        FOR EACH ROW
        WHEN OLD.status = 'closed'
        BEGIN
            SELECT RAISE(ABORT, 'closed business days are immutable');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER business_days_status_transition
        BEFORE UPDATE OF status ON business_days
        FOR EACH ROW
        WHEN OLD.status <> NEW.status
          AND NOT (OLD.status = 'open' AND NEW.status = 'closed')
        BEGIN
            SELECT RAISE(ABORT, 'business day can only transition from open to closed');
        END;
        """
    )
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

    bind = op.get_bind()
    bind.execute(
        sa.text(
            "INSERT OR IGNORE INTO role_permissions (role_id, permission_code) "
            "SELECT id, 'day.open' FROM roles WHERE name='Owner'"
        )
    )
    bind.execute(
        sa.text(
            "INSERT OR IGNORE INTO role_permissions (role_id, permission_code) "
            "SELECT id, 'shift.close_other' FROM roles "
            "WHERE name IN ('Owner', 'In-charge')"
        )
    )


def downgrade() -> None:
    for trigger_name in (
        "business_days_no_delete",
        "business_days_opening_fields_immutable",
        "business_days_closed_immutable",
        "business_days_status_transition",
        "business_days_close_requires_no_open_shifts",
        "shifts_open_requires_active_business_day",
        "shifts_identity_immutable",
        "shifts_no_delete",
        "shifts_closed_immutable",
        "shifts_manager_close_requires_reason",
        "shifts_status_transition",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger_name}")

    op.drop_table("shifts")
    op.drop_table("business_days")
    op.execute(
        "DELETE FROM role_permissions "
        "WHERE permission_code IN ('day.open', 'shift.close_other')"
    )
