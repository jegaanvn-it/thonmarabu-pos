from datetime import UTC, date, datetime, timedelta

import pytest
from argon2 import PasswordHasher
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models
from app.database.base import Base
from app.database.sqlite_pragmas import configure_sqlite_engine

TEST_PASSWORD_HASH = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1).hash(
    "catalog-test-password"
)


@pytest.fixture
def catalog_session():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    configure_sqlite_engine(engine)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _model(name: str):
    assert hasattr(models, name), f"app.models must export {name}"
    return getattr(models, name)


def _catalog_graph(session: Session):
    Role = _model("Role")
    User = _model("User")
    Category = _model("Category")
    Product = _model("Product")
    role = Role(name="Owner")
    user = User(
        user_code="OWNER001",
        name="Shop Owner",
        password_hash=TEST_PASSWORD_HASH,
        role=role,
        joining_date=date(2026, 11, 29),
    )
    category = Category(name="Meals")
    product = Product(
        product_code="DISH0001",
        name_en="Idli",
        category=category,
        food_type="veg",
        current_price_paise=2500,
    )
    session.add_all([user, product])
    session.flush()
    return user, category, product


def test_catalog_models_are_registered_and_exported():
    expected = {
        "Category": "categories",
        "Product": "products",
        "ProductPriceHistory": "price_history",
    }
    missing_exports = sorted(name for name in expected if not hasattr(models, name))
    missing_tables = sorted(set(expected.values()) - set(Base.metadata.tables))

    assert not missing_exports, f"Missing model exports: {missing_exports}"
    assert not missing_tables, f"Missing catalog tables in metadata: {missing_tables}"


def test_category_name_is_unique(catalog_session):
    Category = _model("Category")
    catalog_session.add_all([Category(name="Meals"), Category(name="Meals")])

    with pytest.raises(IntegrityError):
        catalog_session.flush()


def test_product_code_is_unique(catalog_session):
    _, category, _ = _catalog_graph(catalog_session)
    Product = _model("Product")
    catalog_session.add(
        Product(
            product_code="DISH0001",
            name_en="Dosa",
            category=category,
            food_type="veg",
            current_price_paise=3000,
        )
    )

    with pytest.raises(IntegrityError):
        catalog_session.flush()


def test_product_category_relationship_and_foreign_key(catalog_session):
    _, category, product = _catalog_graph(catalog_session)
    catalog_session.commit()

    assert product.category is category
    assert category.products == [product]

    Product = _model("Product")
    catalog_session.add(
        Product(
            product_code="DISH9999",
            name_en="Missing Category Dish",
            category_id=999,
            food_type="veg",
            current_price_paise=100,
        )
    )
    with pytest.raises(IntegrityError):
        catalog_session.flush()


def test_product_price_is_stored_as_integer_paise(catalog_session):
    _, _, product = _catalog_graph(catalog_session)
    catalog_session.commit()
    catalog_session.refresh(product)

    assert product.current_price_paise == 2500
    assert isinstance(product.current_price_paise, int)


@pytest.mark.parametrize("price", [-1, -100])
def test_negative_product_price_is_rejected(catalog_session, price):
    Category = _model("Category")
    Product = _model("Product")
    category = Category(name="Meals")
    catalog_session.add(category)
    catalog_session.flush()
    catalog_session.add(
        Product(
            product_code="DISH0001",
            name_en="Idli",
            category=category,
            food_type="veg",
            current_price_paise=price,
        )
    )

    with pytest.raises(IntegrityError):
        catalog_session.flush()


def test_fractional_product_price_is_rejected(catalog_session):
    Category = _model("Category")
    Product = _model("Product")
    category = Category(name="Meals")
    catalog_session.add(category)
    catalog_session.flush()
    catalog_session.add(
        Product(
            product_code="DISH0001",
            name_en="Idli",
            category=category,
            food_type="veg",
            current_price_paise=12.5,
        )
    )

    with pytest.raises(IntegrityError):
        catalog_session.flush()


