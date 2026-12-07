from __future__ import annotations

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.models import (
    Bill,
    BillEvent,
    BillingSettings,
    BillItem,
    BusinessDay,
    DiscountPolicy,
    Invoice,
    Product,
    Shift,
)


def get_open_business_day(session: Session) -> BusinessDay | None:
    return session.scalar(select(BusinessDay).where(BusinessDay.status == "open"))


def get_open_shift(session: Session, *, user_id: int, business_day_id: int) -> Shift | None:
    return session.scalar(
        select(Shift).where(
            Shift.user_id == user_id,
            Shift.business_day_id == business_day_id,
            Shift.status == "open",
        )
    )


def get_bill(session: Session, bill_id: int) -> Bill | None:
    return session.scalar(
        select(Bill)
        .options(
            joinedload(Bill.items).joinedload(BillItem.product).joinedload(Product.category),
            joinedload(Bill.events),
        )
        .where(Bill.id == bill_id)
    )


def get_bill_for_update(session: Session, bill_id: int) -> Bill | None:
    return session.scalar(
        select(Bill)
        .options(joinedload(Bill.items).joinedload(BillItem.product).joinedload(Product.category))
        .where(Bill.id == bill_id)
    )


def get_by_request_uuid(session: Session, request_uuid: str) -> Bill | None:
    return session.scalar(
        select(Bill).where(Bill.client_request_uuid == request_uuid)
    )


def get_product(session: Session, product_id: int) -> Product | None:
    return session.scalar(
        select(Product)
        .options(joinedload(Product.category))
        .where(Product.id == product_id)
    )


def get_bill_item(session: Session, bill_id: int, item_id: int) -> BillItem | None:
    return session.scalar(
        select(BillItem)
        .options(joinedload(BillItem.product).joinedload(Product.category))
        .where(BillItem.bill_id == bill_id, BillItem.id == item_id)
    )


def next_line_number(session: Session, bill_id: int) -> int:
    current = session.scalar(
        select(func.max(BillItem.line_number)).where(BillItem.bill_id == bill_id)
    )
    return (current or 0) + 1


def next_event_sequence(session: Session, bill_id: int) -> int:
    current = session.scalar(
        select(func.max(BillEvent.event_sequence)).where(BillEvent.bill_id == bill_id)
    )
    return (current or 0) + 1


def get_billing_settings(session: Session) -> BillingSettings | None:
    return session.get(BillingSettings, 1)


def get_discount_policy(session: Session, role_id: int) -> DiscountPolicy | None:
    return session.scalar(
        select(DiscountPolicy).where(DiscountPolicy.role_id == role_id)
    )


def get_role_discount_policies(session: Session) -> list[DiscountPolicy]:
    return list(session.scalars(select(DiscountPolicy).order_by(DiscountPolicy.id)).all())


def count_held_for_business_day(session: Session, business_day_id: int) -> int:
    return int(
        session.scalar(
            select(func.count()).select_from(Bill).where(
                Bill.business_day_id == business_day_id,
                Bill.status == "held",
            )
        )
        or 0
    )


def list_bills(session: Session, *, creator_user_id: int | None = None) -> list[Bill]:
    statement = (
        select(Bill)
        .options(joinedload(Bill.items).joinedload(BillItem.product))
        .where(~exists(select(Invoice.id).where(Invoice.bill_id == Bill.id)))
        .order_by(Bill.created_at.desc(), Bill.id.desc())
    )
    if creator_user_id is not None:
        statement = statement.where(Bill.created_by_user_id == creator_user_id)
    return list(session.scalars(statement).unique().all())


def list_bills_for_user(session: Session, user_id: int) -> list[Bill]:
    statement = (
        select(Bill)
        .options(joinedload(Bill.items).joinedload(BillItem.product))
        .where(
            ~exists(select(Invoice.id).where(Invoice.bill_id == Bill.id)),
            or_(
                Bill.created_by_user_id == user_id,
                Bill.current_operator_user_id == user_id,
            )
        )
        .order_by(Bill.created_at.desc(), Bill.id.desc())
    )
    return list(session.scalars(statement).unique().all())


def list_other_held_bills(session: Session, *, user_id: int) -> list[Bill]:
    statement = (
        select(Bill)
        .options(joinedload(Bill.items).joinedload(BillItem.product))
        .where(
            ~exists(select(Invoice.id).where(Invoice.bill_id == Bill.id)),
            Bill.status == "held",
            Bill.created_by_user_id != user_id,
            or_(Bill.current_operator_user_id.is_(None), Bill.current_operator_user_id != user_id),
        )
        .order_by(Bill.created_at, Bill.id)
    )
    return list(session.scalars(statement).unique().all())


def is_product_available(product: Product | None) -> bool:
    return bool(
        product is not None
        and product.is_active
        and product.is_available
        and product.category.is_active
    )
