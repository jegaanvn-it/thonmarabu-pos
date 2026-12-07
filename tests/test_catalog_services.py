from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from threading import Barrier

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app import models
from app.database.base import Base
from app.database.sqlite_pragmas import configure_sqlite_engine
from app.services import category_service, product_service
from app.services.credential_security import hash_secret
from app.services.permissions import SRS_ROLE_PERMISSIONS, AuthorizationError

PRICE_CHANGE_AT = datetime(2026, 11, 30, 8, 30, tzinfo=UTC)


@pytest.fixture
def catalog_session(tmp_path):
    database_path = tmp_path / "stage6-catalog.db"
    engine = create_engine(
        f"sqlite+pysqlite:///{database_path.as_posix()}",
        poolclass=NullPool,
    )
    configure_sqlite_engine(engine)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        roles = {name: models.Role(name=name) for name in SRS_ROLE_PERMISSIONS}
        session.add_all(roles.values())
        session.flush()
        for role_name, codes in SRS_ROLE_PERMISSIONS.items():
            session.add_all(
                models.RolePermission(role=roles[role_name], permission_code=code)
                for code in sorted(codes)
            )
        session.commit()
        yield session
    engine.dispose()


def _actor(session: Session, role_name: str, user_code: str) -> models.User:
    role = session.scalar(select(models.Role).where(models.Role.name == role_name))
    assert role is not None
    user = models.User(
        user_code=user_code,
        name=f"{role_name} tester",
        password_hash=hash_secret("Catalog Test Password 123!"),
        role=role,
        joining_date=date(2026, 11, 30),
        is_active=True,
        must_change_password=False,
    )
    session.add(user)
    session.flush()
    return user


def _category(session: Session, owner: models.User, name: str = "Meals") -> int:
    return category_service.create_category(session, actor=owner, name=name)


def _product(
    session: Session,
    owner: models.User,
    category_id: int,
    *,
    name: str = "Idli",
    price: int = 2500,
) -> int:
    return product_service.create_product(
        session,
        actor=owner,
        name_en=name,
        category_id=category_id,
        current_price_paise=price,
        food_type="veg",
    )


def test_category_create_duplicate_update_and_activation(catalog_session):
    owner = _actor(catalog_session, "Owner", "OWN001")
    category_id = category_service.create_category(
        catalog_session,
        actor=owner,
        name="  Meals  ",
        sort_order=1,
    )
    category = catalog_session.get(models.Category, category_id)
    assert category is not None and category.name == "Meals"
    assert category.sort_order == 1

    with pytest.raises(category_service.DuplicateCategoryNameError):
        category_service.create_category(catalog_session, actor=owner, name=" meals ")

    category_service.update_category(
        catalog_session,
        actor=owner,
        category_id=category_id,
        name="Breakfast",
        sort_order=2,
    )
    category_service.set_category_active(
        catalog_session,
        actor=owner,
        category_id=category_id,
        is_active=False,
    )
    catalog_session.refresh(category)
    assert category.name == "Breakfast"
    assert category.sort_order == 2
    assert category.is_active is False

    category_service.set_category_active(
        catalog_session,
        actor=owner,
        category_id=category_id,
        is_active=True,
    )
    catalog_session.refresh(category)
    assert category.is_active is True
    audit_actions = catalog_session.scalars(
        select(models.AuditLog.action).where(models.AuditLog.entity == "categories")
    ).all()
    assert set(audit_actions) == {
        "category_created",
        "category_updated",
        "category_disabled",
        "category_activated",
    }
    assert all(
        row.user_id == owner.id
        for row in catalog_session.scalars(
            select(models.AuditLog).where(models.AuditLog.entity == "categories")
        )
    )


def test_only_owner_can_manage_categories_and_products(catalog_session):
    owner = _actor(catalog_session, "Owner", "OWN001")
    in_charge = _actor(catalog_session, "In-charge", "INCH001")
    cashier = _actor(catalog_session, "Cashier", "CASH001")
    category_id = _category(catalog_session, owner)

    for actor in (in_charge, cashier):
        with pytest.raises(AuthorizationError):
            category_service.update_category(
                catalog_session,
                actor=actor,
                category_id=category_id,
                name="Restricted",
            )
        with pytest.raises(AuthorizationError):
            product_service.create_product(
                catalog_session,
                actor=actor,
                name_en="Dosa",
                category_id=category_id,
                current_price_paise=3000,
                food_type="veg",
            )


