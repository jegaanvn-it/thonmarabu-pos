# Architecture decisions

- Desktop UI: PySide6.
- Database: one SQLite database in WAL mode for the single-terminal Phase 1.
- ORM/migrations: SQLAlchemy 2.x and Alembic.
- Validation: Pydantic.
- Password hashing: Argon2id.
- PDF invoices: ReportLab.
- Money: integer paise in storage; `Decimal` in calculations.
- Services do not import PySide6.
- Financial records are append-only; corrections use reversal/cancellation records.
- FastAPI/mobile/cloud sync are deferred to a later phase.

## Freeze status

SRS v1.1 remains the source baseline. The Owner-directed
`SRS_v1.2_phase1_scope_addendum.md` supersedes its tax/GST requirements for this
application: GST and tax are out of scope. Do not call all requirements fully frozen
until the remaining SRS open items are decided or explicitly deferred. CA confirmation
of legal invoice and receipt requirements is still required before live use.

## Stage 5 authentication and audit decisions

- Passwords use Argon2id and require 12–256 characters with at least four distinct
  characters; passphrases are accepted without character-class rules. Approval PINs are
  exactly six ASCII digits and use Argon2id.
- Five consecutive password or approval-PIN failures cause a five-minute lock. Expiry
  resets that counter. Timestamps are UTC-aware in the service layer.
- Auth sessions are held only in process memory, contain a random session identifier and
  user ID, and expire after the configurable idle timeout (default five minutes).
- An initial or replacement recovery key is generated with a cryptographic random source,
  returned once, and stored only as an Argon2id hash. Login remains blocked until
  `confirm_recovery_key()` records that the Owner saved the key.
- Audit-chain genesis is 64 zeroes. Rows are hashed as SHA-256 over the previous hash
  followed by compact UTF-8 JSON with sorted keys for the row fields, including the UTC
  timestamp. This is database-local tamper evidence; independent daily checkpoints remain
  a separate SRS requirement.

## Stage 5.1 recovery-key decision

- The recovery key belongs to the installation, not one Owner. Reset requires the caller
  to select an active Owner by user ID; only that account is reset. Five failed recovery
  key attempts lock further attempts for five minutes. Owners should create a second Owner
  account so another active Owner remains available for shop administration. Recovery-key
  failures and lockout attempts are audited.

## Stage 6 catalog decisions

- Dish codes are generated as `DISH` plus a four-digit minimum sequence, using the highest
  existing numeric suffix plus one while holding SQLite's immediate write transaction.
  Codes are immutable.
- New dishes and category changes require an active category. Inactive categories remain
  stored. Catalog searches include unavailable active dishes by default and return their
  availability state; callers can explicitly exclude them. Inactive dishes and dishes in
  inactive categories stay out of normal search results. Soft-disabled dishes and
  categories are retained and SQLite triggers block hard deletion.
- Product price changes are separate from ordinary product edits and write the current
  price, price history, and audit event atomically. All roles receive the dedicated
  `catalog.view` permission for catalog reads.

## Stage 7 billing scope decisions

- Product selling prices are final customer-facing prices. Line totals use quantity ×
  snapshot unit price; subtotal is the sum of line totals; payable total is subtotal minus
  authorized discount. GST and tax calculations, columns, tables, and configuration are
  excluded by the SRS v1.2 scope addendum.
- The Owner approved Stage 7A.1, then Stage 7B after 7A.1 passed its complete pytest and
  Ruff gates. Stage 7B is limited to editable draft/held/discarded bills, item snapshots,
  discounts, reasoned hold/resume/discard, and append-only draft bill events. No branch
  model is included in this single-installation first draft.
- Each bill line quantity is a positive integer, with a configurable per-line maximum of
  99 by default. A line snapshots product code, name, and unit price when added. If the
  product or category later becomes unavailable, the line stays present and exposes an
  unavailable flag. It is not automatically removed or repriced.
- Percentage discounts are supplied in integer basis points (500 = 5%); fixed discounts
  are integer paise. Percentage discounts round to the nearest paise using half-up
  rounding. Every applied discount requires a reason. Cashier and In-charge limits
  default to 500 and 1000 basis points; Owner is unrestricted. Above-limit discounts
  require an active higher-role Owner/In-charge approval PIN and record the approver.
  Line or quantity changes recalculate a fixed discount's effective percentage and fail
  atomically if the cap would be exceeded or the discount would exceed subtotal.
- Bill creation is installation-wide idempotent by client UUID and canonical request
  fingerprint. Same actor and payload returns the existing bill; changed actor or payload
  is rejected. Critical writes use `BEGIN IMMEDIATE` plus the expected bill version.
- Ordinary bill lists are scoped to the current creator/operator. Owner/In-charge access
  to another cashier's held bills requires the held-bill permission, a reason, and an
  audit entry. Bill events record item and draft lifecycle changes; routine item events
  are not copied into `audit_logs`.
- Existing `audit_logs` remain the audit hash chain. `bill_events` are append-only event
  rows whose `hash_version` identifies canonical JSON serialization; they are not a hash
  chain. A separate financial integrity chain is deferred until a future invoice/payment
  implementation, where each financial mutation and its chain row must be atomic.
