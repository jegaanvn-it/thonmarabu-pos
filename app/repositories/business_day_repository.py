from __future__ import annotations

from datetime import date

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.models import Bill, BusinessDay, CancellationRequest, Invoice


def get_open(session: Session) -> BusinessDay | None:
    return session.scalar(
        select(BusinessDay)
        .where(BusinessDay.status == "open")
        .order_by(BusinessDay.id.desc())
    )


def get_latest_closed_date(session: Session) -> date | None:
    return session.scalar(
        select(BusinessDay.business_date)
        .where(BusinessDay.status == "closed")
        .order_by(BusinessDay.business_date.desc())
        .limit(1)
    )


def count_held_bills(session: Session, business_day_id: int) -> int:
    return int(
        session.scalar(
            select(func.count()).select_from(Bill).where(
                Bill.business_day_id == business_day_id,
                Bill.status == "held",
            )
        )
        or 0
    )


def count_active_bills(session: Session, business_day_id: int) -> int:
    return int(
        session.scalar(
            select(func.count()).select_from(Bill).where(
                Bill.business_day_id == business_day_id,
                Bill.status.in_(("draft", "held")),
                ~exists(select(Invoice.id).where(Invoice.bill_id == Bill.id)),
            )
        )
        or 0
    )


def count_pending_cancellations(session: Session, business_day_id: int) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(CancellationRequest)
            .join(Invoice, Invoice.id == CancellationRequest.invoice_id)
            .where(
                Invoice.business_day_id == business_day_id,
                CancellationRequest.status == "pending",
            )
        )
        or 0
    )


def add(session: Session, business_day: BusinessDay) -> BusinessDay:
    session.add(business_day)
    session.flush()
    return business_day