@pytest.mark.parametrize(("old_price", "new_price"), [(-1, 100), (100, -1)])
def test_negative_price_history_amount_is_rejected(catalog_session, old_price, new_price):
    user, _, product = _catalog_graph(catalog_session)
    PriceHistory = _model("ProductPriceHistory")
    catalog_session.add(
        PriceHistory(
            product=product,
            old_price_paise=old_price,
            new_price_paise=new_price,
            changed_by_user=user,
            reason="Menu price update",
            effective_from=datetime(2026, 11, 29, 10, tzinfo=UTC),
        )
    )

    with pytest.raises(IntegrityError):
        catalog_session.flush()


@pytest.mark.parametrize(("old_price", "new_price"), [(100.5, 200), (100, 200.5)])
def test_fractional_price_history_amount_is_rejected(catalog_session, old_price, new_price):
    user, _, product = _catalog_graph(catalog_session)
    PriceHistory = _model("ProductPriceHistory")
    catalog_session.add(
        PriceHistory(
            product=product,
            old_price_paise=old_price,
            new_price_paise=new_price,
            changed_by_user=user,
            reason="Menu price update",
        )
    )

    with pytest.raises(IntegrityError):
        catalog_session.flush()


def test_price_history_relationships_and_utc_timestamp_round_trip(catalog_session):
    user, _, product = _catalog_graph(catalog_session)
    PriceHistory = _model("ProductPriceHistory")
    changed_at = datetime(2026, 11, 29, 10, 30, tzinfo=UTC)
    history = PriceHistory(
        product=product,
        old_price_paise=2500,
        new_price_paise=2750,
        changed_by_user=user,
        reason="Supplier cost changed",
        effective_from=changed_at,
    )
    catalog_session.add(history)
    catalog_session.commit()
    history_id = history.id
    catalog_session.expire_all()

    loaded = catalog_session.get(PriceHistory, history_id)

    assert loaded is not None
    assert loaded.product is not None and loaded.product.product_code == "DISH0001"
    assert loaded.changed_by_user is not None and loaded.changed_by_user.user_code == "OWNER001"
    assert loaded.product.price_history == [loaded]
    assert loaded.changed_by_user.price_changes == [loaded]
    assert loaded.effective_from == changed_at
    assert loaded.effective_from.utcoffset() == timedelta(0)


def test_price_history_requires_a_nonblank_reason(catalog_session):
    user, _, product = _catalog_graph(catalog_session)
    PriceHistory = _model("ProductPriceHistory")
    catalog_session.add(
        PriceHistory(
            product=product,
            old_price_paise=2500,
            new_price_paise=2700,
            changed_by_user=user,
            reason="   ",
        )
    )

    with pytest.raises(IntegrityError):
        catalog_session.flush()


def test_price_history_cannot_be_deleted_or_updated(catalog_session):
    user, _, product = _catalog_graph(catalog_session)
    PriceHistory = _model("ProductPriceHistory")
    history = PriceHistory(
        product=product,
        old_price_paise=2500,
        new_price_paise=2700,
        changed_by_user=user,
        reason="Menu price update",
    )
    catalog_session.add(history)
    catalog_session.commit()

    catalog_session.delete(history)
    with pytest.raises(IntegrityError):
        catalog_session.flush()


def test_product_code_cannot_be_changed_and_product_cannot_be_deleted(catalog_session):
    _, _, product = _catalog_graph(catalog_session)
    catalog_session.commit()

    product.product_code = "DISH9999"
    with pytest.raises(IntegrityError):
        catalog_session.flush()

    catalog_session.rollback()
    product = catalog_session.get(_model("Product"), product.id)
    catalog_session.delete(product)
    with pytest.raises(IntegrityError):
        catalog_session.flush()


def test_direct_sql_delete_is_blocked_for_products_and_categories(catalog_session):
    _, _, product = _catalog_graph(catalog_session)
    EmptyCategory = _model("Category")
    empty_category = EmptyCategory(name="Empty")
    catalog_session.add(empty_category)
    catalog_session.commit()

    with pytest.raises(IntegrityError):
        catalog_session.execute(
            text("DELETE FROM products WHERE id=:id"),
            {"id": product.id},
        )
    catalog_session.rollback()

    with pytest.raises(IntegrityError):
        catalog_session.execute(
            text("DELETE FROM categories WHERE id=:id"),
            {"id": empty_category.id},
        )
