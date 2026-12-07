from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app import models
from app.core.canonical_hash import CANONICAL_HASH_VERSION, canonical_hash, canonical_json
from app.repositories import billing_repository
from app.schemas.billing import CreateBillInput
from app.services import audit_service, auth_service
from app.services.billing_errors import (
    BillAccessError,
    BillingConfigurationError,
    BillingValidationError,
    BillLineNotFoundError,
    BillNotFoundError,
    BillStateError,
    DiscountApprovalRequiredError,
    DiscountValidationError,
    IdempotencyConflictError,
    ProductUnavailableError,
    StaleBillVersionError,
)
from app.services.permissions import (
    ACCESS_OTHER_HELD_BILL,
    APPLY_DISCOUNT,
    CHANGE_DISH_PRICE,
    CREATE_BILLS,
    MANAGE_SETTINGS,
    VIEW_BILL_HISTORY,
    AuthorizationError,
    has_permission,
    require_permission,
)
from app.services.service_transactions import begin_immediate
from app.services.session_state import AuthSession

MAX_QUANTITY_PER_LINE_DEFAULT = 99
_ROLE_RANK = {"Cashier": 0, "In-charge": 1, "Owner": 2}


def _utc_now(value: datetime | None = None) -> datetime:
    current = value or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("billing timestamps must be timezone-aware")
    return current.astimezone(UTC)


def _actor(session: Session, actor_id: int, permission: str) -> models.User:
    user = session.scalar(
        select(models.User)
        .options(joinedload(models.User.role).joinedload(models.Role.permissions))
        .where(models.User.id == actor_id)
    )
    if user is None or not has_permission(user, permission):
        raise AuthorizationError(f"permission required: {permission}")
    return user


def _required_text(value: str, *, field: str, maximum: int = 500) -> str:
    if not isinstance(value, str):
        raise BillingValidationError(f"{field} is required")
    normalized = value.strip()
    if not normalized:
        raise BillingValidationError(f"{field} is required")
    if len(normalized) > maximum:
        raise BillingValidationError(f"{field} must contain at most {maximum} characters")
    return normalized


def _optional_text(value: str | None, *, field: str, maximum: int = 500) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise BillingValidationError(f"{field} must be text")
    normalized = value.strip()
    if not normalized:
        return None
    if len(normalized) > maximum:
        raise BillingValidationError(f"{field} must contain at most {maximum} characters")
    return normalized