def test_catalog_reads_require_catalog_view_permission_for_all_roles(catalog_session):
    actors = [
        _actor(catalog_session, "Owner", "OWN001"),
        _actor(catalog_session, "In-charge", "INCH001"),
        _actor(catalog_session, "Cashier", "CASH001"),
    ]
    category_id = _category(catalog_session, actors[0])
    _product(catalog_session, actors[0], category_id)

    for actor in actors:
        assert len(product_service.search_products(catalog_session, actor=actor)) == 1
        assert category_service.list_categories(catalog_session, actor=actor)

    cashier = actors[2]
    permission = catalog_session.scalar(
        select(models.RolePermission).where(
            models.RolePermission.role_id == cashier.role_id,
            models.RolePermission.permission_code == "catalog.view",
        )
    )
    assert permission is not None
    catalog_session.delete(permission)
    catalog_session.commit()
    with pytest.raises(AuthorizationError):
        product_service.search_products(catalog_session, actor=cashier)


def test_product_creation_generates_sequential_immutable_codes_and_updates_details(
    catalog_session,
):
    owner = _actor(catalog_session, "Owner", "OWN001")
    meals_id = _category(catalog_session, owner)
    tiffin_id = _category(catalog_session, owner, "Tiffin")
    first_id = _product(catalog_session, owner, meals_id)
    second_id = _product(catalog_session, owner, tiffin_id, name="Dosa", price=3000)
    first = catalog_session.get(models.Product, first_id)
    second = catalog_session.get(models.Product, second_id)
    assert first is not None and second is not None
    assert first.product_code == "DISH0001"
    assert second.product_code == "DISH0002"
    assert first.current_price_paise == 2500

    product_service.update_product(
        catalog_session,
        actor=owner,
        product_id=first_id,
        name_en="Masala Idli",
        name_ta="மசாலா இட்லி",
        category_id=tiffin_id,
        description="Spiced idli",
        food_type="veg",
    )
    catalog_session.refresh(first)
    assert first.name_en == "Masala Idli"
    assert first.name_ta == "மசாலா இட்லி"
    assert first.category_id == tiffin_id
    assert first.current_price_paise == 2500
    assert first.product_code == "DISH0001"
    product_audits = catalog_session.scalars(
        select(models.AuditLog).where(
            models.AuditLog.entity == "products",
            models.AuditLog.entity_id == "DISH0001",
        )
    ).all()
    assert {row.action for row in product_audits} == {"product_created", "product_updated"}
    assert all(row.user_id == owner.id for row in product_audits)

    first.product_code = "DISH9999"
    with pytest.raises(IntegrityError):
        catalog_session.flush()
    catalog_session.rollback()
    first = catalog_session.get(models.Product, first_id)
    assert first is not None and first.product_code == "DISH0001"


def test_product_creation_rejects_invalid_food_type(catalog_session):
    owner = _actor(catalog_session, "Owner", "OWN001")
    category_id = _category(catalog_session, owner)
    with pytest.raises(product_service.CatalogValidationError):
        product_service.create_product(
            catalog_session,
            actor=owner,
            name_en="Idli",
            category_id=category_id,
            current_price_paise=2500,
            food_type=[],
        )


@pytest.mark.parametrize("category_state", ["missing", "inactive"])
def test_product_requires_an_existing_active_category(catalog_session, category_state):
    owner = _actor(catalog_session, "Owner", "OWN001")
    if category_state == "missing":
        category_id = 9999
    else:
        category_id = _category(catalog_session, owner)
        category_service.set_category_active(
            catalog_session,
            actor=owner,
            category_id=category_id,
            is_active=False,
        )

    expected_error = (
        product_service.CategoryNotFoundError
        if category_state == "missing"
        else product_service.InactiveCategoryError
    )
    with pytest.raises(expected_error):
        _product(catalog_session, owner, category_id)


def test_product_cannot_be_reactivated_while_its_category_is_inactive(catalog_session):
    owner = _actor(catalog_session, "Owner", "OWN001")
    category_id = _category(catalog_session, owner)
    product_id = _product(catalog_session, owner, category_id)
    category_service.set_category_active(
        catalog_session,
        actor=owner,
        category_id=category_id,
        is_active=False,
    )
    product_service.set_product_active(
        catalog_session,
        actor=owner,
        product_id=product_id,
        is_active=False,
    )

    with pytest.raises(product_service.InactiveCategoryError):
        product_service.set_product_active(
            catalog_session,
            actor=owner,
            product_id=product_id,
            is_active=True,
        )

    category_service.set_category_active(
        catalog_session,
        actor=owner,
        category_id=category_id,
        is_active=True,
    )
    product_service.set_product_active(
        catalog_session,
        actor=owner,
        product_id=product_id,
        is_active=True,
    )
    assert catalog_session.get(models.Product, product_id).is_active is True


