from __future__ import annotations

import os
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from PySide6.QtWidgets import QApplication
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app import models
from app.printing import windows_printer
from app.printing.printer_settings import (
    PrinterSettings,
    load_printer_settings,
    save_printer_settings,
)
from app.printing.receipt import (
    estimate_receipt_height_mm,
    receipt_html,
)
from app.printing.receipt import (
    test_print_html as create_test_print_html,
)
from app.printing.windows_printer import (
    available_printer_names,
    inspect_printer,
    rasterize_receipt,
)
from app.services import (
    audit_service,
    billing_service,
    business_day_service,
    receipt_service,
    shift_service,
)
from app.services.billing_errors import (
    BillAccessError,
    BillingValidationError,
    StaleBillVersionError,
)
from app.services.credential_security import hash_password
from app.services.permissions import SRS_ROLE_PERMISSIONS, AuthorizationError
from app.services.receipt_service import DraftReceipt, DraftReceiptLine

NOW = datetime(2026, 12, 1, 8, 30, tzinfo=UTC)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


def _user(session, role_name: str, code: str) -> models.User:
    role = session.scalar(select(models.Role).where(models.Role.name == role_name))
    user = models.User(
        user_code=code,
        name=f"{role_name} {code}",
        password_hash=hash_password("Temporary-Test-Password-123!"),
        role=role,
        joining_date=date(2026, 1, 1),
        is_active=True,
        must_change_password=False,
    )
    session.add(user)
    session.commit()
    return user


def _setup_bill(session):
    session.add(models.BillingSettings(id=1, max_quantity_per_line=99))
    for role_name, maximum in (("Cashier", 500), ("In-charge", 1000), ("Owner", None)):
        role = session.scalar(select(models.Role).where(models.Role.name == role_name))
        session.add(
            models.DiscountPolicy(role_id=role.id, max_discount_basis_points=maximum)
        )
    session.commit()
    owner = _user(session, "Owner", "OWNER-PRINT")
    cashier = _user(session, "Cashier", "CASH-PRINT")
    business_day_service.open_business_day(session, actor=owner, now=NOW)
    shift_service.open_shift(session, actor=cashier, opening_cash_paise=0, now=NOW)
    category = models.Category(name="Receipt test")
    product = models.Product(
        product_code="DISH9001",
        name_en="Idli with a long English description",
        name_ta="இட்லி",
        category=category,
        food_type="veg",
        current_price_paise=2500,
        is_active=True,
        is_available=True,
    )
    session.add(product)
    session.commit()
    bill_id = billing_service.create_bill(
        session,
        actor=cashier,
        client_request_uuid=uuid4(),
        bill_type="takeaway",
        initial_items=[{"product_id": product.id, "quantity": 2}],
        now=NOW,
    )
    return owner, cashier, bill_id


def test_draft_print_attempts_are_audited_sequenced_and_mark_reprints(stage5_session):
    _owner, cashier, bill_id = _setup_bill(stage5_session)
    bill = stage5_session.get(models.Bill, bill_id)

    first_preview = receipt_service.preview_draft_print(
        stage5_session,
        actor=cashier,
        bill_id=bill_id,
        expected_version=bill.version,
        now=NOW,
    )
    assert first_preview.attempt_number == 1 and not first_preview.is_reprint
    assert stage5_session.scalar(select(func.count()).select_from(models.BillPrintAttempt)) == 0

    first = receipt_service.register_draft_print(
        stage5_session,
        actor=cashier,
        bill_id=bill_id,
        expected_version=bill.version,
        printer_name="Microsoft Print to PDF",
        now=NOW,
    )
    assert first.bill_reference.startswith("DRAFT-")
    assert first.bill_type == "takeaway"
    assert first.lines[0].name_ta == "இட்லி"
    assert (first.lines[0].unit_price_paise, first.lines[0].line_total_paise) == (2500, 5000)
    assert not first.is_reprint and first.attempt_number == 1

    second_preview = receipt_service.preview_draft_print(
        stage5_session,
        actor=cashier,
        bill_id=bill_id,
        expected_version=bill.version,
        now=NOW,
    )
    assert second_preview.is_reprint and second_preview.attempt_number == 2
    assert stage5_session.scalar(select(func.count()).select_from(models.BillPrintAttempt)) == 1

    second = receipt_service.register_draft_print(
        stage5_session,
        actor=cashier,
        bill_id=bill_id,
        expected_version=bill.version,
        printer_name="Microsoft Print to PDF",
        confirm_reprint=True,
        now=NOW,
    )
    assert second.is_reprint and second.attempt_number == 2
    assert stage5_session.scalar(
        select(func.count()).select_from(models.BillPrintAttempt).where(
            models.BillPrintAttempt.bill_id == bill_id
        )
    ) == 2
    actions = list(
        stage5_session.scalars(
            select(models.AuditLog.action).where(
                models.AuditLog.action == "draft_receipt_print_requested"
            )
        )
    )
    assert len(actions) == 2
    assert audit_service.verify_chain(stage5_session) is None