- This stage completes draft subtotal and discount arithmetic only. It does not finalize
  invoices or persist a calculation version. Future invoice snapshots must store
  `calculation_version = "v1_no_tax"`; any future development invoice/receipt display
  must visibly say **NOT A TAX INVOICE**. Those safeguards are documented requirements,
  not UI implemented here.
- Legal invoice requirements still require CA confirmation before live use.

## Owner-approved Stage 7A scope

- Stage 7A implements one global business day at a time. Only the Owner opens a day;
  its business date is derived from India Standard Time at opening and remains active
  across midnight until explicitly closed. No automatic rollover or reopen workflow is
  included.
- The existing day.finalize permission (Owner and In-charge) governs closing the day.
  A day cannot close while any shift is open or any draft or held bill remains for that
  day. A shift cannot close while its draft or held bills remain. There is no
  force-discard close workflow.
- Cashiers and other roles already holding shift.manage_own may open and close their
  own shift while a business day is active. A user may have only one open shift globally.
  Owner and In-charge may close another user's shift with a mandatory reason, using the
  new shift.close_other permission. day.open is Owner-only.
- Closed business-day and shift records are preserved and immutable; no hard delete,
  reopen, abandoned-shift detection, inactivity timers, force-close reconciliation,
  advanced cash reconciliation, or shift-adjustment approval workflow is included.
- Branch tables and branch_id are deferred from this simplified first draft. Stage 7A
  remains single-installation/global; revisit branch scoping before multi-branch use.
- Day dates are unique and cannot be reopened. Opening requires today's date in
  Asia/Kolkata and a date later than the most recently closed business day.
- New shifts require an explicitly supplied opening cash amount in integer paise. Shift
  closure requires an explicitly supplied counted cash amount. Legacy unknown amounts
  remain NULL. Owner/In-charge cross-user closure records a mandatory reason, closer,
  `forced=true`, and an atomic audit record.
- Stage 7A.1 passed migration, full test, and Ruff checks. Stage 7B is now Owner-approved
  as the first draft billing foundation. Payments, invoice finalisation/numbering, tax,
  refunds, cancellations, inventory, dashboard, day reopening, branch
  support, and advanced shift reconciliation remain outside the approved work.

## Later Windows deployment scope

The later Windows deployment milestone adds draft-only receipt preview and printing.
This does not change the Stage 7B boundary: invoice printing, payment receipts, statutory
invoices, tax, and cash-drawer commands remain deferred. Draft output must prominently
say `DRAFT — NOT A TAX INVOICE`.

## Stage 7B.1 delivery correction

- Migration `c52a8d14f7e6` is additive after Stage 7B. It blocks business-day close while
  shifts are open or any draft/held bill remains, and blocks shift close while its draft/
  held bills remain. This supersedes older report wording that mentioned only held bills.
- Owner-only held-bill line repricing is implemented with a required reason and atomic
  audit plus bill event. It changes the bill snapshot only; catalog price and product
  price history are unchanged.

## Stage 8 finalized-sale and refund implementation

- The later Stage 8 implementation supersedes earlier statements above that sale
  finalization, payments, refunds, reports, receipt printing and the financial chain are
  deferred. It adds them without GST or tax schema.
- Finalization runs inside one `BEGIN IMMEDIATE` transaction. It rechecks the bill
  version, items, product availability, discount approval and payment sum; writes
  invoice, item and payment snapshots; allocates the invoice number and daily token;
  records the bill's `finalized_at` marker; and appends financial-chain and audit rows.
  Failure rolls back all of these changes. Retries with the same key and payload return
  the existing invoice; a changed payload is rejected.
- The invoice number uses the finalization instant in `Asia/Kolkata` and the Indian
  1 April–31 March financial year. The daily token is scoped to the business date.
  Sequence counters are transactional, so a failed finalization does not consume a
  number. A clock rollback before the latest invoice timestamp blocks finalization.
- Invoices, invoice items, payments, refunds, day-close snapshots and chain entries are
  immutable in SQLite. A bill's `finalized_at` plus its unique invoice is the authoritative
  finalization marker; the original constrained draft status column is retained for
  migration compatibility. The bill service reports the effective lifecycle as
  `finalized` after that marker is set.
- Cash, UPI, card and split payments store integer paise. Cash records tendered and
  change. UPI/card require an explicit operator confirmation and optional reference;
  the POS does not contact a payment gateway.
- Refunds require an open shift on the active business date and are linked to that
  payout shift. Cash expected at shift close includes that shift's cash payments and
  cash refunds. Full voids are approved cancellation requests and create matching
  immutable refund rows; pending requests block business-day close.
- The financial chain is separate from `audit_logs` and draft `bill_events`. Its
  `canonical-json-v1` SHA-256 entries bind invoice, item and payment snapshots, refunds,
  approved cancellations, closing snapshots and existing price-history records. Chain
  verification runs at startup, before backup/restore, and before business-day close.
  It is local tamper evidence, not a defense against an attacker who can replace the
  entire database and all local backups.
- Reports use invoice timestamps in India time and separate gross subtotal, discounts,
  net sale totals and refunds. The application is not a GST or statutory invoicing
  system. Final output is `SALES RECEIPT — NOT A TAX INVOICE`; calculations use the
  approved `v1_no_tax` version.
- Shift-adjustment workflows, branch-scoped operation, UPI/card settlement verification,
  payment correction workflows, cash-drawer control, invoice PDF generation and
  statutory tax features remain deferred.