def _positive_integer(value: int, *, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise BillingValidationError(f"{field} must be a positive integer")
    return value


def _paise(value: int, *, field: str, allow_zero: bool = True) -> int:
    minimum = 0 if allow_zero else 1
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        qualifier = "non-negative" if allow_zero else "positive"
        raise BillingValidationError(f"{field} must be a {qualifier} integer in paise")
    return value


def _load_bill(session: Session, bill_id: int, *, for_update: bool = False) -> models.Bill:
    bill = (
        billing_repository.get_bill_for_update(session, bill_id)
        if for_update
        else billing_repository.get_bill(session, bill_id)
    )
    if bill is None:
        raise BillNotFoundError(f"bill {bill_id} was not found")
    if bill.invoice is not None:
        raise BillStateError("a finalized bill cannot be edited")
    return bill


def _check_version(bill: models.Bill, expected_version: int) -> None:
    if isinstance(expected_version, bool) or not isinstance(expected_version, int):
        raise BillingValidationError("expected bill version must be an integer")
    if bill.version != expected_version:
        raise StaleBillVersionError(
            f"bill changed; expected version {expected_version}, current version {bill.version}"
        )


def _assert_draft(bill: models.Bill) -> None:
    if bill.status != "draft":
        raise BillStateError("only draft bills can be edited")


def _ensure_access(
    session: Session,
    bill: models.Bill,
    actor: models.User,
    *,
    reason: str | None,
    now: datetime,
    allow_cross_cashier: bool = True,
) -> bool:
    if actor.id in {bill.created_by_user_id, bill.current_operator_user_id}:
        return False
    if not allow_cross_cashier or bill.status != "held":
        raise BillAccessError("another cashier's bill can only be accessed while it is held")
    if not has_permission(actor, ACCESS_OTHER_HELD_BILL):
        raise AuthorizationError(f"permission required: {ACCESS_OTHER_HELD_BILL}")
    normalized_reason = _required_text(reason or "", field="held-bill access reason")
    audit_service.log(
        session,
        user_id=actor.id,
        action="cross_cashier_bill_access",
        entity="bills",
        entity_id=bill.id,
        old_value={"creator_user_id": bill.created_by_user_id, "status": bill.status},
        new_value={"accessing_user_id": actor.id},
        reason=normalized_reason,
        now=now,
    )
    return True


def _append_event(
    session: Session,
    bill: models.Bill,
    *,
    actor_id: int,
    event_type: str,
    event_data: dict[str, Any],
    reason: str | None,
    now: datetime,
) -> models.BillEvent:
    event = models.BillEvent(
        bill_id=bill.id,
        event_sequence=billing_repository.next_event_sequence(session, bill.id),
        bill_version=bill.version,
        event_type=event_type,
        actor_user_id=actor_id,
        reason=reason,
        event_data=canonical_json(event_data),
        hash_version=CANONICAL_HASH_VERSION,
        created_at=now,
    )
    session.add(event)
    session.flush()
    return event


def _touch_bill(bill: models.Bill, *, now: datetime) -> None:
    bill.version += 1
    bill.updated_at = now


def _bill_subtotal(session: Session, bill_id: int) -> int:
    return int(
        session.scalar(
            select(func.coalesce(func.sum(models.BillItem.line_total_paise), 0)).where(
                models.BillItem.bill_id == bill_id
            )
        )
        or 0
    )


def _effective_basis_points(discount_paise: int, subtotal_paise: int) -> Decimal:
    if subtotal_paise <= 0:
        return Decimal(0) if discount_paise == 0 else Decimal("Infinity")
    return Decimal(discount_paise) * Decimal(10000) / Decimal(subtotal_paise)


def _discount_amount(subtotal_paise: int, *, discount_type: str, value: int) -> int:
    if discount_type == "fixed":
        return value
    return int(
        (Decimal(subtotal_paise) * Decimal(value) / Decimal(10000)).quantize(
            Decimal(1), rounding=ROUND_HALF_UP
        )
    )


def _policy_limit(session: Session, user: models.User) -> int | None:
    policy = billing_repository.get_discount_policy(session, user.role_id)
    if policy is None:
        raise BillingConfigurationError(f"discount policy missing for role {user.role.name}")
    return policy.max_discount_basis_points


def _required_approver_role(
    session: Session,
    actor: models.User,
    *,
    discount_paise: int,
    subtotal_paise: int,
) -> str | None:
    effective_bp = _effective_basis_points(discount_paise, subtotal_paise)
    actor_limit = _policy_limit(session, actor)
    if actor_limit is None or effective_bp <= Decimal(actor_limit):
        return None

    actor_role = actor.role.name
    if actor_role == "Cashier":
        in_charge = session.scalar(select(models.Role).where(models.Role.name == "In-charge"))
        if in_charge is None:
            raise BillingConfigurationError("In-charge role is missing")
        in_charge_policy = billing_repository.get_discount_policy(session, in_charge.id)
        if in_charge_policy is None:
            raise BillingConfigurationError("In-charge discount policy is missing")
        if in_charge_policy.max_discount_basis_points is None or effective_bp <= Decimal(
            in_charge_policy.max_discount_basis_points
        ):
            return "In-charge"
        return "Owner"
    if actor_role == "In-charge":
        return "Owner"
    return None


def _has_valid_discount_approver(
    session: Session,
    bill: models.Bill,
    *,
    required_role: str,
) -> bool:
    approver = session.scalar(
        select(models.User)
        .options(joinedload(models.User.role))
        .where(models.User.id == bill.discount_approver_user_id)
    )
    return bool(
        approver is not None
        and approver.is_active
        and _ROLE_RANK.get(approver.role.name, -1) >= _ROLE_RANK[required_role]
    )


def _revalidate_discount_for_subtotal(
    session: Session,
    bill: models.Bill,
    *,
    subtotal_paise: int,
) -> int:
    if bill.discount_input_type is None:
        return 0
    assert bill.discount_input_value is not None
    discount_paise = _discount_amount(
        subtotal_paise,
        discount_type=bill.discount_input_type,
        value=bill.discount_input_value,
    )
    if discount_paise > subtotal_paise:
        raise DiscountValidationError("discount cannot exceed the bill subtotal")
    discount_actor = session.scalar(
        select(models.User)
        .options(joinedload(models.User.role))
        .where(models.User.id == bill.discount_actor_user_id)
    )
    if discount_actor is None or not discount_actor.is_active:
        raise DiscountValidationError("the user who applied this discount is unavailable")
    required_role = _required_approver_role(
        session,
        discount_actor,
        discount_paise=discount_paise,
        subtotal_paise=subtotal_paise,
    )
    if required_role is not None and not _has_valid_discount_approver(
        session,
        bill,
        required_role=required_role,
    ):
        raise DiscountApprovalRequiredError(
            "item change would require fresh higher-role PIN approval; clear and reapply the discount"
        )
    if required_role is None:
        bill.discount_approver_user_id = None
        bill.discount_approved_at = None
    return discount_paise


def _validate_available_product(product: models.Product | None) -> models.Product:
    if not billing_repository.is_product_available(product):
        raise ProductUnavailableError("product is inactive or unavailable for new bill items")
    assert product is not None
    return product


def _max_quantity(session: Session) -> int:
    settings = billing_repository.get_billing_settings(session)
    if settings is None:
        raise BillingConfigurationError("billing settings row is missing")
    return settings.max_quantity_per_line


def _validate_quantity(session: Session, quantity: int) -> int:
    normalized = _positive_integer(quantity, field="quantity")
    maximum = _max_quantity(session)
    if normalized > maximum:
        raise BillingValidationError(f"quantity cannot exceed {maximum} per line")
    return normalized


def _add_item_record(
    session: Session,
    bill: models.Bill,
    *,
    product_id: int,
    quantity: int,
    now: datetime,
) -> models.BillItem:
    product = _validate_available_product(billing_repository.get_product(session, product_id))
    normalized_quantity = _validate_quantity(session, quantity)
    unit_price = _paise(product.current_price_paise, field="selling price")
    item = models.BillItem(
        bill_id=bill.id,
        line_number=billing_repository.next_line_number(session, bill.id),
        product_id=product.id,
        product_code_snapshot=product.product_code,
        product_name_snapshot=product.name_en,
        product_name_ta_snapshot=product.name_ta,
        unit_price_paise=unit_price,
        quantity=normalized_quantity,
        line_total_paise=normalized_quantity * unit_price,
        created_at=now,
        updated_at=now,
    )
    session.add(item)
    session.flush()
    return item


def _set_totals(bill: models.Bill, *, subtotal: int, discount: int) -> None:
    if discount > subtotal:
        raise DiscountValidationError("discount cannot exceed the bill subtotal")
    bill.subtotal_paise = subtotal
    bill.discount_paise = discount
    bill.final_total_paise = subtotal - discount


def _item_snapshot(item: models.BillItem) -> dict[str, int | str]:
    return {
        "bill_item_id": item.id,
        "product_id": item.product_id,
        "product_code": item.product_code_snapshot,
        "product_name": item.product_name_snapshot,
        "product_name_ta": item.product_name_ta_snapshot,
        "unit_price_paise": item.unit_price_paise,
        "quantity": item.quantity,
        "line_total_paise": item.line_total_paise,
    }


def _request_fingerprint(
    *,
    actor_id: int,
    business_day_id: int,
    shift_id: int,
    bill_type: str,
    initial_items: list[dict[str, int]],
) -> str:
    return canonical_hash(
        {
            "scope": "installation",
            "actor_user_id": actor_id,
            "business_day_id": business_day_id,
            "shift_id": shift_id,
            "bill_type": bill_type,
            "initial_items": initial_items,
        }
    )


@require_permission(CREATE_BILLS)
def create_bill(
    session: Session,
    *,
    actor: models.User,
    client_request_uuid: UUID | str,
    bill_type: str,
    initial_items: list[dict[str, int] | Any] | None = None,
    now: datetime | None = None,
) -> int:
    current = _utc_now(now)
    normalized_type = bill_type.strip().casefold() if isinstance(bill_type, str) else ""
    raw_items = initial_items or []
    try:
        request = CreateBillInput.model_validate(
            {
                "client_request_uuid": client_request_uuid,
                "bill_type": normalized_type,
                "initial_items": [
                    item.model_dump() if hasattr(item, "model_dump") else item for item in raw_items
                ],
            }
        )
    except (ValidationError, TypeError, ValueError) as error:
        raise BillingValidationError(f"invalid bill request: {error}") from error
    request_uuid = str(request.client_request_uuid)
    normalized_items = [item.model_dump() for item in request.initial_items]

    begin_immediate(session)
    try:
        bill_actor = _actor(session, actor.id, CREATE_BILLS)
        existing = billing_repository.get_by_request_uuid(session, request_uuid)
        if existing is not None:
            fingerprint = _request_fingerprint(
                actor_id=bill_actor.id,
                business_day_id=existing.business_day_id,
                shift_id=existing.shift_id,
                bill_type=request.bill_type,
                initial_items=normalized_items,
            )
            if (
                existing.created_by_user_id != bill_actor.id
                or existing.request_fingerprint != fingerprint
                or existing.request_hash_version != CANONICAL_HASH_VERSION
            ):
                raise IdempotencyConflictError(
                    "client request UUID was already used with a different actor or payload"
                )
            existing_id = existing.id
            session.commit()
            return existing_id

        business_day = billing_repository.get_open_business_day(session)
        if business_day is None:
            raise BillingValidationError("a bill requires an open business day")
        shift = billing_repository.get_open_shift(
            session,
            user_id=bill_actor.id,
            business_day_id=business_day.id,
        )
        if shift is None:
            raise BillingValidationError(
                "open a shift linked to the active business day before creating a bill"
            )
        for item in normalized_items:
            _validate_quantity(session, item["quantity"])
            _validate_available_product(billing_repository.get_product(session, item["product_id"]))
        fingerprint = _request_fingerprint(
            actor_id=bill_actor.id,
            business_day_id=business_day.id,
            shift_id=shift.id,
            bill_type=request.bill_type,
            initial_items=normalized_items,
        )
        bill = models.Bill(
            bill_uuid=str(uuid4()),
            client_request_uuid=request_uuid,
            request_fingerprint=fingerprint,
            request_hash_version=CANONICAL_HASH_VERSION,
            created_by_user_id=bill_actor.id,
            current_operator_user_id=bill_actor.id,
            business_day_id=business_day.id,
            shift_id=shift.id,
            bill_type=request.bill_type,
            status="draft",
            version=1,
            subtotal_paise=0,
            discount_paise=0,
            final_total_paise=0,
            created_at=current,
            updated_at=current,
        )
        session.add(bill)
        session.flush()
        _append_event(
            session,
            bill,
            actor_id=bill_actor.id,
            event_type="bill_created",
            event_data={
                "bill_uuid": bill.bill_uuid,
                "client_request_uuid": request_uuid,
                "bill_type": request.bill_type,
                "business_day_id": business_day.id,
                "shift_id": shift.id,
            },
            reason=None,
            now=current,
        )
        for item_input in request.initial_items:
            item = _add_item_record(
                session,
                bill,
                product_id=item_input.product_id,
                quantity=item_input.quantity,
                now=current,
            )
            _append_event(
                session,
                bill,
                actor_id=bill_actor.id,
                event_type="item_added",
                event_data=_item_snapshot(item),
                reason=None,
                now=current,
            )
        subtotal = _bill_subtotal(session, bill.id)
        _set_totals(bill, subtotal=subtotal, discount=0)
        session.commit()
        return bill.id
    except IntegrityError as error:
        session.rollback()
        if "client_request_uuid" in str(error):
            raise IdempotencyConflictError(
                "client request UUID was already used with a different actor or payload"
            ) from error
        raise
    except Exception:
        session.rollback()
        raise


@require_permission(VIEW_BILL_HISTORY)
def get_bill(
    session: Session,
    *,
    actor: models.User,
    bill_id: int,
    reason: str | None = None,
    now: datetime | None = None,
) -> models.Bill:
    current = _utc_now(now)
    bill = _load_bill(session, bill_id)
    bill_actor = _actor(session, actor.id, VIEW_BILL_HISTORY)
    if bill_actor.id in {bill.created_by_user_id, bill.current_operator_user_id}:
        return bill
    begin_immediate(session)
    try:
        bill_actor = _actor(session, actor.id, VIEW_BILL_HISTORY)
        bill = _load_bill(session, bill_id, for_update=True)
        _ensure_access(session, bill, bill_actor, reason=reason, now=current)
        session.commit()
        return _load_bill(session, bill_id)
    except Exception:
        session.rollback()
        raise


@require_permission(VIEW_BILL_HISTORY)
def list_bills(
    session: Session,
    *,
    actor: models.User,
    status: str | None = None,
) -> list[models.Bill]:
    bill_actor = _actor(session, actor.id, VIEW_BILL_HISTORY)
    if status is not None and status not in {"draft", "held", "discarded"}:
        raise BillingValidationError("status must be draft, held or discarded")
    all_bills = billing_repository.list_bills_for_user(session, bill_actor.id)
    if status is not None:
        return [bill for bill in all_bills if bill.status == status]
    return all_bills


@require_permission(ACCESS_OTHER_HELD_BILL)
def list_other_held_bills(
    session: Session,
    *,
    actor: models.User,
    reason: str,
    now: datetime | None = None,
) -> list[models.Bill]:
    current = _utc_now(now)
    normalized_reason = _required_text(reason, field="held-bill access reason")
    begin_immediate(session)
    try:
        bill_actor = _actor(session, actor.id, ACCESS_OTHER_HELD_BILL)
        bills = billing_repository.list_other_held_bills(
            session,
            user_id=bill_actor.id,
        )
        for bill in bills:
            audit_service.log(
                session,
                user_id=bill_actor.id,
                action="cross_cashier_bill_access",
                entity="bills",
                entity_id=bill.id,
                old_value={"creator_user_id": bill.created_by_user_id, "status": bill.status},
                new_value={"accessing_user_id": bill_actor.id, "access_method": "held_bill_list"},
                reason=normalized_reason,
                now=current,
            )
        session.commit()
        return bills
    except Exception:
        session.rollback()
        raise


@require_permission(CREATE_BILLS)
def add_item(
    session: Session,
    *,
    actor: models.User,
    bill_id: int,
    expected_version: int,
    product_id: int,
    quantity: int,
    reason: str | None = None,
    now: datetime | None = None,
) -> int:
    current = _utc_now(now)
    normalized_reason = _optional_text(reason, field="reason")
    begin_immediate(session)
    try:
        bill_actor = _actor(session, actor.id, CREATE_BILLS)
        bill = _load_bill(session, bill_id, for_update=True)
        _check_version(bill, expected_version)
        _assert_draft(bill)
        cross_access = _ensure_access(
            session, bill, bill_actor, reason=normalized_reason, now=current
        )
        item = _add_item_record(
            session,
            bill,
            product_id=_positive_integer(product_id, field="product ID"),
            quantity=quantity,
            now=current,
        )
        subtotal = _bill_subtotal(session, bill.id)
        discount = _revalidate_discount_for_subtotal(session, bill, subtotal_paise=subtotal)
        _set_totals(bill, subtotal=subtotal, discount=discount)
        _touch_bill(bill, now=current)
        _append_event(
            session,
            bill,
            actor_id=bill_actor.id,
            event_type="item_added",
            event_data=_item_snapshot(item),
            reason=normalized_reason,
            now=current,
        )
        session.flush()
        if cross_access:
            _audit_cross_mutation(
                session, bill, bill_actor, "bill_item_added_by_manager", normalized_reason, current
            )
        item_id = item.id
        session.commit()
        return item_id
    except Exception:
        session.rollback()
        raise


@require_permission(CREATE_BILLS)
def update_item_quantity(
    session: Session,
    *,
    actor: models.User,
    bill_id: int,
    item_id: int,
    expected_version: int,
    quantity: int,
    reason: str | None = None,
    now: datetime | None = None,
) -> None:
    current = _utc_now(now)
    normalized_reason = _optional_text(reason, field="reason")
    begin_immediate(session)
    try:
        bill_actor = _actor(session, actor.id, CREATE_BILLS)
        bill = _load_bill(session, bill_id, for_update=True)
        _check_version(bill, expected_version)
        _assert_draft(bill)
        cross_access = _ensure_access(
            session, bill, bill_actor, reason=normalized_reason, now=current
        )
        item = billing_repository.get_bill_item(session, bill_id, item_id)
        if item is None:
            raise BillLineNotFoundError(f"bill item {item_id} was not found")
        new_quantity = _validate_quantity(session, quantity)
        old_quantity = item.quantity
        if new_quantity == old_quantity:
            session.commit()
            return
        item.quantity = new_quantity
        item.line_total_paise = item.unit_price_paise * new_quantity
        item.updated_at = current
        session.flush()
        subtotal = _bill_subtotal(session, bill.id)
        discount = _revalidate_discount_for_subtotal(session, bill, subtotal_paise=subtotal)
        _set_totals(bill, subtotal=subtotal, discount=discount)
        _touch_bill(bill, now=current)
        _append_event(
            session,
            bill,
            actor_id=bill_actor.id,
            event_type="quantity_changed",
            event_data={
                **_item_snapshot(item),
                "old_quantity": old_quantity,
                "new_quantity": new_quantity,
            },
            reason=normalized_reason,
            now=current,
        )
        if cross_access:
            _audit_cross_mutation(
                session,
                bill,
                bill_actor,
                "bill_quantity_changed_by_manager",
                normalized_reason,
                current,
            )
        session.commit()
    except Exception:
        session.rollback()
        raise


@require_permission(CREATE_BILLS)
def remove_item(
    session: Session,
    *,
    actor: models.User,
    bill_id: int,
    item_id: int,
    expected_version: int,
    reason: str | None = None,
    now: datetime | None = None,
) -> None:
    current = _utc_now(now)
    normalized_reason = _optional_text(reason, field="reason")
    begin_immediate(session)
    try:
        bill_actor = _actor(session, actor.id, CREATE_BILLS)
        bill = _load_bill(session, bill_id, for_update=True)
        _check_version(bill, expected_version)
        _assert_draft(bill)
        cross_access = _ensure_access(
            session, bill, bill_actor, reason=normalized_reason, now=current
        )
        item = billing_repository.get_bill_item(session, bill_id, item_id)
        if item is None:
            raise BillLineNotFoundError(f"bill item {item_id} was not found")
        item_data = _item_snapshot(item)
        session.delete(item)
        session.flush()
        subtotal = _bill_subtotal(session, bill.id)
        discount = _revalidate_discount_for_subtotal(session, bill, subtotal_paise=subtotal)
        _set_totals(bill, subtotal=subtotal, discount=discount)
        _touch_bill(bill, now=current)
        _append_event(
            session,
            bill,
            actor_id=bill_actor.id,
            event_type="item_removed",
            event_data=item_data,
            reason=normalized_reason,
            now=current,
        )
        if cross_access:
            _audit_cross_mutation(
                session,
                bill,
                bill_actor,
                "bill_item_removed_by_manager",
                normalized_reason,
                current,
            )
        session.commit()
    except Exception:
        session.rollback()
        raise


@require_permission(APPLY_DISCOUNT)
def set_discount(
    session: Session,
    *,
    actor: models.User,
    bill_id: int,
    expected_version: int,
    discount_type: str,
    discount_value: int,
    reason: str,
    approver_session: AuthSession | None = None,
    approver_pin: str | None = None,
    now: datetime | None = None,
) -> None:
    current = _utc_now(now)
    normalized_reason = _required_text(reason, field="discount reason")
    normalized_type = discount_type.strip().casefold() if isinstance(discount_type, str) else ""
    if normalized_type not in {"percentage", "fixed"}:
        raise DiscountValidationError("discount type must be percentage or fixed")
    value = _positive_integer(discount_value, field="discount value")
    if normalized_type == "percentage" and value > 10000:
        raise DiscountValidationError("percentage discount cannot exceed 100 percent")

    # PIN verification owns and commits its authentication audit transaction. Do it
    # before acquiring the billing write transaction, then recheck every billing fact.
    preview_actor = _actor(session, actor.id, APPLY_DISCOUNT)
    preview_bill = _load_bill(session, bill_id, for_update=True)
    _check_version(preview_bill, expected_version)
    _assert_draft(preview_bill)
    _ensure_access(
        session,
        preview_bill,
        preview_actor,
        reason=normalized_reason,
        now=current,
        allow_cross_cashier=False,
    )
    proposed_discount = _discount_amount(
        preview_bill.subtotal_paise,
        discount_type=normalized_type,
        value=value,
    )
    if preview_bill.subtotal_paise <= 0:
        raise DiscountValidationError("subtotal must be positive before applying a discount")
    if proposed_discount > preview_bill.subtotal_paise:
        raise DiscountValidationError("discount cannot exceed the bill subtotal")
    preview_required_role = _required_approver_role(
        session,
        preview_actor,
        discount_paise=proposed_discount,
        subtotal_paise=preview_bill.subtotal_paise,
    )
    verified_approver_id: int | None = None
    verified_approver_role: str | None = None
    if preview_required_role is not None:
        if approver_session is None or not approver_pin:
            raise DiscountApprovalRequiredError(
                f"a higher-role {preview_required_role} PIN is required"
            )
        possible_approver = session.scalar(
            select(models.User)
            .options(joinedload(models.User.role))
            .where(models.User.id == approver_session.user_id)
        )
        if (
            possible_approver is None
            or not possible_approver.is_active
            or possible_approver.id == preview_actor.id
            or possible_approver.role.name != preview_required_role
            or _ROLE_RANK.get(possible_approver.role.name, -1)
            <= _ROLE_RANK.get(preview_actor.role.name, -1)
        ):
            raise DiscountApprovalRequiredError(
                f"approval must come from a higher-role {preview_required_role}"
            )
        auth_service.verify_pin(session, approver_session, pin=approver_pin, now=current)
        verified_approver_id = approver_session.user_id
        verified_approver_role = possible_approver.role.name

    begin_immediate(session)
    try:
        bill_actor = _actor(session, actor.id, APPLY_DISCOUNT)
        bill = _load_bill(session, bill_id, for_update=True)
        _check_version(bill, expected_version)
        _assert_draft(bill)
        current_discount = _discount_amount(
            bill.subtotal_paise,
            discount_type=normalized_type,
            value=value,
        )
        if current_discount > bill.subtotal_paise:
            raise DiscountValidationError("discount cannot exceed the bill subtotal")
        required_role = _required_approver_role(
            session,
            bill_actor,
            discount_paise=current_discount,
            subtotal_paise=bill.subtotal_paise,
        )
        if required_role != preview_required_role:
            raise DiscountApprovalRequiredError("discount policy changed; retry the approval")
        approver_id = None
        approved_at = None
        if required_role is not None:
            approver = session.scalar(
                select(models.User)
                .options(joinedload(models.User.role))
                .where(models.User.id == verified_approver_id)
            )
            if (
                approver is None
                or not approver.is_active
                or approver.role.name != required_role
                or verified_approver_role != required_role
            ):
                raise DiscountApprovalRequiredError("the required approver is no longer available")
            approver_id = approver.id
            approved_at = current

        old_value = {
            "discount_paise": bill.discount_paise,
            "discount_input_type": bill.discount_input_type,
            "discount_input_value": bill.discount_input_value,
        }
        bill.discount_input_type = normalized_type
        bill.discount_input_value = value
        bill.discount_reason = normalized_reason
        bill.discount_actor_user_id = bill_actor.id
        bill.discount_approver_user_id = approver_id
        bill.discount_approved_at = approved_at
        _set_totals(bill, subtotal=bill.subtotal_paise, discount=current_discount)
        _touch_bill(bill, now=current)
        effective_bp = _effective_basis_points(current_discount, bill.subtotal_paise)
        _append_event(
            session,
            bill,
            actor_id=bill_actor.id,
            event_type="discount_set",
            event_data={
                "discount_type": normalized_type,
                "discount_value": value,
                "discount_paise": current_discount,
                "effective_basis_points": str(effective_bp),
                "approver_user_id": approver_id,
            },
            reason=normalized_reason,
            now=current,
        )
        audit_service.log(
            session,
            user_id=bill_actor.id,
            action="bill_discount_set",
            entity="bills",
            entity_id=bill.id,
            old_value=old_value,
            new_value={
                "discount_paise": current_discount,
                "discount_type": normalized_type,
                "discount_value": value,
                "effective_basis_points": str(effective_bp),
                "actor_user_id": bill_actor.id,
                "approver_user_id": approver_id,
                "approved_at": approved_at,
            },
            reason=normalized_reason,
            now=current,
        )
        if approver_id is not None:
            audit_service.log(
                session,
                user_id=bill_actor.id,
                action="bill_discount_approved",
                entity="bills",
                entity_id=bill.id,
                old_value=old_value,
                new_value={
                    "discount_paise": current_discount,
                    "effective_basis_points": str(effective_bp),
                    "approver_user_id": approver_id,
                    "approved_at": current,
                },
                reason=normalized_reason,
                now=current,
            )
        session.commit()
    except Exception:
        session.rollback()
        raise


@require_permission(APPLY_DISCOUNT)
def clear_discount(
    session: Session,
    *,
    actor: models.User,
    bill_id: int,
    expected_version: int,
    reason: str | None = None,
    now: datetime | None = None,
) -> None:
    current = _utc_now(now)
    normalized_reason = _required_text(reason or "", field="discount clearing reason")
    begin_immediate(session)
    try:
        bill_actor = _actor(session, actor.id, APPLY_DISCOUNT)
        bill = _load_bill(session, bill_id, for_update=True)
        _check_version(bill, expected_version)
        _assert_draft(bill)
        cross_access = _ensure_access(
            session, bill, bill_actor, reason=normalized_reason, now=current
        )
        if bill.discount_input_type is None:
            session.commit()
            return
        old_value = {
            "discount_paise": bill.discount_paise,
            "discount_type": bill.discount_input_type,
            "discount_value": bill.discount_input_value,
            "actor_user_id": bill.discount_actor_user_id,
            "approver_user_id": bill.discount_approver_user_id,
        }
        bill.discount_input_type = None
        bill.discount_input_value = None
        bill.discount_reason = None
        bill.discount_actor_user_id = None
        bill.discount_approver_user_id = None
        bill.discount_approved_at = None
        _set_totals(bill, subtotal=bill.subtotal_paise, discount=0)
        _touch_bill(bill, now=current)
        _append_event(
            session,
            bill,
            actor_id=bill_actor.id,
            event_type="discount_cleared",
            event_data={"old": old_value},
            reason=normalized_reason,
            now=current,
        )
        audit_service.log(
            session,
            user_id=bill_actor.id,
            action="bill_discount_cleared",
            entity="bills",
            entity_id=bill.id,
            old_value=old_value,
            new_value={"discount_paise": 0},
            reason=normalized_reason,
            now=current,
        )
        if cross_access:
            _audit_cross_mutation(
                session,
                bill,
                bill_actor,
                "bill_discount_cleared_by_manager",
                normalized_reason,
                current,
            )
        session.commit()
    except Exception:
        session.rollback()
        raise


@require_permission(CREATE_BILLS)
def hold_bill(
    session: Session,
    *,
    actor: models.User,
    bill_id: int,
    expected_version: int,
    reason: str | None = None,
    now: datetime | None = None,
) -> None:
    current = _utc_now(now)
    normalized_reason = _required_text(reason or "", field="hold reason")
    begin_immediate(session)
    try:
        bill_actor = _actor(session, actor.id, CREATE_BILLS)
        bill = _load_bill(session, bill_id, for_update=True)
        _check_version(bill, expected_version)
        _assert_draft(bill)
        cross_access = _ensure_access(
            session, bill, bill_actor, reason=normalized_reason, now=current
        )
        bill.status = "held"
        _touch_bill(bill, now=current)
        _append_event(
            session,
            bill,
            actor_id=bill_actor.id,
            event_type="bill_held",
            event_data={"status": "held"},
            reason=normalized_reason,
            now=current,
        )
        audit_service.log(
            session,
            user_id=bill_actor.id,
            action="bill_held",
            entity="bills",
            entity_id=bill.id,
            old_value={"status": "draft"},
            new_value={"status": "held"},
            reason=normalized_reason,
            now=current,
        )
        if cross_access:
            _audit_cross_mutation(
                session, bill, bill_actor, "held_bill_overridden", normalized_reason, current
            )
        session.commit()
    except Exception:
        session.rollback()
        raise


@require_permission(CREATE_BILLS)
def resume_bill(
    session: Session,
    *,
    actor: models.User,
    bill_id: int,
    expected_version: int,
    reason: str | None = None,
    now: datetime | None = None,
) -> None:
    current = _utc_now(now)
    normalized_reason = _required_text(reason or "", field="resume reason")
    begin_immediate(session)
    try:
        bill_actor = _actor(session, actor.id, CREATE_BILLS)
        bill = _load_bill(session, bill_id, for_update=True)
        _check_version(bill, expected_version)
        if bill.status != "held":
            raise BillStateError("only held bills can be resumed")
        _ensure_access(session, bill, bill_actor, reason=normalized_reason, now=current)
        bill.status = "draft"
        bill.current_operator_user_id = bill_actor.id
        _touch_bill(bill, now=current)
        _append_event(
            session,
            bill,
            actor_id=bill_actor.id,
            event_type="bill_resumed",
            event_data={"status": "draft", "current_operator_user_id": bill_actor.id},
            reason=normalized_reason,
            now=current,
        )
        audit_service.log(
            session,
            user_id=bill_actor.id,
            action="bill_resumed",
            entity="bills",
            entity_id=bill.id,
            old_value={"status": "held"},
            new_value={"status": "draft", "current_operator_user_id": bill_actor.id},
            reason=normalized_reason,
            now=current,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise


@require_permission(CREATE_BILLS)
def discard_bill(
    session: Session,
    *,
    actor: models.User,
    bill_id: int,
    expected_version: int,
    reason: str,
    now: datetime | None = None,
) -> None:
    current = _utc_now(now)
    normalized_reason = _required_text(reason, field="discard reason")
    begin_immediate(session)
    try:
        bill_actor = _actor(session, actor.id, CREATE_BILLS)
        bill = _load_bill(session, bill_id, for_update=True)
        _check_version(bill, expected_version)
        if bill.status not in {"draft", "held"}:
            raise BillStateError("only draft or held bills can be discarded")
        old_status = bill.status
        cross_access = _ensure_access(
            session, bill, bill_actor, reason=normalized_reason, now=current
        )
        bill.status = "discarded"
        bill.discarded_at = current
        _touch_bill(bill, now=current)
        _append_event(
            session,
            bill,
            actor_id=bill_actor.id,
            event_type="bill_discarded",
            event_data={"status": "discarded", "discarded_at": current},
            reason=normalized_reason,
            now=current,
        )
        if cross_access:
            _audit_cross_mutation(
                session,
                bill,
                bill_actor,
                "held_bill_discarded_by_manager",
                normalized_reason,
                current,
            )
        audit_service.log(
            session,
            user_id=bill_actor.id,
            action="bill_discarded",
            entity="bills",
            entity_id=bill.id,
            old_value={"status": old_status},
            new_value={"status": "discarded", "discarded_at": current},
            reason=normalized_reason,
            now=current,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise


@require_permission(MANAGE_SETTINGS)
def set_role_discount_limit(
    session: Session,
    *,
    actor: models.User,
    role_name: str,
    max_discount_basis_points: int | None,
    reason: str,
    now: datetime | None = None,
) -> None:
    current = _utc_now(now)
    normalized_reason = _required_text(reason, field="discount policy change reason")
    if isinstance(max_discount_basis_points, bool) or (
        max_discount_basis_points is not None
        and (
            not isinstance(max_discount_basis_points, int)
            or not 0 <= max_discount_basis_points <= 10000
        )
    ):
        raise BillingValidationError("discount limit must be integer basis points from 0 to 10000")
    if role_name == "Owner" and max_discount_basis_points is not None:
        raise BillingValidationError("Owner discount policy must remain unrestricted")
    if role_name != "Owner" and max_discount_basis_points is None:
        raise BillingValidationError("only the Owner policy may be unrestricted")
    begin_immediate(session)
    try:
        owner = _actor(session, actor.id, MANAGE_SETTINGS)
        if owner.role.name != "Owner":
            raise AuthorizationError("only the Owner can change discount policies")
        role = session.scalar(select(models.Role).where(models.Role.name == role_name))
        if role is None:
            raise BillingConfigurationError(f"role {role_name!r} was not found")
        policy = billing_repository.get_discount_policy(session, role.id)
        if policy is None:
            raise BillingConfigurationError(f"discount policy missing for role {role_name}")
        old_limit = policy.max_discount_basis_points
        if old_limit == max_discount_basis_points:
            session.commit()
            return
        policy.max_discount_basis_points = max_discount_basis_points
        active_bills = (
            session.scalars(
                select(models.Bill)
                .options(
                    joinedload(models.Bill.discount_actor).joinedload(models.User.role),
                    joinedload(models.Bill.discount_approver).joinedload(models.User.role),
                )
                .where(
                    models.Bill.status.in_(("draft", "held")),
                    models.Bill.discount_actor_user_id.is_not(None),
                )
            )
            .unique()
            .all()
        )
        for bill in active_bills:
            discount_actor = bill.discount_actor
            if discount_actor is None:
                continue
            required_role = _required_approver_role(
                session,
                discount_actor,
                discount_paise=bill.discount_paise,
                subtotal_paise=bill.subtotal_paise,
            )
            if required_role is not None and not _has_valid_discount_approver(
                session,
                bill,
                required_role=required_role,
            ):
                raise DiscountValidationError(
                    "discount limit cannot change while an active bill needs a new higher-role approval"
                )
        policy.updated_by_user_id = owner.id
        policy.updated_at = current
        audit_service.log(
            session,
            user_id=owner.id,
            action="discount_policy_changed",
            entity="discount_policies",
            entity_id=role_name,
            old_value={"max_discount_basis_points": old_limit},
            new_value={"max_discount_basis_points": max_discount_basis_points},
            reason=normalized_reason,
            now=current,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise


@require_permission(MANAGE_SETTINGS)
def get_role_discount_limits(
    session: Session,
    *,
    actor: models.User,
) -> dict[str, int | None]:
    """Return current role discount caps for the Owner settings view."""
    current_actor = _actor(session, actor.id, MANAGE_SETTINGS)
    if current_actor.role.name != "Owner":
        raise AuthorizationError("only the Owner can view discount policy settings")
    policies = billing_repository.get_role_discount_policies(session)
    return {policy.role.name: policy.max_discount_basis_points for policy in policies}


@require_permission(MANAGE_SETTINGS)
def get_max_quantity_per_line(session: Session, *, actor: models.User) -> int:
    current_actor = _actor(session, actor.id, MANAGE_SETTINGS)
    if current_actor.role.name != "Owner":
        raise AuthorizationError("only the Owner can view billing settings")
    return _max_quantity(session)


@require_permission(CHANGE_DISH_PRICE)
def reprice_held_bill_item(
    session: Session,
    *,
    actor: models.User,
    bill_id: int,
    item_id: int,
    expected_version: int,
    new_unit_price_paise: int,
    reason: str,
    now: datetime | None = None,
) -> None:
    current = _utc_now(now)
    normalized_reason = _required_text(reason, field="held-bill repricing reason")
    new_price = _paise(new_unit_price_paise, field="new unit price")
    begin_immediate(session)
    try:
        owner = _actor(session, actor.id, CHANGE_DISH_PRICE)
        if owner.role.name != "Owner":
            raise AuthorizationError("only the Owner may reprice a held bill")
        bill = _load_bill(session, bill_id, for_update=True)
        _check_version(bill, expected_version)
        if bill.status != "held":
            raise BillStateError("only held bills may be explicitly repriced")
        _ensure_access(
            session,
            bill,
            owner,
            reason=normalized_reason,
            now=current,
            allow_cross_cashier=True,
        )
        item = billing_repository.get_bill_item(session, bill_id, item_id)
        if item is None:
            raise BillLineNotFoundError(f"bill item {item_id} was not found")
        old_price = item.unit_price_paise
        if new_price == old_price:
            raise BillingValidationError("new unit price must differ from the current price")
        old_line_total = item.line_total_paise
        item.unit_price_paise = new_price
        item.line_total_paise = new_price * item.quantity
        item.updated_at = current
        session.flush()
        subtotal = _bill_subtotal(session, bill.id)
        discount = _revalidate_discount_for_subtotal(session, bill, subtotal_paise=subtotal)
        _set_totals(bill, subtotal=subtotal, discount=discount)
        _touch_bill(bill, now=current)
        event_data = {
            "item_id": item.id,
            "product_code_snapshot": item.product_code_snapshot,
            "product_name_snapshot": item.product_name_snapshot,
            "old_unit_price_paise": old_price,
            "new_unit_price_paise": new_price,
            "old_line_total_paise": old_line_total,
            "new_line_total_paise": item.line_total_paise,
        }
        _append_event(
            session,
            bill,
            actor_id=owner.id,
            event_type="bill_item_repriced",
            event_data=event_data,
            reason=normalized_reason,
            now=current,
        )
        audit_service.log(
            session,
            user_id=owner.id,
            action="bill_item_repriced",
            entity="bill_items",
            entity_id=item.id,
            old_value={
                "unit_price_paise": old_price,
                "line_total_paise": old_line_total,
                "bill_id": bill.id,
            },
            new_value={
                "unit_price_paise": new_price,
                "line_total_paise": item.line_total_paise,
                "bill_id": bill.id,
                "bill_version": bill.version,
            },
            reason=normalized_reason,
            now=current,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise


@require_permission(MANAGE_SETTINGS)
def set_max_quantity_per_line(
    session: Session,
    *,
    actor: models.User,
    maximum: int,
    now: datetime | None = None,
) -> None:
    current = _utc_now(now)
    normalized_maximum = _positive_integer(maximum, field="maximum quantity per line")
    begin_immediate(session)
    try:
        owner = _actor(session, actor.id, MANAGE_SETTINGS)
        if owner.role.name != "Owner":
            raise AuthorizationError("only the Owner can change the line quantity limit")
        settings = billing_repository.get_billing_settings(session)
        if settings is None:
            raise BillingConfigurationError("billing settings row is missing")
        old_maximum = settings.max_quantity_per_line
        if old_maximum == normalized_maximum:
            session.commit()
            return
        largest_active_line = session.scalar(
            select(func.max(models.BillItem.quantity))
            .join(models.Bill, models.Bill.id == models.BillItem.bill_id)
            .where(models.Bill.status.in_(("draft", "held")))
        )
        if largest_active_line is not None and largest_active_line > normalized_maximum:
            raise BillingValidationError(
                "quantity limit cannot be lowered below a quantity already used on an active bill"
            )
        settings.max_quantity_per_line = normalized_maximum
        settings.updated_by_user_id = owner.id
        settings.updated_at = current
        audit_service.log(
            session,
            user_id=owner.id,
            action="billing_quantity_limit_changed",
            entity="billing_settings",
            entity_id=settings.id,
            old_value={"max_quantity_per_line": old_maximum},
            new_value={"max_quantity_per_line": normalized_maximum},
            reason="Owner changed the maximum quantity per bill line",
            now=current,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise


def _audit_cross_mutation(
    session: Session,
    bill: models.Bill,
    actor: models.User,
    action: str,
    reason: str | None,
    now: datetime,
) -> None:
    audit_service.log(
        session,
        user_id=actor.id,
        action=action,
        entity="bills",
        entity_id=bill.id,
        old_value={"creator_user_id": bill.created_by_user_id},
        new_value={"acting_user_id": actor.id, "status": bill.status},
        reason=reason,
        now=now,
    )
