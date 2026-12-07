from __future__ import annotations

from datetime import date
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session

from app import models
from app.database.sqlite_pragmas import configure_sqlite_engine
from app.services import credential_security, financial_integrity_service

STAGE8_REVISION = "e6b18a9d72c4"
PREVIOUS_REVISION = "8ef0c1a9b2d3"


def _config(database_path: Path) -> Config:
    config = Config(str(Path.cwd() / "alembic.ini"))
    config.set_main_option(
        "sqlalchemy.url",
        f"sqlite+pysqlite:///{database_path.resolve().as_posix()}",
    )
    return config


def test_stage8_revision_is_linear_and_reversible_on_fresh_database(tmp_path):
    database_path = tmp_path / "fresh-stage8.db"
    config = _config(database_path)
    scripts = ScriptDirectory.from_config(config)
    revision = scripts.get_revision(STAGE8_REVISION)
    assert revision is not None
    assert revision.down_revision == PREVIOUS_REVISION
    assert scripts.get_current_head() == STAGE8_REVISION

    command.upgrade(config, "head")
    engine = configure_sqlite_engine(create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}"))
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == STAGE8_REVISION
        assert connection.scalar(text("SELECT reference_prefix FROM receipt_settings WHERE id=1")) == "TM"
        table_names = set(inspect(connection).get_table_names())
        assert {
            "invoices",
            "invoice_items",
            "payments",
            "refunds",
            "cancellation_requests",
            "financial_chain",
            "day_closing_snapshots",
            "invoice_print_attempts",
        } <= table_names
        assert "finalized_at" in {
            column["name"] for column in inspect(connection).get_columns("bills")
        }
        trigger_names = {
            row[0]
            for row in connection.execute(
                text("SELECT name FROM sqlite_master WHERE type='trigger'")
            )
        }
        assert "invoices_no_update" in trigger_names
        assert "invoices_mark_bill_finalized" in trigger_names
        assert "finalized_bills_no_update" in trigger_names
        assert "financial_chain_invoice_complete" in trigger_names
        assert "payments_no_insert_after_finalization" in trigger_names

    command.downgrade(config, PREVIOUS_REVISION)
    with engine.connect() as connection:
        remaining_tables = set(inspect(connection).get_table_names())
        assert not {
            "invoices",
            "invoice_items",
            "payments",
            "refunds",
            "financial_chain",
            "day_closing_snapshots",
        } & remaining_tables
        assert "finalized_at" not in {
            column["name"] for column in inspect(connection).get_columns("bills")
        }
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == PREVIOUS_REVISION
    engine.dispose()


def test_stage8_upgrade_and_downgrade_preserve_prior_catalog_and_price_history(tmp_path):
    database_path = tmp_path / "populated-stage8.db"
    config = _config(database_path)
    command.upgrade(config, PREVIOUS_REVISION)
    engine = configure_sqlite_engine(create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}"))
    with Session(engine) as session:
        owner_role = session.scalar(select(models.Role).where(models.Role.name == "Owner"))
        assert owner_role is not None
        owner = models.User(
            user_code="OWNER001",
            name="Migration Owner",
            password_hash=credential_security.hash_password("Secure migration test 123!"),
            role=owner_role,
            joining_date=date(2026, 1, 1),
            is_active=True,
            must_change_password=False,
        )
        category = models.Category(name="Migration meals")
        product = models.Product(
            product_code="DISH9001",
            name_en="Migration dish",
            category=category,
            food_type="veg",
            current_price_paise=1250,
            is_active=True,
            is_available=True,
        )
        session.add_all([owner, category, product])
        session.flush()
        history = models.ProductPriceHistory(
            product_id=product.id,
            old_price_paise=1000,
            new_price_paise=1250,
            changed_by=owner.id,
            reason="Migration test history",
        )
        session.add(history)
        session.commit()
        history_id = history.id
        product_id = product.id
        owner_id = owner.id

    command.upgrade(config, "head")
    with Session(engine) as session:
        assert session.get(models.User, owner_id) is not None
        assert session.get(models.Product, product_id) is not None
        assert session.get(models.ProductPriceHistory, history_id) is not None
        entries = session.scalars(select(models.FinancialChainEntry)).all()
        assert len(entries) == 1
        assert entries[0].entity_type == "product_price_history"
        assert financial_integrity_service.verify_chain(session) is None

    command.downgrade(config, PREVIOUS_REVISION)
    with Session(engine) as session:
        assert session.get(models.User, owner_id) is not None
        assert session.get(models.Product, product_id) is not None
        assert session.get(models.ProductPriceHistory, history_id) is not None
    engine.dispose()
