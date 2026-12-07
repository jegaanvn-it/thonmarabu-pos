from __future__ import annotations

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session, joinedload

from app.models import Bill, Invoice, Shift


def get_by_id(session: Session, shift_id: int) -> Shift | None:
    return session.get(Shift, shift_id)


def get_open_for_user(session: Session, user_id: int) -> Shift | None:
    return session.scalar(
        select(Shift)
        .where(
            Shift.user_id == user_id,
            Shift.status == "open",
        )
        .order_by(Shift.id.desc())
    )


def list_for_business_day(session: Session, business_day_id: int) -> list[Shift]:
    return list(
        session.scalars(
            select(Shift)
            .options(joinedload(Shift.owner), joinedload(Shift.closed_by))
            .where(Shift.business_day_id == business_day_id)
            .order_by(Shift.opened_at.desc(), Shift.id.desc())
        ).all()
    )


def count_open_for_business_day(session: Session, business_day_id: int) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(Shift)
            .where(
                Shift.business_day_id == business_day_id,
                Shift.status == "open",
            )
        )
        or 0
    )


def count_active_bills(session: Session, shift_id: int) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(Bill)
            .where(
                Bill.shift_id == shift_id,
                Bill.status.in_(("draft", "held")),
            ~exists(select(Invoice.id).where(Invoice.bill_id == Bill.id)),
            )
        )
        or 0
    )


def add(session: Session, shift: Shift) -> Shift:
    session.add(shift)
    session.flush()
    return shift