def test_duplicate_print_requires_explicit_reprint_confirmation(stage5_session):
    _owner, cashier, bill_id = _setup_bill(stage5_session)
    bill = stage5_session.get(models.Bill, bill_id)
    receipt_service.register_draft_print(
        stage5_session,
        actor=cashier,
        bill_id=bill_id,
        expected_version=bill.version,
        printer_name="Microsoft Print to PDF",
        now=NOW,
    )

    with pytest.raises(BillingValidationError, match="reprint warning"):
        receipt_service.register_draft_print(
            stage5_session,
            actor=cashier,
            bill_id=bill_id,
            expected_version=bill.version,
            printer_name="Microsoft Print to PDF",
            now=NOW,
        )

    assert stage5_session.scalar(
        select(func.count()).select_from(models.BillPrintAttempt).where(
            models.BillPrintAttempt.bill_id == bill_id
        )
    ) == 1


def test_stale_draft_print_is_rejected_without_a_print_attempt(stage5_session):
    _owner, cashier, bill_id = _setup_bill(stage5_session)

    with pytest.raises(StaleBillVersionError):
        receipt_service.register_draft_print(
            stage5_session,
            actor=cashier,
            bill_id=bill_id,
            expected_version=99,
            printer_name="Microsoft Print to PDF",
            now=NOW,
        )

    assert stage5_session.scalar(select(func.count()).select_from(models.BillPrintAttempt)) == 0


def test_cross_cashier_cannot_print_another_cashiers_held_bill_without_permission(stage5_session):
    _owner, cashier, bill_id = _setup_bill(stage5_session)
    second_cashier = _user(stage5_session, "Cashier", "CASH-OTHER")
    bill = stage5_session.get(models.Bill, bill_id)
    billing_service.hold_bill(
        stage5_session,
        actor=cashier,
        bill_id=bill_id,
        expected_version=bill.version,
        reason="Pause order for customer",
        now=NOW,
    )
    bill = stage5_session.get(models.Bill, bill_id)

    with pytest.raises(BillAccessError):
        receipt_service.register_draft_print(
            stage5_session,
            actor=second_cashier,
            bill_id=bill_id,
            expected_version=bill.version,
            printer_name="Microsoft Print to PDF",
            reason="Need to reprint",
            now=NOW,
        )
    assert stage5_session.scalar(select(func.count()).select_from(models.BillPrintAttempt)) == 0


def test_draft_print_requires_the_existing_reprint_permission(stage5_session):
    _owner, cashier, bill_id = _setup_bill(stage5_session)
    assert "billing.reprint" in SRS_ROLE_PERMISSIONS["Cashier"]
    cashier.role.permissions[:] = [
        permission
        for permission in cashier.role.permissions
        if permission.permission_code != "billing.reprint"
    ]
    stage5_session.commit()
    bill = stage5_session.get(models.Bill, bill_id)

    with pytest.raises(AuthorizationError, match="billing.reprint"):
        receipt_service.register_draft_print(
            stage5_session,
            actor=cashier,
            bill_id=bill_id,
            expected_version=bill.version,
            printer_name="Microsoft Print to PDF",
            now=NOW,
        )
    assert stage5_session.scalar(select(func.count()).select_from(models.BillPrintAttempt)) == 0


