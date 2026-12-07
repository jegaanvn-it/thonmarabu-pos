"""Stage 3.1 authentication data-integrity protections.

Revision ID: a91d3f4c6e20
Revises: 7b4676f7a82e
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a91d3f4c6e20"
down_revision: str | Sequence[str] | None = "7b4676f7a82e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_user_delete_trigger() -> None:
    op.execute(
        """
        CREATE TRIGGER prevent_users_delete
        BEFORE DELETE ON users
        BEGIN
            SELECT RAISE(ABORT, 'users cannot be deleted; set is_active to false');
        END;
        """
    )


def _create_owner_protection_triggers() -> None:
    op.execute(
        """
        CREATE TRIGGER users_keep_one_active_owner
        BEFORE UPDATE OF is_active, role_id ON users
        FOR EACH ROW
        WHEN OLD.is_active = 1
          AND EXISTS (
              SELECT 1 FROM roles WHERE id = OLD.role_id AND name = 'Owner'
          )
          AND NOT (
              NEW.is_active = 1
              AND EXISTS (
                  SELECT 1 FROM roles WHERE id = NEW.role_id AND name = 'Owner'
              )
          )
          AND NOT EXISTS (
              SELECT 1
              FROM users AS remaining
              JOIN roles AS remaining_role ON remaining_role.id = remaining.role_id
              WHERE remaining.id <> OLD.id
                AND remaining.is_active = 1
                AND remaining_role.name = 'Owner'
          )
        BEGIN
            SELECT RAISE(ABORT, 'cannot remove the last active Owner');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER owner_role_name_immutable
        BEFORE UPDATE OF name ON roles
        FOR EACH ROW
        WHEN OLD.name = 'Owner' AND NEW.name <> 'Owner'
        BEGIN
            SELECT RAISE(ABORT, 'Owner role name cannot be changed');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER owner_role_no_delete
        BEFORE DELETE ON roles
        FOR EACH ROW
        WHEN OLD.name = 'Owner'
        BEGIN
            SELECT RAISE(ABORT, 'Owner role cannot be deleted');
        END;
        """
    )


def upgrade() -> None:
    # Rebuilding users is required by SQLite to remove the old joining_date default.
    # The prior deletion trigger is dropped and restored around the table rebuild.
    op.execute("DROP TRIGGER IF EXISTS prevent_users_delete")
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "joining_date",
            existing_type=sa.Date(),
            existing_nullable=False,
            server_default=None,
        )

    _create_user_delete_trigger()
    _create_owner_protection_triggers()


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS users_keep_one_active_owner")
    op.execute("DROP TRIGGER IF EXISTS owner_role_name_immutable")
    op.execute("DROP TRIGGER IF EXISTS owner_role_no_delete")
    op.execute("DROP TRIGGER IF EXISTS prevent_users_delete")

    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "joining_date",
            existing_type=sa.Date(),
            existing_nullable=False,
            server_default=sa.text("(CURRENT_DATE)"),
        )

    _create_user_delete_trigger()
