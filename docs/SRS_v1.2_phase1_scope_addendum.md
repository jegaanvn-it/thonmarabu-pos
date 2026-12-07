# SRS v1.2 Phase 1 Scope Addendum

**Status:** Owner-directed billing scope for Stage 7; supersedes conflicting SRS v1.1
tax and GST requirements for the current application. Stage 8 later implemented the
approved no-tax invoice and payment workflow. The traceability section below reports the
current source status, including deployment limits.

## GST and tax scope

GST is completely out of scope for the current application. Do not implement GST or
other tax calculations, tax rates, HSN/SAC, CGST, SGST, IGST, tax-inclusive or
tax-exclusive pricing, tax breakdowns, tax configuration, or tax-related database
columns/tables.

Product selling prices are final customer-facing prices stored as integer paise. No
unused tax abstraction or schema is to be added. A future tax implementation must be a
separate, explicitly approved project change.

## Billing arithmetic

- Line total = quantity × snapshot unit selling price.
- Subtotal = sum of line totals.
- Final total = subtotal − authorized discount.
- Money is stored in integer paise; calculations may use `Decimal` for intermediate
  arithmetic. Binary floating-point values are prohibited for money.

The existing SRS role defaults remain: Cashier up to 5%, In-charge up to 10%, Owner
unrestricted, with configurable limits and the existing higher-role PIN approval rule.
For the Stage 7 draft service, percentage input is integer basis points (500 = 5%) and
fixed input is integer paise. Percentage amounts use half-up rounding to the nearest
paise. Each discount requires a reason; an above-limit discount records the higher-role
PIN approver. Item or quantity changes revalidate a fixed discount's effective percentage
and reject changes that would exceed the actor's limit or make the discount exceed
subtotal.

## Business day and simplified shift scope

- Only one business day may be open globally. The Owner opens it, and its proposed
  business date must equal the current date in Asia/Kolkata and be later than the latest
  closed business date. Current services do not reopen a closed date; any future reopen
  requires an explicit Owner flow.
- The Owner and In-charge may close a business day. Day close is blocked while any shift
  remains open or any draft or held bill remains for that day. Shift close is blocked
  while a draft or held bill remains for that shift. The service checks close permission
  and writes its audit entry in the same transaction as the close. No force-discard close
  flow is implemented.
- A shift belongs to its cashier and the currently open business day. A user may have
  only one open shift at a time. New shifts require an explicitly supplied opening cash
  amount in integer paise; zero is valid only when explicitly supplied.
- Closing a shift requires an explicitly supplied counted cash amount in integer paise.
  Owner or In-charge cross-user closure records the closer, a mandatory reason and
  `forced = true`; ordinary own-shift closure records `forced = false`. Closure and its
  audit entry commit or roll back together.
- Historical cash amounts that were not captured before this addendum remain unknown
  (`NULL`); they are not backfilled as zero. Closed day and shift history is retained.
- Abandoned-shift detection, inactivity timers, force-close reconciliation, advanced cash
  reconciliation, adjustment approvals and business-day reopening remain deferred.

## Stage 7 draft billing (historical scope)

- The first draft supports only mutable draft, held and discarded bills. It does not
  finalize invoices, assign invoice numbers, accept payments, or implement refunds,
  cancellations, receipts, or printing.
- A bill line quantity is a positive integer with a configurable maximum of 99 by default.
  Product code, name and unit price are snapshots. A product that later becomes inactive
  or unavailable stays on the bill and is flagged; it is never silently removed or
  repriced. Future invoice finalization must block until the line is explicitly removed.
- For a held bill, only the Owner may explicitly reprice a line, with a mandatory reason,
  audit record and bill event. This changes only the bill snapshot; catalog prices and
  product price history remain unchanged. This approved 7B.1 requirement is implemented
  by migration `c52a8d14f7e6` and the billing service.
- Draft business writes and their required bill event or audit entry use one database
  transaction with an immediate SQLite write lock and optimistic bill version. Client
  request UUID retries return the existing bill only for the same actor and canonical
  request fingerprint.
- Ordinary bill listings are limited to the current creator/operator. Owner and In-charge
  access to another cashier's held bills requires permission, a reason, and an audit entry.
- The existing audit log chain, append-only draft bill events, and financial integrity
  chain are distinct. Draft bill events are append-only but are not a hash chain. Stage 8
  added the separate financial chain; it covers completed sales and related financial
  records and is not a hash chain for draft bill events.
- Billing arithmetic currently stops at `Subtotal − Authorized Discount`. A future
  invoice snapshot must set `calculation_version = "v1_no_tax"`; future development
  invoice/receipt output must visibly show **NOT A TAX INVOICE**. These future requirements
  add no Phase 1 tax fields or tax tables.

## SRS v1.2 checklist traceability

The authoritative eight-item checklist is preserved verbatim in
docs/SRS_v1.2_requirements_checklist.md. Its stage labels and current scope are:

| Item | Checklist requirement | Current implementation status |
|---:|---|---|
| 1 | Persistent business days; one open date; closed date does not reopen without Owner flow | Implemented and automated-tested: one open day, persistent closed history, and no reopening operation. An Owner reopen workflow is not enabled; any future reopen must be explicit and audited. |
| 2 | Refund has a shift on current business date; cash reconciles to payout shift | Implemented and automated-tested in `refund_service`; refund payout requires the open shift on the active business date and cash payouts reduce that shift's expected cash. |
| 3 | Invoice financial year follows actual invoice timestamp in Asia/Kolkata | Implemented and automated-tested in Stage 8; sequence is based on finalization timestamp, not business date. |
| 4 | Financial hash coverage and verification at close, startup and before restore | Implemented and automated-tested for invoices, items, payments, refunds, approved cancellations, day-close snapshots and price history. Verification also runs before backup. |
| 5 | Clean-machine restore authorized by backup encryption key | Implemented and automated-tested: encrypted backup key authorizes restore to a new database; the restored database provides Owner login. Packaged first-run remains blocked by Windows Application Control. |
| 6 | Pending cancellation requests block day close | Implemented and automated-tested in service and SQLite guards. |
| 7 | Adjustment creator and approver differ; Owner cannot approve own adjustment | Deferred and not implemented. The approved simplified shift scope supports counted cash and variance reason, not a separate adjustment approval workflow. |
| 8 | Held-bill snapshots; Owner-only explicit reprice with reason and audit, without catalog/history change | Implemented and automated-tested. Owner repricing is audited and emits a bill event; catalog price/history remain unchanged. |

The checklist is authoritative. Its stage labels do not imply that deferred items are
already implemented. Migration `c52a8d14f7e6` adds database close guards for open shifts
and any draft/held bill at business-day close, plus draft/held bill guards at shift close.

## External compliance

This addendum removes tax calculations from the application scope; it does not establish
legal invoice compliance. Stage 8 finalizes no-tax sales receipts and records payments,
but it does not create statutory tax invoices or prove legal compliance. The Owner must
obtain CA confirmation of invoice and receipt requirements before using the application
for live sales.
