from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta, timezone
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app.database import selection
from app.database.sqlite_pragmas import configure_sqlite_engine
from app.database.startup import prepare_database
from app.printing.printer_settings import PrinterSettings
from app.printing.receipt import receipt_html
from app.services import (
    audit_query_service,
    auth_service,
    backup_service,
    billing_service,
    business_day_service,
    category_service,
    product_service,
    receipt_service,
    refund_service,
    sales_report_service,
    sales_service,
    shift_service,
    user_service,
)
from app.services.permissions import AuthorizationError
from app.services.session_state import resolve_session_user
from app.ui.components import parse_rupees, rupees_input
from app.ui.main_window import MainWindow
from app.ui.theme import apply_theme

IST = timezone(timedelta(hours=5, minutes=30))


def _factory(path):
    engine = configure_sqlite_engine(
        create_engine(
            f"sqlite+pysqlite:///{path.resolve().as_posix()}",
            poolclass=NullPool,
            connect_args={"check_same_thread": False, "timeout": 30},
        )
    )
    return engine, sessionmaker(bind=engine, expire_on_commit=False)


def test_parse_rupees_accepts_symbol_and_input_helper():
    assert parse_rupees("₹1,250.50") == 125050
    assert parse_rupees(rupees_input(125050)) == 125050
    assert parse_rupees("0.00") == 0