def test_printer_failure_keeps_bill_snapshot_and_totals_unchanged(
    stage5_session, monkeypatch, qt_app
):
    _owner, cashier, bill_id = _setup_bill(stage5_session)
    bill = stage5_session.get(models.Bill, bill_id)
    before = (
        bill.status,
        bill.version,
        bill.subtotal_paise,
        bill.discount_paise,
        bill.final_total_paise,
        tuple(
            (item.product_name_snapshot, item.product_code_snapshot,
             item.unit_price_paise, item.quantity)
            for item in bill.items
        ),
    )
    receipt_service.register_draft_print(
        stage5_session,
        actor=cashier,
        bill_id=bill_id,
        expected_version=bill.version,
        printer_name="Rejected printer test queue",
        now=NOW,
    )

    def reject_print_job(*_args, **_kwargs):
        raise RuntimeError("test printer driver rejected the job")

    monkeypatch.setattr(windows_printer, "configured_printer", reject_print_job)
    failures: list[str] = []
    job = windows_printer.PrinterJobThread(
        printer_name="Rejected printer test queue",
        paper_width_mm=58,
        font_family="Segoe UI",
        receipt_html=create_test_print_html(paper_width_mm=58, font_family="Segoe UI"),
    )
    job.failed.connect(failures.append)
    job.run()
    qt_app.processEvents()

    stage5_session.expire_all()
    unchanged = stage5_session.get(models.Bill, bill_id)
    after = (
        unchanged.status,
        unchanged.version,
        unchanged.subtotal_paise,
        unchanged.discount_paise,
        unchanged.final_total_paise,
        tuple(
            (item.product_name_snapshot, item.product_code_snapshot,
             item.unit_price_paise, item.quantity)
            for item in unchanged.items
        ),
    )
    assert failures == ["test printer driver rejected the job"]
    assert after == before
    assert stage5_session.scalar(
        select(func.count()).select_from(models.BillPrintAttempt).where(
            models.BillPrintAttempt.bill_id == bill_id
        )
    ) == 1


def test_bill_print_attempt_rows_are_append_only(stage5_session):
    _owner, cashier, bill_id = _setup_bill(stage5_session)
    bill = stage5_session.get(models.Bill, bill_id)
    receipt_service.register_draft_print(
        stage5_session,
        actor=cashier,
        bill_id=bill_id,
        expected_version=bill.version,
        printer_name="Microsoft Print to PDF",
        now=NOW,
    )
    attempt_id = stage5_session.scalar(select(models.BillPrintAttempt.id))
    with pytest.raises(IntegrityError, match="bill item update requires"):
        stage5_session.execute(
            text("UPDATE bill_items SET product_name_ta_snapshot='மாற்றம்' WHERE bill_id=:id"),
            {"id": bill_id},
        )
    stage5_session.rollback()
    with pytest.raises(IntegrityError, match="append-only"):
        stage5_session.execute(
            text("UPDATE bill_print_attempts SET printer_name='changed' WHERE id=:id"),
            {"id": attempt_id},
        )
    stage5_session.rollback()
    with pytest.raises(IntegrityError, match="append-only"):
        stage5_session.execute(
            text("DELETE FROM bill_print_attempts WHERE id=:id"), {"id": attempt_id}
        )
    stage5_session.rollback()


