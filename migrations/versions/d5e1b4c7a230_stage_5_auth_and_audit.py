"""Stage 5 audit history, recovery keys, and SRS role permissions.

Revision ID: d5e1b4c7a230
Revises: c84b1e6ad921
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d5e1b4c7a230"
down_revision: str | Sequence[str] | None = "c84b1e6ad921"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GENESIS_HASH = "0" * 64

ROLE_PERMISSIONS = {
    "Owner": (
        "billing.create",
        "billing.history.view",
        "billing.reprint",
        "discount.apply",
        "cancellation.request",
        "cancellation.approve",
        "refund.record",
        "catalog.manage",
        "catalog.price.change",
        "catalog.availability.toggle",
        "users.manage",
        "reports.view_all",
        "reports.view_own_shift",
        "shift.manage_own",
        "shift.close_abandoned",
        "shift_adjustment.approve",
        "held_bill.access_other",
        "day.finalize",
        "day.reopen",
        "audit.view_all",
        "audit.view_selected",
        "settings.manage",
        "backup.run_manual",
        "backup.restore",
    ),
    "In-charge": (
        "billing.create",
        "billing.history.view",
        "billing.reprint",
        "discount.apply",
        "cancellation.request",
        "cancellation.approve",
        "refund.record",
        "catalog.availability.toggle",
        "reports.view_all",
        "reports.view_own_shift",
        "shift.manage_own",
        "shift.close_abandoned",
        "shift_adjustment.approve",
        "held_bill.access_other",
        "day.finalize",
        "audit.view_selected",
    ),
    "Cashier": (
        "billing.create",
        "billing.history.view",
        "billing.reprint",
        "discount.apply",
        "cancellation.request",
        "reports.view_own_shift",
        "shift.manage_own",
    ),
}


def upgrade() -> None:
    # Stage 3 already stores these semantic fields under approval_pin_* and
    # failed_login_attempts. The ORM exposes SRS aliases without duplicate columns.
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("entity", sa.String(length=100), nullable=False),
        sa.Column("entity_id", sa.String(length=100), nullable=True),
        sa.Column("old_value", sa.Text(), nullable=True),
        sa.Column("new_value", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "prev_hash",
            sa.String(length=64),
            server_default=sa.text(f"'{GENESIS_HASH}'"),
            nullable=False,
        ),
        sa.Column("row_hash", sa.String(length=64), nullable=False),
        sa.CheckConstraint("length(trim(action)) > 0", name="ck_audit_logs_action_non_empty"),
        sa.CheckConstraint("length(trim(entity)) > 0", name="ck_audit_logs_entity_non_empty"),
        sa.CheckConstraint("length(prev_hash) = 64", name="ck_audit_logs_prev_hash_length"),
        sa.CheckConstraint("length(row_hash) = 64", name="ck_audit_logs_row_hash_length"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_logs_user_id", "audit_logs", ["user_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_entity", "audit_logs", ["entity", "entity_id"])
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])
    op.execute(
        """
        CREATE TRIGGER audit_logs_no_update
        BEFORE UPDATE ON audit_logs
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'audit logs are append-only');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_logs_no_delete
        BEFORE DELETE ON audit_logs
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'audit logs are append-only');
        END;
        """
    )

    op.create_table(
        "recovery_keys",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "substr(key_hash, 1, 10) = '$argon2id$'",
            name="ck_recovery_keys_hash_argon2id",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_recovery_keys_one_unused",
        "recovery_keys",
        ["used_at"],
        unique=True,
        sqlite_where=sa.text("used_at IS NULL"),
    )

    bind = op.get_bind()
    for role_name in ROLE_PERMISSIONS:
        bind.execute(
            sa.text("INSERT OR IGNORE INTO roles (name) VALUES (:name)"),
            {"name": role_name},
        )
    for role_name, permission_codes in ROLE_PERMISSIONS.items():
        for permission_code in permission_codes:
            bind.execute(
                sa.text(
                    "INSERT OR IGNORE INTO role_permissions (role_id, permission_code) "
                    "SELECT id, :permission_code FROM roles WHERE name=:role_name"
                ),
                {"role_name": role_name, "permission_code": permission_code},
            )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS audit_logs_no_update")
    op.execute("DROP TRIGGER IF EXISTS audit_logs_no_delete")
    op.drop_index("uq_recovery_keys_one_unused", table_name="recovery_keys")
    op.drop_table("recovery_keys")
    op.drop_table("audit_logs")
    # Seeded role and permission rows are retained. They may predate this revision or
    # be referenced by users, and the previous revision protects the Owner role row.
