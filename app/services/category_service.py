from __future__ import annotations

from datetime import UTC, datetime
from typing import Final

from sqlalchemy.orm import Session

from app import models
from app.repositories import category_repository
from app.services import audit_service
from app.services.catalog_errors import (
    CatalogValidationError,
    CategoryNotFoundError,
    DuplicateCategoryNameError,
)
from app.services.permissions import MANAGE_CATALOG, VIEW_CATALOG, require_permission
from app.services.service_transactions import begin_immediate

_UNSET: Final = object()


def _now(value: datetime | None = None) -> datetime:
    current = value or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("service timestamps must be timezone-aware")
    return current.astimezone(UTC)


def _name(value: str) -> str:
    if not isinstance(value, str):
        raise CatalogValidationError("category name must be text")
    normalized = value.strip()
    if not normalized or len(normalized) > 80:
        raise CatalogValidationError("category name must contain 1 to 80 characters")
    return normalized


def _sort_order(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CatalogValidationError("category sort order must be a nonnegative integer")
    return value


def _get_category(session: Session, category_id: int) -> models.Category:
    category = category_repository.get_by_id(session, category_id)
    if category is None:
        raise CategoryNotFoundError(f"category {category_id} was not found")
    return category


@require_permission(MANAGE_CATALOG)
def create_category(
    session: Session,
    *,
    actor: models.User,
    name: str,
    sort_order: int = 0,
) -> int:
    normalized_name = _name(name)
    normalized_sort_order = _sort_order(sort_order)
    begin_immediate(session)
    try:
        if category_repository.name_conflict(session, normalized_name):
            raise DuplicateCategoryNameError("category name already exists")
        category = category_repository.add(
            session,
            models.Category(name=normalized_name, sort_order=normalized_sort_order),
        )
        audit_service.log(
            session,
            user_id=actor.id,
            action="category_created",
            entity="categories",
            entity_id=category.id,
            new_value={"name": category.name, "sort_order": category.sort_order},
            reason="Owner created category",
        )
        category_id = category.id
        session.commit()
        return category_id
    except Exception:
        session.rollback()
        raise


@require_permission(MANAGE_CATALOG)
def update_category(
    session: Session,
    *,
    actor: models.User,
    category_id: int,
    name: str | object = _UNSET,
    sort_order: int | object = _UNSET,
) -> None:
    if name is _UNSET and sort_order is _UNSET:
        raise CatalogValidationError("provide a category name or sort order to update")
    normalized_name = _name(name) if name is not _UNSET else _UNSET
    normalized_sort_order = _sort_order(sort_order) if sort_order is not _UNSET else _UNSET
    begin_immediate(session)
    try:
        category = _get_category(session, category_id)
        old_value: dict[str, str | int] = {}
        new_value: dict[str, str | int] = {}
        if normalized_name is not _UNSET and normalized_name != category.name:
            if category_repository.name_conflict(
                session,
                normalized_name,
                exclude_id=category_id,
            ):
                raise DuplicateCategoryNameError("category name already exists")
            old_value["name"] = category.name
            category.name = normalized_name
            new_value["name"] = category.name
        if normalized_sort_order is not _UNSET and normalized_sort_order != category.sort_order:
            old_value["sort_order"] = category.sort_order
            category.sort_order = normalized_sort_order
            new_value["sort_order"] = category.sort_order
        if old_value:
            audit_service.log(
                session,
                user_id=actor.id,
                action="category_updated",
                entity="categories",
                entity_id=category.id,
                old_value=old_value,
                new_value=new_value,
                reason="Owner updated category",
            )
        session.commit()
    except Exception:
        session.rollback()
        raise


@require_permission(MANAGE_CATALOG)
def set_category_active(
    session: Session,
    *,
    actor: models.User,
    category_id: int,
    is_active: bool,
) -> None:
    if not isinstance(is_active, bool):
        raise CatalogValidationError("category active status must be boolean")
    begin_immediate(session)
    try:
        category = _get_category(session, category_id)
        old_active = category.is_active
        if old_active == is_active:
            session.commit()
            return
        category.is_active = is_active
        audit_service.log(
            session,
            user_id=actor.id,
            action="category_activated" if is_active else "category_disabled",
            entity="categories",
            entity_id=category.id,
            old_value={"is_active": old_active},
            new_value={"is_active": is_active},
            reason="Owner changed category active status",
        )
        session.commit()
    except Exception:
        session.rollback()
        raise


@require_permission(VIEW_CATALOG)
def get_category(session: Session, *, actor: models.User, category_id: int) -> models.Category:
    return _get_category(session, category_id)


@require_permission(VIEW_CATALOG)
def list_categories(
    session: Session,
    *,
    actor: models.User,
    active_only: bool = True,
) -> list[models.Category]:
    return category_repository.list_categories(session, active_only=active_only)
