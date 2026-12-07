"""Protect categories from hard deletion and seed catalog viewing access.

Revision ID: b7a5c102d649
Revises: e31c5b7a9d42
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7a5c102d649"
down_revision: str | Sequence[str] | None = "e31c5b7a9d42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Stage 4 already installed the products_no_delete trigger; do not replace it.
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS categories_no_delete
        BEFORE DELETE ON categories
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'categories cannot be deleted; set is_active to false');
        END;
        """
    )
    bind = op.get_bind()
    for role_name in ("Owner", "In-charge", "Cashier"):
        bind.execute(
            sa.text(
                "INSERT OR IGNORE INTO role_permissions (role_id, permission_code) "
                "SELECT id, 'catalog.view' FROM roles WHERE name=:role_name"
            ),
            {"role_name": role_name},
        )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS categories_no_delete")
    op.execute("DELETE FROM role_permissions WHERE permission_code='catalog.view'")
