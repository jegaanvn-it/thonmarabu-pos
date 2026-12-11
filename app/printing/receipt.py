from __future__ import annotations

from datetime import timedelta, timezone
from html import escape
from math import ceil
from textwrap import wrap

from app.services.receipt_service import DraftReceipt

IST = timezone(timedelta(hours=5, minutes=30), name="IST")


def _html(value: str | None) -> str:
    return escape(value or "", quote=True).replace("\n", "<br>")


def _money(paise: int) -> str:
    return f"₹{paise // 100:,}.{paise % 100:02d}"


def _wrapped_english(value: str, *, characters_per_line: int) -> str:
    paragraphs = value.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    wrapped = [
        line
        for paragraph in paragraphs
        for line in (wrap(paragraph, width=characters_per_line, break_long_words=True) or [""])
    ]
    return "<br>".join(_html(line) for line in wrapped)


def receipt_html(
    receipt: DraftReceipt,
    *,
    paper_width_mm: int,
    font_family: str,
    restaurant_name: str = "THONMARABU",
    restaurant_subtitle: str = "SUVIGAARA UNAVAGAM",
    restaurant_address: str = "",
    restaurant_phone: str = "",
) -> str:
    if paper_width_mm not in {58, 80}:
        raise ValueError("Receipt paper width must be 58 mm or 80 mm.")
    if not font_family.strip() or len(font_family) > 128:
        raise ValueError("Choose a valid receipt font.")
    escaped_font = _html(font_family)
    characters_per_line = 24 if paper_width_mm == 58 else 40
    lines: list[str] = []
    for line in receipt.lines:
        unavailable = '<span class="unavailable"> · UNAVAILABLE</span>' if line.unavailable else ""
        lines.append(
            "<section class='item'>"
            f"<div class='item-name'>{_wrapped_english(line.name_en, characters_per_line=characters_per_line)}"
            f"{unavailable}</div>"
            "<table class='amounts'><tr>"
            f"<td>{line.quantity} × {_money(line.unit_price_paise)}</td>"
            f"<td class='right'><b>{_money(line.line_total_paise)}</b></td>"
            "</tr></table></section>"
        )
    reprint = (
        f'<div class="reprint">REPRINT · COPY {receipt.attempt_number}</div>'
        if receipt.is_reprint
        else ""
    )
    address = f'<div class="detail">{_html(restaurant_address)}</div>' if restaurant_address else ""
    phone = f'<div class="detail">{_html(restaurant_phone)}</div>' if restaurant_phone else ""
    discount = ""
    if receipt.discount_paise:
        reason = (
            f'<div class="discount-reason">Reason: {_html(receipt.discount_reason)}</div>'
            if receipt.discount_reason
            else ""
        )
        discount = (
            "<table class='totals discount'><tr>"
            f"<td>Discount</td><td class='right'><b>−{_money(receipt.discount_paise)}</b></td>"
            f"</tr></table>{reason}"
        )
    unavailable_note = (
        "<div class='availability-note'>Unavailable items remain on this draft. Confirm before preparation.</div>"
        if any(line.unavailable for line in receipt.lines)
        else ""
    )
    payments = "".join(
        "<div class='payment'>"
        f"{_html(method)} · {_money(amount)}"
        + (f" · change {_money(change)}" if change else "")
        + "</div>"
        for method, amount, change in receipt.payment_lines
    )
    payment_summary = f"<div class='payments'><b>Payment</b>{payments}</div>" if payments else ""
    is_final_receipt = receipt.document_label.startswith("SALES RECEIPT")
    reference_label = "Receipt reference" if is_final_receipt else "Draft reference"
    total_label = "TOTAL" if is_final_receipt else "DRAFT TOTAL"
    printed_at = receipt.printed_at.astimezone(IST).strftime("%d %b %Y · %I:%M %p IST")
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
@page {{ margin: 0; }}
body {{ font-family: '{escaped_font}', 'Segoe UI', sans-serif; color: #191815;
  width: {paper_width_mm - 10}mm; margin: 0; font-size: 9pt; line-height: 1.25; }}
