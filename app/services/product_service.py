from __future__ import annotations

from datetime import UTC, datetime
from typing import Final

from sqlalchemy.orm import Session

from app import models
from app.repositories import category_repository, product_repository
from app.services import audit_service
from app.services.catalog_errors import (
    CatalogValidationError,
    CategoryNotFoundError,
    DuplicateProductCodeError,
    InactiveCategoryError,
    ProductNotFoundError,
)
from app.services.financial_integrity_service import _timestamp_text, append_entry
from app.services.permissions import (
    CHANGE_DISH_PRICE,
    MANAGE_CATALOG,
    TOGGLE_AVAILABILITY,
    VIEW_CATALOG,
    require_permission,
)
from app.services.service_transactions import begin_immediate

_UNSET: Final = object()
_FOOD_TYPES = frozenset({"veg", "non-veg"})


def _now(value: datetime | None = None) -> datetime:
    current = value or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("service timestamps must be timezone-aware")
    return current.astimezone(UTC)


def _text_value(value: str | None, *, field: str, maximum: int, optional: bool = False):
    if value is None:
        if optional:
            return None
        raise CatalogValidationError(f"{field} is required")
    if not isinstance(value, str):
        raise CatalogValidationError(f"{field} must be text")
    normalized = value.strip()
    if not normalized:
        if optional:
            return None
        raise CatalogValidationError(f"{field} is required")
    if len(normalized) > maximum:
        raise CatalogValidationError(f"{field} must contain at most {maximum} characters")
    return normalized