def test_receipt_layouts_are_english_only_and_keep_the_draft_safeguard(qt_app):
    data = DraftReceipt(
        bill_id=1,
        bill_reference="DRAFT-1234ABCD",
        bill_version=2,
        bill_type="counter",
        cashier_name="Cashier <One>",
        printed_at=NOW,
        lines=(
            DraftReceiptLine(
                product_code="DISH0001",
                name_en="Long dish name & special <note>",
                name_ta="இட்லி",
                quantity=2,
                unit_price_paise=2500,
                line_total_paise=5000,
                unavailable=False,
            ),
        ),
        subtotal_paise=5000,
        discount_paise=500,
        discount_reason="Manager approval",
        final_total_paise=4500,
        is_reprint=True,
        attempt_number=2,
    )
    narrow = receipt_html(
        data,
        paper_width_mm=58,
        font_family="Segoe UI",
        restaurant_address="12 Main Street",
        restaurant_phone="9876543210",
    )
    wide = receipt_html(data, paper_width_mm=80, font_family="Segoe UI")
    assert "DRAFT — NOT A TAX INVOICE" in narrow
    assert "REPRINT · COPY 2" in narrow
    assert "&lt;One&gt;" in narrow
    assert "&amp; special" in narrow.replace("<br>", "")
    assert "&lt;note&gt;" in narrow
    assert "இட்லி" not in narrow
    assert "Thank you" in narrow
    assert "நன்றி" not in narrow
    assert "₹45.00" in narrow
    assert "TM/" not in narrow
    assert "width: 48mm" in narrow
    assert "width: 70mm" in wide
    assert estimate_receipt_height_mm(data, paper_width_mm=58) >= estimate_receipt_height_mm(
        data, paper_width_mm=80
    )
    rendered = rasterize_receipt(narrow, paper_width_mm=58, font_family="Segoe UI")
    assert not rendered.isNull()
    assert rendered.width() > 400
    test_receipt = create_test_print_html(paper_width_mm=80, font_family="Segoe UI")
    assert "English letters and numbers" in test_receipt
    assert "தமிழ்" not in test_receipt


def test_80mm_english_receipt_wraps_multiple_long_item_names_inside_safe_width(qt_app):
    receipt = DraftReceipt(
        bill_id=2,
        bill_reference="DRAFT-80MM123",
        bill_version=1,
        bill_type="counter",
        cashier_name="English Cashier",
        printed_at=NOW,
        lines=(
            DraftReceiptLine(
                product_code="DISH1001",
                name_en="Very long crispy vegetable masala dosa with coconut chutney",
                name_ta="தமிழ் பெயர் ஒன்று",
                quantity=1,
                unit_price_paise=12_500,
                line_total_paise=12_500,
                unavailable=False,
            ),
            DraftReceiptLine(
                product_code="DISH1002",
                name_en="Supercalifragilisticexpialidociousitemnamewithoutspaces",
                name_ta="தமிழ் பெயர் இரண்டு",
                quantity=3,
                unit_price_paise=2_550,
                line_total_paise=7_650,
                unavailable=False,
            ),
        ),
        subtotal_paise=20_150,
        discount_paise=0,
        discount_reason=None,
        final_total_paise=20_150,
        is_reprint=False,
        attempt_number=1,
    )

    html = receipt_html(receipt, paper_width_mm=80, font_family="Segoe UI")
    rendered = rasterize_receipt(html, paper_width_mm=80, font_family="Segoe UI")

    assert "Very long crispy vegetable masala dosa" in html
    assert "Supercalifragilisticexpialidociousitemnamewithoutspaces" in html.replace(
        "<br>", ""
    )
    assert "தமிழ்" not in html
    assert html.count("<section class='item'>") == 2
    assert "₹125.00" in html and "₹76.50" in html
    assert "width: 70mm" in html
    assert html.count("<br>") >= 2
    assert rendered.width() == round(80 * 203 / 25.4)


def test_printer_settings_are_saved_and_validated(tmp_path):
    path = tmp_path / "config" / "printer_settings.json"
    config = PrinterSettings(
        printer_name="Test queue",
        paper_width_mm=58,
        font_family="Segoe UI",
        restaurant_address="Chennai",
        restaurant_phone="9876543210",
    )
    save_printer_settings(config, path)
    assert load_printer_settings(path) == config
    assert PrinterSettings().paper_width_mm == 80
    assert PrinterSettings().font_family == "Segoe UI"
    with pytest.raises(ValueError, match="58 mm or 80 mm"):
        PrinterSettings(paper_width_mm=76)


def test_installed_printer_inventory_and_unknown_printer_detection(qt_app):
    names = available_printer_names()
    assert all(isinstance(name, str) and name for name in names)
    assert not inspect_printer("No such THONMARABU printer").available


