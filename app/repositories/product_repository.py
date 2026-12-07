from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload

from app.models import Category, Product, ProductPriceHistory


def get_by_id(session: Session, product_id: int) -> Product | None:
    return session.scalar(
        select(Product)
        .options(joinedload(Product.category))
        .where(Product.id == product_id)
    )


def next_product_code(session: Session) -> str:
    codes = session.scalars(
        select(Product.product_code).where(Product.product_code.like("DISH%"))
    ).all()
    highest = 0
    for code in codes:
        suffix = code[4:]
        if suffix.isdigit():
            highest = max(highest, int(suffix))
    return f"DISH{highest + 1:04d}"


def add(session: Session, product: Product) -> Product:
    session.add(product)
    session.flush()
    return product


def add_price_history(session: Session, history: ProductPriceHistory) -> ProductPriceHistory:
    session.add(history)
    session.flush()
    return history


def search(
    session: Session,
    *,
    query: str | None = None,
    category_id: int | None = None,
    active_only: bool = True,
    include_unavailable: bool = True,
) -> list[Product]:
    statement = (
        select(Product)
        .join(Product.category)
        .options(joinedload(Product.category))
        .order_by(Product.product_code)
    )
    if active_only:
        statement = statement.where(
            Product.is_active.is_(True),
            Category.is_active.is_(True),
        )
    if not include_unavailable:
        statement = statement.where(Product.is_available.is_(True))
    if category_id is not None:
        statement = statement.where(Product.category_id == category_id)
    normalized_query = query.strip() if query is not None else ""
    if normalized_query:
        pattern = f"%{normalized_query}%"
        statement = statement.where(
            or_(
                Product.product_code.ilike(pattern),
                Product.name_en.ilike(pattern),
                Product.name_ta.ilike(pattern),
            )
        )
    return list(session.scalars(statement).all())
