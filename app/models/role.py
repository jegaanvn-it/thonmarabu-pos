from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import DDL, CheckConstraint, String, UniqueConstraint, event
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base

if TYPE_CHECKING:
    from app.models.role_permission import RolePermission
    from app.models.user import User


class Role(Base):
    __tablename__ = "roles"
    __table_args__ = (
        UniqueConstraint("name", name="uq_roles_name"),
        CheckConstraint("length(trim(name)) > 0", name="ck_roles_name_non_empty"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), nullable=False)

    users: Mapped[list[User]] = relationship(
        back_populates="role",
        passive_deletes="all",
    )
    permissions: Mapped[list[RolePermission]] = relationship(
        back_populates="role",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


event.listen(
    Role.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER owner_role_name_immutable
        BEFORE UPDATE OF name ON roles
        FOR EACH ROW
        WHEN OLD.name = 'Owner' AND NEW.name <> 'Owner'
        BEGIN
            SELECT RAISE(ABORT, 'Owner role name cannot be changed');
        END;
        """
    ),
)
event.listen(
    Role.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER owner_role_no_delete
        BEFORE DELETE ON roles
        FOR EACH ROW
        WHEN OLD.name = 'Owner'
        BEGIN
            SELECT RAISE(ABORT, 'Owner role cannot be deleted');
        END;
        """
    ),
)