def _price(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CatalogValidationError("selling price must be a nonnegative integer in paise")
    return value


def _category_id(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise CatalogValidationError("category ID must be a positive integer")
    return value


def _food_type(value: str) -> str:
    if not isinstance(value, str) or value not in _FOOD_TYPES:
        raise CatalogValidationError("food type must be 'veg' or 'non-veg'")
    return value


def _get_product(session: Session, product_id: int) -> models.Product:
    product = product_repository.get_by_id(session, product_id)
    if product is None:
        raise ProductNotFoundError(f"product {product_id} was not found")
    return product


def _get_active_category(session: Session, category_id: int) -> models.Category:
    category = category_repository.get_by_id(session, category_id)
    if category is None:
        raise CategoryNotFoundError(f"category {category_id} was not found")
    if not category.is_active:
        raise InactiveCategoryError("products must use an active category")
    return category


@require_permission(MANAGE_CATALOG)
def create_product(
    session: Session,
    *,
    actor: models.User,
    name_en: str,
    category_id: int,
    current_price_paise: int,
    food_type: str,
    name_ta: str | None = None,
    description: str | None = None,
    image_path: str | None = None,
) -> int:
    normalized_name = _text_value(name_en, field="English name", maximum=120)
    normalized_tamil = _text_value(name_ta, field="Tamil name", maximum=120, optional=True)
    normalized_description = _text_value(
        description,
        field="description",
        maximum=500,
        optional=True,
    )
    normalized_image_path = _text_value(
        image_path,
        field="image path",
        maximum=500,
        optional=True,
    )
    normalized_category_id = _category_id(category_id)
    normalized_price = _price(current_price_paise)
    normalized_food_type = _food_type(food_type)

    begin_immediate(session)
    try:
        category = _get_active_category(session, normalized_category_id)
        product_code = product_repository.next_product_code(session)
        product = models.Product(
            product_code=product_code,
            name_en=normalized_name,
            name_ta=normalized_tamil,
            category=category,
            description=normalized_description,
            food_type=normalized_food_type,
            current_price_paise=normalized_price,
            is_active=True,
            is_available=True,
            image_path=normalized_image_path,
        )
        try:
            product_repository.add(session, product)
        except Exception as error:
            if "uq_products_product_code" in str(error):
                raise DuplicateProductCodeError("generated product code already exists") from error
            raise
        audit_service.log(
            session,
            user_id=actor.id,
            action="product_created",
            entity="products",
            entity_id=product.product_code,
            new_value={
                "name_en": product.name_en,
                "name_ta": product.name_ta,
                "category": category.name,
                "food_type": product.food_type,
                "price_paise": product.current_price_paise,
            },
            reason="Owner created dish",
        )
        product_id = product.id
        session.commit()
        return product_id
    except Exception:
        session.rollback()
        raise


@require_permission(MANAGE_CATALOG)
def update_product(
    session: Session,
    *,
    actor: models.User,
    product_id: int,
    name_en: str | None | object = _UNSET,
    name_ta: str | None | object = _UNSET,
    category_id: int | object = _UNSET,
    description: str | None | object = _UNSET,
    food_type: str | object = _UNSET,
    image_path: str | None | object = _UNSET,
) -> None:
    changes: dict[str, object] = {}
    if name_en is not _UNSET:
        changes["name_en"] = _text_value(name_en, field="English name", maximum=120)
    if name_ta is not _UNSET:
        changes["name_ta"] = _text_value(
            name_ta,
            field="Tamil name",
            maximum=120,
            optional=True,
        )
    if category_id is not _UNSET:
        changes["category_id"] = _category_id(category_id)
    if description is not _UNSET:
        changes["description"] = _text_value(
            description,
            field="description",
            maximum=500,
            optional=True,
        )
    if food_type is not _UNSET:
        changes["food_type"] = _food_type(food_type)
    if image_path is not _UNSET:
        changes["image_path"] = _text_value(
            image_path,
            field="image path",
            maximum=500,
            optional=True,
        )
    if not changes:
        raise CatalogValidationError("provide at least one product detail to update")

    begin_immediate(session)
    try:
        product = _get_product(session, product_id)
        if "category_id" in changes:
            category = _get_active_category(session, changes["category_id"])
            changes["category_id"] = category.id
        old_value: dict[str, object] = {}
        new_value: dict[str, object] = {}
        for field, value in changes.items():
            old = getattr(product, field)
            if old == value:
                continue
            old_value[field] = old
            setattr(product, field, value)
            new_value[field] = value
        if old_value:
            audit_service.log(
                session,
                user_id=actor.id,
                action="product_updated",
                entity="products",
                entity_id=product.product_code,
                old_value=old_value,
                new_value=new_value,
                reason="Owner updated dish details",
            )
        session.commit()
    except Exception:
        session.rollback()
        raise


@require_permission(MANAGE_CATALOG)
def set_product_active(
    session: Session,
    *,
    actor: models.User,
    product_id: int,
    is_active: bool,
) -> None:
    if not isinstance(is_active, bool):
        raise CatalogValidationError("product active status must be boolean")
    begin_immediate(session)
    try:
        product = _get_product(session, product_id)
        old_active = product.is_active
        if old_active == is_active:
            session.commit()
            return
        if is_active:
            _get_active_category(session, product.category_id)
        product.is_active = is_active
        audit_service.log(
            session,
            user_id=actor.id,
            action="product_activated" if is_active else "product_disabled",
            entity="products",
            entity_id=product.product_code,
            old_value={"is_active": old_active},
            new_value={"is_active": is_active},
            reason="Owner changed dish active status",
        )
        session.commit()
    except Exception:
        session.rollback()
        raise


@require_permission(TOGGLE_AVAILABILITY)
def set_product_availability(
    session: Session,
    *,
    actor: models.User,
    product_id: int,
    is_available: bool,
) -> None:
    if not isinstance(is_available, bool):
        raise CatalogValidationError("product availability must be boolean")
    begin_immediate(session)
    try:
        product = _get_product(session, product_id)
        old_available = product.is_available
        if old_available == is_available:
            session.commit()
            return
        product.is_available = is_available
        audit_service.log(
            session,
            user_id=actor.id,
            action="product_availability_changed",
            entity="products",
            entity_id=product.product_code,
            old_value={"is_available": old_available},
            new_value={"is_available": is_available},
            reason="Owner or In-charge changed dish availability",
        )
        session.commit()
    except Exception:
        session.rollback()
        raise


@require_permission(CHANGE_DISH_PRICE)
def change_product_price(
    session: Session,
    *,
    actor: models.User,
    product_id: int,
    new_price_paise: int,
    reason: str,
    now: datetime | None = None,
) -> int:
    normalized_price = _price(new_price_paise)
    normalized_reason = _text_value(reason, field="price change reason", maximum=500)
    current = _now(now)
    begin_immediate(session)
    try:
        product = _get_product(session, product_id)
        old_price = product.current_price_paise
        if normalized_price == old_price:
            raise CatalogValidationError("new selling price must differ from current price")
        product.current_price_paise = normalized_price
        session.flush()
        history = models.ProductPriceHistory(
            product_id=product.id,
            old_price_paise=old_price,
            new_price_paise=normalized_price,
            changed_by=actor.id,
            reason=normalized_reason,
            effective_from=current,
        )
        product_repository.add_price_history(session, history)
        session.flush()
        append_entry(
            session,
            entity_type="product_price_history",
            entity_id=history.id,
            payload={
                "id": history.id,
                "product_id": history.product_id,
                "old_price_paise": history.old_price_paise,
                "new_price_paise": history.new_price_paise,
                "changed_by": history.changed_by,
                "reason": history.reason,
                "effective_from": _timestamp_text(history.effective_from),
            },
            now=current,
        )
        audit_service.log(
            session,
            user_id=actor.id,
            action="product_price_changed",
            entity="products",
            entity_id=product.product_code,
            old_value={"price_paise": old_price},
            new_value={"price_paise": normalized_price},
            reason=normalized_reason,
            now=current,
        )
        history_id = history.id
        session.commit()
        return history_id
    except Exception:
        session.rollback()
        raise


@require_permission(VIEW_CATALOG)
def get_product(session: Session, *, actor: models.User, product_id: int) -> models.Product:
    product = product_repository.get_by_id(session, product_id)
    if product is None:
        raise ProductNotFoundError(f"product {product_id} was not found")
    return product


@require_permission(VIEW_CATALOG)
def search_products(
    session: Session,
    *,
    actor: models.User,
    query: str | None = None,
    category_id: int | None = None,
    active_only: bool = True,
    include_unavailable: bool = True,
) -> list[models.Product]:
    return product_repository.search(
        session,
        query=query,
        category_id=category_id,
        active_only=active_only,
        include_unavailable=include_unavailable,
    )