.brand {{ text-align: center; border-bottom: 1px solid #68542f; padding: 0 0 5px; }}
.brand h1 {{ font-family: Georgia, serif; font-size: 13pt; margin: 0 0 2px; }}
.brand .subtitle {{ font-size: 8pt; letter-spacing: 1px; }}
.detail {{ text-align: center; font-size: 8pt; margin-top: 2px; overflow-wrap: anywhere; }}
.warning {{ border: 2px solid #191815; text-align: center; padding: 4px 2px; margin: 7px 0;
  font-size: 10pt; font-weight: bold; letter-spacing: .2px; }}
.reprint {{ text-align: center; font-size: 9pt; font-weight: bold; margin: 4px 0; }}
.meta {{ font-size: 8pt; margin: 3px 0; overflow-wrap: anywhere; }}
.items {{ border-top: 1px dashed #191815; border-bottom: 1px dashed #191815; margin: 6px 0; }}
.item {{ padding: 4px 0; border-bottom: 1px dotted #8d8064; }}
.item:last-child {{ border-bottom: 0; }}
.item-name {{ font-weight: bold; overflow-wrap: anywhere; }}
.amounts, .totals {{ width: 100%; border-collapse: collapse; margin-top: 2px; }}
.amounts {{ font-size: 8pt; }} .totals {{ font-size: 9pt; }}
.right {{ text-align: right; }}
.discount-reason {{ width: 100%; font-size: 8pt; overflow-wrap: anywhere; }}
.total {{ border-top: 1px solid #191815; border-bottom: 3px double #191815; padding: 5px 0;
  margin-top: 4px; font-size: 14pt; font-weight: bold; }}
.unavailable, .availability-note {{ font-size: 8pt; font-weight: bold; }}
.availability-note {{ border: 1px solid #68542f; padding: 4px; margin-top: 5px; }}
.footer {{ text-align: center; margin-top: 9px; font-size: 8pt; }}
.payments {{ border-top: 1px dashed #191815; margin-top: 5px; padding-top: 4px; font-size: 8pt; }}
</style></head><body>
<header class="brand"><h1>{_html(restaurant_name.strip() or 'THONMARABU')}</h1>{f'<div class="subtitle">{_html(restaurant_subtitle.strip())}</div>' if restaurant_subtitle.strip() else ''}</header>
{address}{phone}
<div class="warning">{_html(receipt.document_label)}</div>{reprint}
<div class="meta"><b>{reference_label}:</b> {_html(receipt.bill_reference)}</div>
<div class="meta"><b>Date / time:</b> {_html(printed_at)}</div>
<div class="meta"><b>Cashier:</b> {_html(receipt.cashier_name)}</div>
<div class="meta"><b>Order:</b> {_html(receipt.bill_type.title())}</div>
<div class="items">{''.join(lines)}</div>
<table class="totals"><tr><td>Subtotal</td><td class="right"><b>{_money(receipt.subtotal_paise)}</b></td></tr></table>
{discount}
<table class="totals total"><tr><td>{total_label}</td><td class="right">{_money(receipt.final_total_paise)}</td></tr></table>
{payment_summary}{unavailable_note}<footer class="footer">Thank you</footer>
</body></html>"""


def test_print_html(*, paper_width_mm: int, font_family: str) -> str:
    if paper_width_mm not in {58, 80}:
        raise ValueError("Receipt paper width must be 58 mm or 80 mm.")
    if not font_family.strip():
        raise ValueError("Select a receipt font.")
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
@page {{ margin: 0; }}
body {{ box-sizing:border-box; width:{paper_width_mm - 10}mm; margin:0; padding:0; color:#191815;
font-family:'{_html(font_family)}','Segoe UI',sans-serif; font-size:10pt; }}
h2 {{ font-family:Georgia,serif; text-align:center; margin:0; }}
.warning {{ border:2px solid #191815; text-align:center; padding:4px; font-weight:bold; }}
.center {{ text-align:center; }}
</style></head><body>
<h2>THONMARABU</h2><p class="center">SUVIGAARA UNAVAGAM</p>
<div class="warning">DRAFT — NOT A TAX INVOICE<br>PRINTER TEST ONLY</div>
<p class="center">English letters and numbers<br>0123456789 ₹</p>
<p class="center">Paper width: {paper_width_mm} mm · Raster print</p>
</body></html>"""


def estimate_receipt_height_mm(receipt: DraftReceipt, *, paper_width_mm: int) -> float:
    if paper_width_mm not in {58, 80}:
        raise ValueError("Receipt paper width must be 58 mm or 80 mm.")
    chars_per_line = 24 if paper_width_mm == 58 else 40
    height = 78.0 + (8.0 if receipt.discount_paise else 0.0)
    for line in receipt.lines:
        wrapped = max(1, ceil(len(line.name_en) / chars_per_line))
        height += 8.0 + wrapped * 4.2
    if receipt.discount_reason:
        height += ceil(len(receipt.discount_reason) / chars_per_line) * 4.0
    return min(max(height, 90.0), 1200.0)