def test_complete_pos_lifecycle_permissions_and_backup_restore(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    db_path = tmp_path / "localappdata" / "ThonmarabuPOS" / "data" / "thonmarabu.db"
    prepare_database(database_path=db_path)
    monkeypatch.setattr(selection, "get_database_path", lambda: db_path)
    monkeypatch.setenv("THONMARABU_DATABASE_PATH", str(db_path))

    engine, factory = _factory(db_path)
    owner_temp = "Temp-Owner-Secret-1!"
    owner_perm = "Owner-Strong-Pass-2!"
    mgr_temp = "Temp-Manager-Secret-1!"
    mgr_perm = "Manager-Strong-Pass-2!"
    cashier_temp = "Temp-Cashier-Secret-1!"
    cashier_perm = "Cashier-Strong-Pass-2!"
    backup_key = "Thonmarabu-Backup-Key-2026!"

    with factory() as session:
        setup = auth_service.bootstrap_first_owner(
            session,
            user_code="OWN1",
            name="Owner User",
            password=owner_temp,
            joining_date=date(2026, 12, 1),
        )
        assert auth_service.confirm_recovery_key(session, setup.recovery_key)
        owner_auth = auth_service.login(session, user_code="OWN1", password=owner_temp)
        auth_service.change_password(
            session,
            owner_auth,
            current_password=owner_temp,
            new_password=owner_perm,
        )
        owner = resolve_session_user(session, owner_auth)

        # Create In-charge and Cashier accounts
        mgr_id = user_service.create_user(
            session,
            actor=owner,
            user_code="MGR1",
            name="Manager User",
            role_name="In-charge",
            password=mgr_temp,
            joining_date=date(2026, 12, 1),
        )
        cashier_id = user_service.create_user(
            session,
            actor=owner,
            user_code="CSH1",
            name="Cashier User",
            role_name="Cashier",
            password=cashier_temp,
            joining_date=date(2026, 12, 1),
        )

        # Configure discount policies & menu
        billing_service.set_role_discount_limit(
            session,
            actor=owner,
            role_name="Cashier",
            max_discount_basis_points=500,
            reason="Standard 5% limit",
        )
        cat_id = category_service.create_category(session, actor=owner, name="Tiffin")
        idli_id = product_service.create_product(
            session,
            actor=owner,
            name_en="Steamed Idli",
            name_ta="இட்லி",
            category_id=cat_id,
            current_price_paise=5000,
            food_type="veg",
        )
        dosa_id = product_service.create_product(
            session,
            actor=owner,
            name_en="Ghee Roast",
            name_ta="நெய் தோசை",
            category_id=cat_id,
            current_price_paise=12000,
            food_type="veg",
        )
        product_service.change_product_price(
            session,
            actor=owner,
            product_id=dosa_id,
            new_price_paise=13000,
            reason="Updated ghee rate",
        )

        # Owner opens business day
        day_id = business_day_service.open_business_day(session, actor=owner)
        assert day_id > 0
        auth_service.logout(session, owner_auth)

    # Manager and Cashier first-login password change
    with factory() as session:
        mgr_auth = auth_service.login(session, user_code="MGR1", password=mgr_temp)
        auth_service.change_password(
            session, mgr_auth, current_password=mgr_temp, new_password=mgr_perm
        )
        auth_service.set_pin(session, mgr_auth, pin="246810")
        mgr = resolve_session_user(session, mgr_auth)
        shift_service.open_shift(session, actor=mgr, opening_cash_paise=100000)

        cashier_auth = auth_service.login(session, user_code="CSH1", password=cashier_temp)
        auth_service.change_password(
            session, cashier_auth, current_password=cashier_temp, new_password=cashier_perm
        )
        cashier = resolve_session_user(session, cashier_auth)
        cashier_shift_id = shift_service.open_shift(
            session, actor=cashier, opening_cash_paise=50000
        )

        # Cashier permission boundaries
        with pytest.raises(AuthorizationError):
            category_service.create_category(session, actor=cashier, name="Blocked")
        with pytest.raises(AuthorizationError):
            audit_query_service.list_audit_logs(session, actor=cashier)
        with pytest.raises(AuthorizationError):
            backup_service.create_encrypted_backup(
                session, encryption_key=backup_key, actor=cashier
            )

        # Cashier creates a bill, holds, resumes, previews draft receipt, and finalizes with split payment
        bill1_id = billing_service.create_bill(
            session,
            actor=cashier,
            client_request_uuid=uuid4(),
            bill_type="counter",
            initial_items=[
                {"product_id": idli_id, "quantity": 2},
                {"product_id": dosa_id, "quantity": 1},
            ],
        )
        bill1 = billing_service.get_bill(session, actor=cashier, bill_id=bill1_id)
        billing_service.hold_bill(
            session,
            actor=cashier,
            bill_id=bill1_id,
            expected_version=bill1.version,
            reason="Customer stepped out",
        )
        bill1 = billing_service.get_bill(session, actor=cashier, bill_id=bill1_id)
        billing_service.resume_bill(
            session,
            actor=cashier,
            bill_id=bill1_id,
            expected_version=bill1.version,
            reason="Customer returned",
        )
        bill1 = billing_service.get_bill(session, actor=cashier, bill_id=bill1_id)
        billing_service.set_discount(
            session,
            actor=cashier,
            bill_id=bill1_id,
            expected_version=bill1.version,
            discount_type="fixed",
            discount_value=1000,
            reason="Combo discount",
        )
        bill1 = billing_service.get_bill(session, actor=cashier, bill_id=bill1_id)
        draft_preview = receipt_service.preview_draft_print(
            session, actor=cashier, bill_id=bill1_id, expected_version=bill1.version
        )
        draft_html = receipt_html(
            draft_preview,
            paper_width_mm=80,
            font_family="Segoe UI",
            restaurant_address="14 Bazaar Street",
            restaurant_phone="044-12345678",
        )
        assert "DRAFT — NOT A TAX INVOICE" in draft_html
        assert "14 Bazaar Street" in draft_html

        # Total = 2*5000 + 13000 - 1000 = 22000 paise
        inv1_id = sales_service.finalize_bill(
            session,
            actor=cashier,
            bill_id=bill1_id,
            expected_version=bill1.version,
            idempotency_key=str(uuid4()),
            payments=[
                {"method": "cash", "amount_paise": 12000, "tendered_paise": 15000},
                {
                    "method": "upi",
                    "amount_paise": 10000,
                    "reference": "UPI-9988",
                    "manual_confirmation": True,
                },
            ],
        )

        # Second bill for void request & approval
        bill2_id = billing_service.create_bill(
            session,
            actor=cashier,
            client_request_uuid=uuid4(),
            bill_type="takeaway",
            initial_items=[{"product_id": idli_id, "quantity": 1}],
        )
        bill2 = billing_service.get_bill(session, actor=cashier, bill_id=bill2_id)
        inv2_id = sales_service.finalize_bill(
            session,
            actor=cashier,
            bill_id=bill2_id,
            expected_version=bill2.version,
            idempotency_key=str(uuid4()),
            payments=[
                {
                    "method": "card",
                    "amount_paise": 5000,
                    "reference": "CARD-1122",
                    "manual_confirmation": True,
                }
            ],
        )

        # Cashier requests void on inv2; Cashier cannot approve void or record refund
        req_id = refund_service.request_cancellation(
            session, actor=cashier, invoice_id=inv2_id, reason="Duplicate takeaway order"
        )
        with pytest.raises(AuthorizationError):
            refund_service.decide_cancellation(
                session, actor=cashier, request_id=req_id, approve=True, reason="Self"
            )
        with pytest.raises(AuthorizationError):
            refund_service.record_refund(
                session,
                actor=cashier,
                invoice_id=inv1_id,
                amount_paise=1000,
                method="cash",
                reason="Test",
                idempotency_key=str(uuid4()),
            )

        # Manager approves void on inv2 and records partial refund on inv1
        refund_service.decide_cancellation(
            session, actor=mgr, request_id=req_id, approve=True, reason="Confirmed duplicate"
        )
        refund_service.record_refund(
            session,
            actor=mgr,
            invoice_id=inv1_id,
            amount_paise=2000,
            method="cash",
            reason="Overcharged parcel fee",
            idempotency_key=str(uuid4()),
        )

        # Sales history, search, invoice details, and receipt preview
        today_ist = datetime.now(UTC).astimezone(IST).date()
        found = sales_report_service.list_sales(
            session, actor=cashier, start_date=today_ist, end_date=today_ist, search="UPI-9988"
        )
        assert len(found) == 1 and found[0].id == inv1_id
        details = sales_report_service.get_invoice_details(
            session, actor=cashier, invoice_id=inv1_id
        )
        assert details["refunded_total_paise"] == 2000
        assert details["remaining_refundable_paise"] == 20000
        sale_preview = receipt_service.preview_invoice_print(
            session, actor=cashier, invoice_id=inv1_id
        )
        assert "SALES RECEIPT — NOT A TAX INVOICE" in receipt_html(
            sale_preview, paper_width_mm=80, font_family="Segoe UI"
        )

        # Reports & refunds audit
        report = sales_report_service.get_sales_report(
            session, actor=mgr, start_date=today_ist, end_date=today_ist
        )
        assert report["completed_bill_count"] == 2
        assert report["gross_sales_paise"] == 28000
        assert report["discounts_paise"] == 1000
        assert report["refunds_paise"] == 7000  # 5000 void + 2000 partial refund
        assert report["net_sales_paise"] == 20000
        assert report["cancelled_bill_count"] == 1
        assert len(report["cashier_performance"]) == 1
        assert len(sales_report_service.list_refunds(session, actor=mgr, start_date=today_ist, end_date=today_ist)) == 2
        csv_path = sales_report_service.export_sales_csv(
            session,
            actor=mgr,
            start_date=today_ist,
            end_date=today_ist,
            destination=tmp_path / "exports" / "report.csv",
        )
        assert csv_path.is_file()

        # In-charge audit view excludes recovery_keys; Manager cannot access backup
        in_charge_logs = audit_query_service.list_audit_logs(session, actor=mgr)
        assert in_charge_logs
        assert all(entry.entity != "recovery_keys" for entry in in_charge_logs)
        with pytest.raises(AuthorizationError):
            backup_service.create_encrypted_backup(
                session, encryption_key=backup_key, actor=mgr
            )

        # Close shifts and business day
        shift_service.close_shift(
            session, actor=cashier, shift_id=cashier_shift_id, counted_cash_paise=62000
        )
        mgr_shift_id = next(
            s.id
            for s in shift_service.shift_repository.list_for_business_day(session, day_id)
            if s.user_id == mgr.id
        )
        shift_service.close_shift(
            session, actor=mgr, shift_id=mgr_shift_id, counted_cash_paise=98000
        )
        business_day_service.close_business_day(session, actor=mgr)
        auth_service.logout(session, cashier_auth)
        auth_service.logout(session, mgr_auth)

    # Owner verifies chains, creates & verifies encrypted backup, and restores to new DB
    with factory() as session:
        owner_auth = auth_service.login(session, user_code="OWN1", password=owner_perm)
        owner = resolve_session_user(session, owner_auth)
        integrity = audit_query_service.get_integrity_status(session, actor=owner)
        assert integrity.audit_chain_ok and integrity.financial_chain_ok
        owner_logs = audit_query_service.list_audit_logs(session, actor=owner)
        assert any(entry.entity == "recovery_keys" for entry in owner_logs)
        backup_file = backup_service.create_encrypted_backup(
            session, encryption_key=backup_key, actor=owner
        )
        verification = backup_service.verify_encrypted_backup(
            session, backup_path=backup_file, encryption_key=backup_key, actor=owner
        )
        assert verification.financial_entries >= 4
        restored_path = tmp_path / "localappdata" / "ThonmarabuPOS" / "data" / "restored.db"
        restore_result = backup_service.restore_to_new_database(
            session,
            backup_path=backup_file,
            destination_path=restored_path,
            encryption_key=backup_key,
            actor=owner,
        )
        assert restore_result.database_path == restored_path.resolve()
        # Verify Owner can unlock/reset staff account
        user_service.reset_user_password(
            session, actor=owner, user_id=cashier_id, temporary_password="New-Temp-Cashier-3!"
        )
        user_service.unlock_user(session, actor=owner, user_id=mgr_id)
        auth_service.logout(session, owner_auth)

    engine.dispose()

    # Restart persistence against the restored database
    prepare_database(database_path=restored_path)
    restored_engine, restored_factory = _factory(restored_path)
    with restored_factory() as session:
        owner_auth = auth_service.login(session, user_code="OWN1", password=owner_perm)
        owner = resolve_session_user(session, owner_auth)
        integrity = audit_query_service.get_integrity_status(session, actor=owner)
        assert integrity.audit_chain_ok and integrity.financial_chain_ok
        db_info = backup_service.get_database_info(session, actor=owner)
        assert db_info.alembic_revision == "e6b18a9d72c4"
        today_ist = datetime.now(UTC).astimezone(IST).date()
        sales = sales_report_service.list_sales(
            session, actor=owner, start_date=today_ist, end_date=today_ist
        )
        assert len(sales) == 2
        auth_service.logout(session, owner_auth)
    restored_engine.dispose()


def test_ui_all_modules_render_with_real_data(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    db_path = tmp_path / "localappdata" / "ThonmarabuPOS" / "data" / "ui-e2e.db"
    prepare_database(database_path=db_path)
    monkeypatch.setenv("THONMARABU_DATABASE_PATH", str(db_path))

    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    engine, factory = _factory(db_path)
    with factory() as session:
        setup = auth_service.bootstrap_first_owner(
            session,
            user_code="OWN1",
            name="Owner UI",
            password="Temp-UI-Password-1!",
            joining_date=date.today(),
        )
        auth_service.confirm_recovery_key(session, setup.recovery_key)
        auth_session = auth_service.login(
            session, user_code="OWN1", password="Temp-UI-Password-1!"
        )
        auth_service.change_password(
            session,
            auth_session,
            current_password="Temp-UI-Password-1!",
            new_password="Perm-UI-Password-2!",
        )
        actor = resolve_session_user(session, auth_session)
        business_day_service.open_business_day(session, actor=actor)
        shift_service.open_shift(session, actor=actor, opening_cash_paise=10000)
        cat_id = category_service.create_category(session, actor=actor, name="Meals")
        prod_id = product_service.create_product(
            session,
            actor=actor,
            name_en="South Indian Meals",
            name_ta="சாப்பாடு",
            category_id=cat_id,
            current_price_paise=15000,
            food_type="veg",
        )
        bill_id = billing_service.create_bill(
            session,
            actor=actor,
            client_request_uuid=uuid4(),
            bill_type="counter",
            initial_items=[{"product_id": prod_id, "quantity": 2}],
        )
        bill = billing_service.get_bill(session, actor=actor, bill_id=bill_id)
        sales_service.finalize_bill(
            session,
            actor=actor,
            bill_id=bill_id,
            expected_version=bill.version,
            idempotency_key=str(uuid4()),
            payments=[{"method": "cash", "amount_paise": 30000, "tendered_paise": 50000}],
        )

    window = MainWindow(auth_session, session_factory=factory)
    window.show()
    window.resize(1280, 720)
    app.processEvents()

    for page_name in (
        "home",
        "pos",
        "held",
        "catalog",
        "shifts",
        "history",
        "reports",
        "users",
        "audit",
        "settings",
    ):
        window.show_page(page_name)
        app.processEvents()

    history_page = window.page_widgets["history"]
    assert history_page.table.rowCount() == 1
    assert history_page.items_table.rowCount() == 1
    assert history_page.payments_table.rowCount() == 1

    catalog_page = window.page_widgets["catalog"]
    catalog_page.product_search.setText("South")
    app.processEvents()
    assert catalog_page.product_table.rowCount() == 1

    audit_page = window.page_widgets["audit"]
    assert audit_page.table.rowCount() >= 1
    assert "OK" in audit_page.integrity_label.text()

    settings_page = window.page_widgets["settings"]
    assert "e6b18a9d72c4" in settings_page.database_info_label.text()
    assert settings_page.restaurant_name.text() == PrinterSettings().restaurant_name

    window.close()
    auth_session.logout()
    engine.dispose()
