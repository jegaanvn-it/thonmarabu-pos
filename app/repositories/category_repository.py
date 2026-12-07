from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Category


def get_by_id(session: Session, category_id: int) -> Category | None:
    return session.get(Category, category_id)


def name_conflict(
    session: Session,
    name: str,
    *,
    exclude_id: int | None = None,
) -> bool:
    normalized = name.casefold()
    statement = select(Category.id, Category.name)
    if exclude_id is not None:
        statement = statement.where(Category.id != exclude_id)
    return any(
        category_name.strip().casefold() == normalized
        for _, category_name in session.execute(statement)
    )


def add(session: Session, category: Category) -> Category:
    session.add(category)
    session.flush()
    return category


def list_categories(session: Session, *, active_only: bool = True) -> list[Category]:
    statement = select(Category).order_by(Category.sort_order, Category.name)
    if active_only:
        statement = statement.where(Category.is_active.is_(True))
    return list(session.scalars(statement).all())
