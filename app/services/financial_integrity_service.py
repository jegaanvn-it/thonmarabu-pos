from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.core.canonical_hash import CANONICAL_HASH_VERSION, canonical_json
from app.models.audit_log import GENESIS_HASH
from app.services.service_transactions import begin_immediate


@dataclass(frozen=True, slots=True)
class FinancialChainFailure:
    row_id: int
    reason: str


def _timestamp_text(value: datetime) -> str:
    return value.astimezone(UTC).replace(tzinfo=None).isoformat(
        sep=" ", timespec="microseconds"
    )


def invoice_payload(session: Session, invoice: models.Invoice) -> dict:
    items = session.scalars(
        select(models.InvoiceItem)
        .where(models.InvoiceItem.invoice_id == invoice.id)
        .order_by(models.InvoiceItem.line_number)
    ).all()
    payments = session.scalars(
        select(models.Payment)
        .where(models.Payment.invoice_id == invoice.id)
        .order_by(models.Payment.id)
    ).all()
    return {
        "invoice": {
            "id": invoice.id,
            "invoice_uuid": invoice.invoice_uuid,
            "bill_id": invoice.bill_id,
            "invoice_number": invoice.invoice_number,
            "financial_year": invoice.financial_year,
            "invoice_sequence": invoice.invoice_sequence,
            "daily_token": invoice.daily_token,
            "finalize_key": invoice.finalize_key,
            "finalize_fingerprint": invoice.finalize_fingerprint,
            "business_day_id": invoice.business_day_id,
            "shift_id": invoice.shift_id,
            "created_by_user_id": invoice.created_by_user_id,
            "finalized_by_user_id": invoice.finalized_by_user_id,
            "business_date": invoice.business_date,
            "bill_type": invoice.bill_type,
            "subtotal_paise": invoice.subtotal_paise,
            "discount_paise": invoice.discount_paise,
            "final_total_paise": invoice.final_total_paise,
            "calculation_version": invoice.calculation_version,
            "receipt_label": invoice.receipt_label,
            "receipt_data": invoice.receipt_data,
            "finalized_at": invoice.finalized_at,
        },
        "items": [
            {
                "line_number": item.line_number,
                "source_bill_item_id": item.source_bill_item_id,
                "product_id": item.product_id,
                "category_id_snapshot": item.category_id_snapshot,
                "category_name_snapshot": item.category_name_snapshot,
                "product_code_snapshot": item.product_code_snapshot,
                "product_name_snapshot": item.product_name_snapshot,
                "quantity": item.quantity,
                "unit_price_paise": item.unit_price_paise,
                "line_total_paise": item.line_total_paise,
            }
            for item in items
        ],
        "payments": [
            {
                "method": payment.method,
                "amount_paise": payment.amount_paise,
                "tendered_paise": payment.tendered_paise,
                "change_paise": payment.change_paise,
                "reference": payment.reference,
                "recorded_by_user_id": payment.recorded_by_user_id,
                "confirmed_by_user_id": payment.confirmed_by_user_id,
                "created_at": payment.created_at,
            }
            for payment in payments
        ],
    }


def entity_payload(session: Session, entity_type: str, entity_id: str) -> dict | None:
    if entity_type == "invoice":
        row = session.get(models.Invoice, int(entity_id))
        return invoice_payload(session, row) if row is not None else None
    if entity_type == "refund":
        row = session.get(models.Refund, int(entity_id))
        if row is None:
            return None
        return {
            "id": row.id,
            "invoice_id": row.invoice_id,
            "shift_id": row.shift_id,
            "amount_paise": row.amount_paise,
            "method": row.method,
            "reference": row.reference,
            "reason": row.reason,
            "idempotency_key": row.idempotency_key,
            "created_by_user_id": row.created_by_user_id,
            "created_at": row.created_at,
        }
    if entity_type == "cancellation":
        row = session.get(models.CancellationRequest, int(entity_id))
        if row is None or row.status != "approved":
            return None
        return {
            "id": row.id,
            "invoice_id": row.invoice_id,
            "requested_by_user_id": row.requested_by_user_id,
            "decided_by_user_id": row.decided_by_user_id,
            "payout_shift_id": row.payout_shift_id,
            "reason": row.reason,
            "status": row.status,
            "created_at": row.created_at,
            "decided_at": row.decided_at,
        }
    if entity_type == "day_closing_snapshot":
        row = session.get(models.DayClosingSnapshot, int(entity_id))
        if row is None:
            return None
        return json.loads(row.snapshot_json)
    if entity_type == "product_price_history":
        row = session.get(models.ProductPriceHistory, int(entity_id))
        if row is None:
            return None
        # Kept byte-compatible with the migration's pre-chain backfill.
        return {
            "id": row.id,
            "product_id": row.product_id,
            "old_price_paise": row.old_price_paise,
            "new_price_paise": row.new_price_paise,
            "changed_by": row.changed_by,
            "reason": row.reason,
            "effective_from": _timestamp_text(row.effective_from),
        }
    return None


def append_entry(
    session: Session,
    *,
    entity_type: str,
    entity_id: int | str,
    payload: dict,
    now: datetime,
) -> models.FinancialChainEntry:
    """Append a content-bound financial record inside its caller's write transaction."""
    if not session.in_transaction():
        begin_immediate(session)
    failure = verify_chain(session)
    if failure is not None:
        raise RuntimeError(
            f"financial integrity failure at row {failure.row_id}: {failure.reason}"
        )
    previous = session.scalar(
        select(models.FinancialChainEntry.row_hash)
        .order_by(models.FinancialChainEntry.id.desc())
        .limit(1)
    ) or GENESIS_HASH
    payload_json = canonical_json(payload)
    row_hash = hashlib.sha256((previous + payload_json).encode("utf-8")).hexdigest()
    row = models.FinancialChainEntry(
        entity_type=entity_type,
        entity_id=str(entity_id),
        payload_json=payload_json,
        hash_version=CANONICAL_HASH_VERSION,
        prev_hash=previous,
        row_hash=row_hash,
        created_at=now,
    )
    session.add(row)
    session.flush()
    return row


def verify_chain(session: Session) -> FinancialChainFailure | None:
    previous = GENESIS_HASH
    entries = session.scalars(
        select(models.FinancialChainEntry).order_by(models.FinancialChainEntry.id)
    ).all()
    for entry in entries:
        if entry.hash_version != CANONICAL_HASH_VERSION:
            return FinancialChainFailure(entry.id, "unsupported hash version")
        if entry.prev_hash != previous:
            return FinancialChainFailure(entry.id, "previous hash does not match")
        digest = hashlib.sha256((previous + entry.payload_json).encode("utf-8")).hexdigest()
        if digest != entry.row_hash:
            return FinancialChainFailure(entry.id, "row hash does not match payload")
        try:
            stored_payload = json.loads(entry.payload_json)
        except (TypeError, json.JSONDecodeError):
            return FinancialChainFailure(entry.id, "payload is invalid JSON")
        current_payload = entity_payload(session, entry.entity_type, entry.entity_id)
        if current_payload is None:
            return FinancialChainFailure(entry.id, "referenced financial record is missing")
        if canonical_json(current_payload) != canonical_json(stored_payload):
            return FinancialChainFailure(entry.id, "financial content differs from its hash")
        previous = entry.row_hash
    return None