def test_price_change_is_owner_only_and_records_history_and_audit(catalog_session):
    owner = _actor(catalog_session, "Owner", "OWN001")
    in_charge = _actor(catalog_session, "In-charge", "INCH001")
    cashier = _actor(catalog_session, "Cashier", "CASH001")
    category_id = _category(catalog_session, owner)
    product_id = _product(catalog_session, owner, category_id)

    for actor in (in_charge, cashier):
        with pytest.raises(AuthorizationError):
            product_service.change_product_price(
                catalog_session,
                actor=actor,
                product_id=product_id,
                new_price_paise=2700,
                reason="Menu update",
                now=PRICE_CHANGE_AT,
            )

    history_id = product_service.change_product_price(
        catalog_session,
        actor=owner,
        product_id=product_id,
        new_price_paise=2750,
        reason="Ingredient cost changed",
        now=PRICE_CHANGE_AT,
    )
    product = catalog_session.get(models.Product, product_id)
    history = catalog_session.get(models.ProductPriceHistory, history_id)
    assert product is not None and product.current_price_paise == 2750
    assert history is not None
    assert history.old_price_paise == 2500
    assert history.new_price_paise == 2750
    assert history.changed_by == owner.id
    assert history.reason == "Ingredient cost changed"
    assert history.effective_from == PRICE_CHANGE_AT
    assert history.effective_from.utcoffset() == timedelta(0)
    audit = catalog_session.scalar(
        select(models.AuditLog).where(
            models.AuditLog.action == "product_price_changed",
            models.AuditLog.entity_id == "DISH0001",
        )
    )
    assert audit is not None
    assert audit.user_id == owner.id
    assert audit.reason == "Ingredient cost changed"
    assert "2500" in audit.old_value
    assert "2750" in audit.new_value
    assert audit.created_at.utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    "price,reason",
    [(-1, "Valid reason"), (2700, "  "), (2700, None), (True, "Valid"), (2700.5, "Valid")],
)
def test_price_change_rejects_invalid_price_or_missing_reason(
    catalog_session, price, reason
):
    owner = _actor(catalog_session, "Owner", "OWN001")
    product_id = _product(catalog_session, owner, _category(catalog_session, owner))

    with pytest.raises(ValueError):
        product_service.change_product_price(
            catalog_session,
            actor=owner,
            product_id=product_id,
            new_price_paise=price,
            reason=reason,
            now=PRICE_CHANGE_AT,
        )

    product = catalog_session.get(models.Product, product_id)
    assert product is not None and product.current_price_paise == 2500
    assert catalog_session.scalar(select(func.count()).select_from(models.ProductPriceHistory)) == 0


def test_price_update_rolls_back_when_history_insert_fails(catalog_session):
    owner = _actor(catalog_session, "Owner", "OWN001")
    product_id = _product(catalog_session, owner, _category(catalog_session, owner))
    catalog_session.execute(
        text(
            "CREATE TRIGGER fail_price_history_insert BEFORE INSERT ON price_history "
            "BEGIN SELECT RAISE(ABORT, 'forced history insertion failure'); END"
        )
    )
    catalog_session.commit()

    with pytest.raises(IntegrityError, match="forced history insertion failure"):
        product_service.change_product_price(
            catalog_session,
            actor=owner,
            product_id=product_id,
            new_price_paise=2700,
            reason="Menu update",
            now=PRICE_CHANGE_AT,
        )

    product = catalog_session.get(models.Product, product_id)
    assert product is not None and product.current_price_paise == 2500
    assert catalog_session.scalar(select(func.count()).select_from(models.ProductPriceHistory)) == 0
    assert catalog_session.scalar(
        select(func.count()).select_from(models.AuditLog).where(
            models.AuditLog.action == "product_price_changed"
        )
    ) == 0


def test_price_update_rolls_back_when_audit_insert_fails(catalog_session):
    owner = _actor(catalog_session, "Owner", "OWN001")
    product_id = _product(catalog_session, owner, _category(catalog_session, owner))
    catalog_session.execute(
        text(
            "CREATE TRIGGER fail_price_audit_insert BEFORE INSERT ON audit_logs "
            "WHEN NEW.action = 'product_price_changed' BEGIN "
            "SELECT RAISE(ABORT, 'forced price audit failure'); END"
        )
    )
    catalog_session.commit()

    with pytest.raises(IntegrityError, match="forced price audit failure"):
        product_service.change_product_price(
            catalog_session,
            actor=owner,
            product_id=product_id,
            new_price_paise=2700,
            reason="Menu update",
            now=PRICE_CHANGE_AT,
        )

    product = catalog_session.get(models.Product, product_id)
    assert product is not None and product.current_price_paise == 2500
    assert catalog_session.scalar(select(func.count()).select_from(models.ProductPriceHistory)) == 0


