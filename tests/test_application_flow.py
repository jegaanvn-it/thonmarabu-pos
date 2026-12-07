from __future__ import annotations

from datetime import date
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app.database.sqlite_pragmas import configure_sqlite_engine
from app.database.startup import prepare_database
from app.services import (
    auth_service,
    billing_service,
    business_day_service,
    category_service,
    operations_query_service,
    product_service,
    shift_service,
)
from app.services.session_state import resolve_session_user


def _factory(path):
    engine = configure_sqlite_engine(
        create_engine(
            f"sqlite+pysqlite:///{path.resolve().as_posix()}",
            poolclass=NullPool,
            connect_args={"check_same_thread": False, "timeout": 30},
        )
    )
    return engine, sessionmaker(bind=engine, expire_on_commit=False)


def test_owner_catalog_shift_and_held_bill_persist_after_restart(tmp_path):
    database = tmp_path / "data" / "thonmarabu.db"
    prepare_database(database_path=database)
    first_engine, first_factory = _factory(database)
    initial_password = "Temp-Owner-Password-42!"
    permanent_password = "Owner-Permanent-Password-43!"

    with first_factory() as session:
        setup = auth_service.bootstrap_first_owner(
            session,
            user_code="OWNER",
            name="Restaurant Owner",
            password=initial_password,
            joining_date=date.today(),
        )
        assert auth_service.confirm_recovery_key(session, setup.recovery_key)
        auth_session = auth_service.login(
            session,
            user_code="OWNER",
            password=initial_password,
        )
        assert auth_session.must_change_password
        auth_service.change_password(
            session,
            auth_session,
            current_password=initial_password,
            new_password=permanent_password,
        )
        assert not auth_session.must_change_password
        actor = resolve_session_user(session, auth_session)
        business_day_id = business_day_service.open_business_day(session, actor=actor)
        category_id = category_service.create_category(session, actor=actor, name="Breakfast")
        product_id = product_service.create_product(
            session,
            actor=actor,
            name_en="Idli plate",
            name_ta="இட்லி",
            category_id=category_id,
            current_price_paise=6500,
            food_type="veg",
        )
        shift_id = shift_service.open_shift(session, actor=actor, opening_cash_paise=250000)
        bill_id = billing_service.create_bill(
            session,
            actor=actor,
            client_request_uuid=uuid4(),
            bill_type="counter",
            initial_items=[{"product_id": product_id, "quantity": 2}],
        )
        bill = billing_service.get_bill(session, actor=actor, bill_id=bill_id)
        billing_service.hold_bill(
            session,
            actor=actor,
            bill_id=bill_id,
            expected_version=bill.version,
            reason="Customer will return shortly",
        )
        auth_service.logout(session, auth_session)

    first_engine.dispose()
    prepare_database(database_path=database)
    second_engine, second_factory = _factory(database)
    with second_factory() as session:
        auth_session = auth_service.login(
            session,
            user_code="OWNER",
            password=permanent_password,
        )
        actor = resolve_session_user(session, auth_session)
        day, own_shift, _ = operations_query_service.get_operational_status(session, actor=actor)
        products = product_service.search_products(session, actor=actor, query="Idli")
        bills = billing_service.list_bills(session, actor=actor, status="held")
        assert day is not None and day.id == business_day_id
        assert own_shift is not None and own_shift.id == shift_id
        assert len(products) == 1 and products[0].current_price_paise == 6500
        assert len(bills) == 1 and bills[0].id == bill_id
        assert bills[0].items[0].quantity == 2
        assert bills[0].items[0].unit_price_paise == 6500
        assert bills[0].status == "held"
        auth_service.logout(session, auth_session)
    second_engine.dispose()
