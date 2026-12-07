"""Add lockout state to the installation recovery key.

Revision ID: e31c5b7a9d42
Revises: d5e1b4c7a230
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e31c5b7a9d42"
down_revision: str | Sequence[str] | None = "d5e1b4c7a230"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("recovery_keys") as batch_op:
        batch_op.add_column(
            sa.Column(
                "failed_attempts",
                sa.Integer(),
                server_default=sa.text("0"),
                nullable=False,
            )
        )
        batch_op.add_column(sa.Column("locked_until", sa.DateTime(timezone=True)))
        batch_op.create_check_constraint(
            "ck_recovery_keys_failed_attempts_nonnegative",
            "failed_attempts >= 0",
        )


def downgrade() -> None:
    with op.batch_alter_table("recovery_keys") as batch_op:
        batch_op.drop_constraint(
            "ck_recovery_keys_failed_attempts_nonnegative",
            type_="check",
        )
        batch_op.drop_column("locked_until")
        batch_op.drop_column("failed_attempts")