def test_in_charge_can_toggle_availability_and_disabled_products_stay_hidden(
    catalog_session,
):
    owner = _actor(catalog_session, "Owner", "OWN001")
    in_charge = _actor(catalog_session, "In-charge", "INCH001")
    cashier = _actor(catalog_session, "Cashier", "CASH001")
    category_id = _category(catalog_session, owner)
    product_id = _product(catalog_session, owner, category_id)

    product_service.set_product_availability(
        catalog_session,
        actor=in_charge,
        product_id=product_id,
        is_available=False,
    )
    product = catalog_session.get(models.Product, product_id)
    assert product is not None and product.is_available is False
    normal_search = product_service.search_products(catalog_session, actor=owner)
    assert len(normal_search) == 1 and normal_search[0].is_available is False
    assert len(
        product_service.search_products(
            catalog_session,
            actor=owner,
            include_unavailable=False,
        )
    ) == 0
    availability_audit = catalog_session.scalar(
        select(models.AuditLog).where(
            models.AuditLog.action == "product_availability_changed"
        )
    )
    assert availability_audit is not None
    assert availability_audit.user_id == in_charge.id
    assert '"is_available":false' in availability_audit.new_value
    with pytest.raises(AuthorizationError):
        product_service.set_product_availability(
            catalog_session,
            actor=cashier,
            product_id=product_id,
            is_available=True,
        )

    product_service.set_product_active(
        catalog_session,
        actor=owner,
        product_id=product_id,
        is_active=False,
    )
    assert product_service.search_products(catalog_session, actor=cashier) == []
    assert len(
        product_service.search_products(
            catalog_session,
            actor=cashier,
            active_only=False,
            include_unavailable=True,
        )
    ) == 1
    assert not hasattr(product_service, "delete_product")


def test_product_search_by_code_name_and_category(catalog_session):
    owner = _actor(catalog_session, "Owner", "OWN001")
    meals_id = _category(catalog_session, owner, "Meals")
    drinks_id = _category(catalog_session, owner, "Drinks")
    idli_id = _product(catalog_session, owner, meals_id, name="Idli")
    tea_id = _product(catalog_session, owner, drinks_id, name="Tea")

    assert [p.id for p in product_service.search_products(
        catalog_session, actor=owner, query="dish0001"
    )] == [idli_id]
    assert [p.id for p in product_service.search_products(
        catalog_session, actor=owner, query="tea", category_id=drinks_id
    )] == [tea_id]
    assert product_service.search_products(
        catalog_session, actor=owner, query="tea", category_id=meals_id
    ) == []
    assert product_service.get_product(catalog_session, actor=owner, product_id=idli_id).name_en == "Idli"

    category_service.set_category_active(
        catalog_session,
        actor=owner,
        category_id=meals_id,
        is_active=False,
    )
    assert product_service.search_products(
        catalog_session, actor=owner, category_id=meals_id
    ) == []


def test_price_history_remains_append_only_and_product_is_soft_disabled(catalog_session):
    owner = _actor(catalog_session, "Owner", "OWN001")
    product_id = _product(catalog_session, owner, _category(catalog_session, owner))
    history_id = product_service.change_product_price(
        catalog_session,
        actor=owner,
        product_id=product_id,
        new_price_paise=2600,
        reason="Annual revision",
        now=PRICE_CHANGE_AT,
    )
    history = catalog_session.get(models.ProductPriceHistory, history_id)
    assert history is not None
    history.reason = "rewritten"
    with pytest.raises(IntegrityError):
        catalog_session.flush()
    catalog_session.rollback()

    history = catalog_session.get(models.ProductPriceHistory, history_id)
    catalog_session.delete(history)
    with pytest.raises(IntegrityError):
        catalog_session.flush()
    catalog_session.rollback()

    product_service.set_product_active(
        catalog_session,
        actor=owner,
        product_id=product_id,
        is_active=False,
    )
    product = catalog_session.get(models.Product, product_id)
    assert product is not None and product.is_active is False
    with pytest.raises(IntegrityError):
        catalog_session.delete(product)
        catalog_session.flush()
    catalog_session.rollback()


def test_concurrent_product_creation_allocates_distinct_sequential_codes(catalog_session):
    owner = _actor(catalog_session, "Owner", "OWN001")
    category_id = _category(catalog_session, owner)
    owner_id = owner.id
    engine = catalog_session.get_bind()
    barrier = Barrier(2)

    def create_one(index: int) -> str:
        with Session(engine) as session:
            actor = session.get(models.User, owner_id)
            assert actor is not None
            barrier.wait(timeout=5)
            product_id = _product(
                session,
                actor,
                category_id,
                name=f"Concurrent Dish {index}",
            )
            product = session.get(models.Product, product_id)
            assert product is not None
            return product.product_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = set(pool.map(create_one, (1, 2)))

    assert codes == {"DISH0001", "DISH0002"}
