# Stage 7 Billing Database Impact Review

**Status: historical review, superseded for implementation.** Stage 7A.1 passed its full
test and Ruff gate. The Owner then approved the simplified Stage 7A.1/7B first draft; see
`docs/STAGE7B_IMPLEMENTATION_REPORT.md` for the implemented scope and verification. The
branch foundation, financial chain, invoice/payment design, advanced reconciliation and
other schema proposals below are reference analysis only. They are not part of the current
single-installation draft implementation.

## Current implementation correction

This review predates the final Stage 7B.1 correction. The additive migration
`c52a8d14f7e6` follows `f7a21c4d9e80` and adds guards that block day close while any
shift is open or any draft/held bill remains, plus shift close while its draft/held bills
remain. The Owner-only held-bill repricing service requires a reason and writes an audit
row and bill event atomically; it leaves catalog price and price history unchanged. These
implemented details and current verification are recorded in
`docs/STAGE7B_IMPLEMENTATION_REPORT.md` and `docs/TONIGHTS_COMPLETE_DELIVERY_REPORT.md`.

### Superseding Stage 7A scope decision

The Owner approved a simplified first draft: one global business day, Owner-only opening,
shift open/close linked to that day, one open shift per user, and day close blocked while
any shift or held bill remains. Stage 7A/7B have no branch table or branch_id. Abandoned-shift
detection, inactivity timers, force-close reconciliation, advanced cash reconciliation,
shift adjustments, and reopening are deferred. The Owner approved Stage 7B after the 7A.1
gate passed. See docs/decisions.md and `docs/STAGE7B_IMPLEMENTATION_REPORT.md`.

### Owner review status

- Stage 7A day/shift scope is approved as the simplified rules above. Force-close and
  abandoned-shift workflows are explicitly deferred. The Stage 7B migration and service
  also block day close while held bills remain.
- Future invoice-numbering design is approved: payment and invoice snapshots are atomic,
  financial year uses `Asia/Kolkata`, and a failed transaction consumes no number.
  This approves the design only; it does not authorize Stage 7 implementation.
- The draft product snapshot is accepted. The report now explicitly preserves and flags
  a line when its product becomes inactive/unavailable, and blocks future finalisation
  until the line is explicitly removed.
- Discount validation and same-key/different-payload idempotency rules are implemented in
  the approved Stage 7B first draft.

## Future Stage 7B billing impact (reference only)

- GST and all tax calculations, rates, classifications, tax breakdowns, and tax
  configuration/schema are excluded from Phase 1. Selling prices are final customer-facing
  prices. The future invoice calculation version is `v1_no_tax`.
- Bill arithmetic is line total = quantity × snapshot unit price; subtotal = sum of line
  totals; final total = subtotal − authorized discount. All stored money is integer paise.
- The older branch-based proposal below is not the approved first draft. One open business
  day is global for this installation. Its date controls business operations across
  midnight; it does not roll over from the PC clock. Opening, closing, and reopening are
  events. Each close creates a new immutable snapshot; reopening never rewrites an earlier
  snapshot.
- A bill belongs to its creating cashier's open shift on the currently open business day.
  Only one shift may be open for a user at a time. Day close is blocked by open shifts,
  held bills, unresolved cancellations, pending shift adjustments, and unresolved
  force-close reconciliation.
- Held bills retain item name, code, unit-price, and quantity snapshots. Resume never
  reprices. Cashiers may access their own held bills; Owner and In-charge may access
  another cashier's held bill with a reason and recorded actor. Routine bill lists are
  limited to the current creator/operator.
- Writes use SQLite `BEGIN IMMEDIATE` plus an optimistic bill version. Client request
  UUID plus canonical fingerprint makes same-actor/same-payload retries idempotent; changed
  actor or payload is rejected. A stale version is rejected.
- Invoice/payment finalisation remains deferred from Stage 7 because payments are outside
  this stage and the SRS finalisation flow stores payment and invoice snapshots together.
- The existing SRS v1.2 patch referenced by the review brief was not present. The explicit
  Owner GST exclusion in `docs/SRS_v1.2_phase1_scope_addendum.md` controls this report.

## Later day-close integration

Stage 7A implements the approved rule that a business day cannot close while a shift is
open. It does not implement abandoned-shift detection, inactivity timers, force-close
reconciliation, or shift adjustments.

Stage 7B blocks day close while any bill for that business day remains held. The bill must
be explicitly resumed or discarded; it is not silently carried to another date. Discard
is an append-only `bill_events` action with actor and mandatory reason. The creator may
discard their own bill; Owner/In-charge may discard another cashier's held bill with a
reason and audit entry.

## Development database and migration state

The application builds its database path from `LOCALAPPDATA`, the
`ThonmarabuPOS\data` directory, and `Settings.database_filename` (which can be set by
`THONMARABU_DATABASE_FILENAME` or `.env`). In this review environment, the resolved
filename is `thonmarabu.db` and the configured path is:

`C:\Users\rocki\AppData\Local\Packages\openai.codex_2p2nqsd0c76g0\AC\#!sandbox.{14a008cc-1eb2-423d-bbf0-7ed536ee62ba}\ThonmarabuPOS\data\thonmarabu.db`

That file does not exist in this environment. This explains why `alembic current`
produced no revision: there is no database file and no `alembic_version` table here from
which to read an applied revision. This is a sandbox LocalAppData path; on a normal
Windows installation, the path resolves under that user's LocalAppData.

The Stage 7B source migration graph head is `f7a21c4d9e80`, after `d4f8b12c6a90`.
`alembic heads` reports `f7a21c4d9e80 (head)`. The configured database file above still
does not exist, so its applied revision remains unverified. Fresh and populated disposable
database upgrade/downgrade checks are covered by `tests/test_stage7b_migration.py`.

To verify a real database, first resolve the application's actual LocalAppData and
filename settings for that installation. Inspect the resolved SQLite file read-only:
check whether `alembic_version` exists, then read its `version_num`. Compare it with
`alembic current` run against the same configuration. If the file or version table is
absent, classify that database as uninitialized; do not stamp it to a revision to make
the report appear current. Migration tests should use a disposable path, never the shop
database.

## Historical branch/future invoice schema proposal (not implemented)

All branch-owned records carry a non-null `branch_id`. User identities, roles,
role-permissions, and installation recovery keys remain installation-level. A
`user_branches` membership table controls which branches a user may operate in.
The existing `audit_logs` table remains installation-wide so its established hash
payload does not gain an unhashed branch column. Branch actions include the branch ID in
the canonical `old_value`/`new_value` payload already covered by each audit row's hash;
installation authentication/security events have no branch context.

### Branch and catalog foundation

- **branches**: `id`, globally unique `branch_code`, `name`, `is_active`,
  `created_at`, `updated_at`.
- **user_branches**: `user_id`, `branch_id`, `is_active`, `assigned_by`,
  `created_at`; primary key `(user_id, branch_id)`. Existing users are assigned to the
  default branch during migration; first-run Owner setup assigns the new Owner there.
- **categories**: add `branch_id` and a canonical `name_key`; retain the existing
  display name and active state.
- **products**: add `branch_id`; preserve `product_code`, active/available state, and
  current price. A product's category must belong to the same branch.
- **product_price_history**: add `branch_id`; product and changed-by references remain
  constrained, and history remains append-only.
- **branch_billing_settings**: one row per branch, including
  `max_quantity_per_line INTEGER NOT NULL DEFAULT 99 CHECK (max_quantity_per_line > 0)`.
- **discount_policies**: one row per `(branch_id, role_id)`; limits stored as integer
  basis points. Seed Cashier 500 bp, In-charge 1000 bp, and Owner unrestricted (null cap).

### Business day and shift foundation

- **business_days**: id, branch, local business date, open/closed state, opening actor and
  UTC time, close state/time. Unique `(branch_id, business_date)`; a partial unique
  index permits at most one open day per branch.
- **business_day_events**: append-only open/close/reopen entries with branch, day,
  sequence, actor, reason, UTC time, and related close snapshot.
- **day_close_snapshots**: append-only close/reclose snapshot with canonical payload,
  hash version, previous hash, and row hash. A new close creates a new snapshot.
- **shifts**: branch, business day, user, open/closed state, UTC timestamps, and
  integer-paise opening/count/variance values. A partial unique index permits at most one
  open shift per user. Composite foreign keys enforce that shift, user, day, and branch
  agree.

### Draft bills and events

- **bills**: internal id, globally unique bill UUID, branch, unique client request UUID
  scoped to branch, canonical request fingerprint/hash version, creator, business day,
  creator's shift, type, draft/held/discarded state, optimistic `version`,
  subtotal/discount/final total in paise, discount input/type/reason/actor/approver/
  approval time, and UTC timestamps.
- **bill_items**: bill, branch, line number, product reference, product code/name/unit
  price snapshots, integer quantity, and line total in paise. Current product/category
  status is joined to calculate a visible backend availability flag; the saved item
  snapshot is retained.
- **bill_events**: append-only per-bill ordered event rows for bill creation, item
  addition/removal, quantity change, discount set/clear/approval, hold, resume, and
  discard. Each row includes branch, bill, sequence/version, event type, actor, reason
  where required, UTC timestamp, and canonical event detail. It is the draft activity
  ledger; routine item interactions do not create one audit-log row per interaction.

### Financial integrity and future invoices

- **financial_chain**: append-only installation-wide ordered chain with branch, sequence,
  event/record identifiers, actor, UTC time, `hash_version`, canonical payload,
  `prev_hash`, and `row_hash`. It binds actual financial rows, not just an action label.
- **invoices** (future payment/finalisation stage): immutable header and totals with
  branch, issuer, bill reference, issue time, financial year/number, discount snapshot,
  and `calculation_version = "v1_no_tax"`.
- **invoice_items** (future): immutable product code/name, quantity, unit-price and line
  total snapshots. Invoice number uniqueness is scoped to
  `(branch_id, financial_year, invoice_number)`.
- Future development invoice/receipt previews must display a prominent **NOT A TAX
  INVOICE** label. Stage 7 does not build UI, a PDF, or printing. Phase 1 adds no tax
  columns or tax configuration tables.

## Constraints and indexes

- Branch codes are globally unique. Category names are unique per branch by a stored
  trimmed, Unicode case-folded `name_key`: unique `(branch_id, name_key)`. Product
  codes are unique per branch: unique `(branch_id, product_code)`. Generated
  `DISH0001`-style codes use a branch-local sequence inside `BEGIN IMMEDIATE` and
  remain immutable.
- Composite unique keys and foreign keys enforce same-branch links: product/category,
  price-history/product, bill/shift/day/creator, bill-item/product, and all event parent
  records. Catalog, bill, and financial queries always filter by the authorized branch.
- A selected `branch_id` is resolved against the authenticated user's active
  `user_branches` membership; a caller-provided branch ID alone never grants access.
- `bill_items.quantity` has a database check `quantity > 0`. Services and a
  SQLite-compatible insert/update trigger enforce the branch's configured maximum,
  default 99. If the configured maximum is later lowered beneath an existing quantity,
  retain and flag that line; validation blocks finalisation until corrected.
- Unit price, line total, subtotal, discount, and final total are integer paise and
  nonnegative. Checks enforce line total = quantity × snapshot unit price,
  discount <= subtotal, and final total = subtotal − discount.
- Unique indexes: one open business day per branch; one open shift per user;
  `(branch_id, client_request_uuid)`; `(bill_id, event_sequence)`; discount policy per
  branch/role; and invoice number per branch/financial year. Add indexes for branch/date,
  branch/status, branch/product code, category, bill status/owner, and event/chain
  sequence lookups.
- SQLite triggers block update/delete on `bill_events`, financial-chain rows, day events,
  close snapshots, invoices, invoice items, price history, and audit logs. Bills and
  their items remain mutable only while draft/held; discarded/finalized states cannot be
  reopened by ordinary item-edit calls.

### Idempotency contract

For bill creation, the client supplies a UUID scoped by branch. Under `BEGIN IMMEDIATE`,
the service normalizes the semantic request payload (branch, actor, bill type, and any
initial items) and stores its versioned request fingerprint with the created bill.

- Same branch, actor, UUID, and fingerprint: return the existing bill/result; do not
  create another bill or append a second creation event.
- Same UUID with a different fingerprint, actor, or branch: reject with an idempotency
  conflict and make no changes. Never return another cashier's bill merely because a UUID
  collided.
- Later item/quantity/hold commands use the bill's optimistic version and their own
  command UUID/fingerprint. A repeated command with the same payload returns its recorded
  result; reusing that command UUID with different payload is a conflict.

The fingerprint binds request content; it does not replace the database unique constraint
or the transaction lock.

## Quantity, availability, discounts, and totals

### Quantity

Quantity is a positive integer. The branch setting defaults to a maximum of 99 per bill
line and can be changed by an authorized settings operation. Each add/update validates
both bounds. Bill validation and future invoice finalisation recheck the current setting.
If a later settings change makes a saved line exceed the maximum, the line remains
visible and flagged until explicitly corrected or removed.

### Product status after adding a line

Adding an item requires an active product, an available product, and an active category.
Afterward, catalog status changes do not delete the line, alter its saved name/code/price,
or reprice it. Reads join the current product/category and return a blocker such as
`product_inactive`, `product_unavailable`, or `category_inactive`. Future invoice
finalisation rejects the bill while any such line remains. The user must explicitly
remove the line, which appends a `line_removed` bill event.

### Complete discount validation

- A discount requires a non-empty trimmed reason. Percent inputs use integer basis points;
  fixed discounts are entered/stored in paise. Negative inputs are rejected.
- For percentage input `p_bp`, calculate
  `discount_paise = ROUND_HALF_UP(subtotal_paise × p_bp / 10,000)`. For a fixed discount,
  `discount_paise` is the requested paise amount. The effective percentage for both
  forms is `discount_paise / subtotal_paise × 100`; do not compare only the requested
  percentage for fixed discounts.
- Enforce role limits without floating point. For a capped role with limit `limit_bp`,
  the discount is within limit exactly when
  `discount_paise × 10,000 <= subtotal_paise × limit_bp`. Equality is allowed. A
  positive discount on a zero subtotal, or any discount greater than subtotal, is
  rejected. Owner is unrestricted by role percentage but remains subject to the
  subtotal ceiling.
- If the effective percentage exceeds the actor's role cap, require a valid 6-digit PIN
  from an active, branch-authorized strictly higher role: Cashier may be approved by
  In-charge or Owner; In-charge by Owner. Owner needs no higher-role approval.
  Persist actor, approver, approval time, and the approved bill version/discount/subtotal.
- Every item or quantity change recomputes subtotal, percentage discount amount, and
  effective percentage. A fixed discount that would exceed the new subtotal causes the
  edit to roll back; the discount must first be reduced or cleared. If the discount
  remains over the actor's cap after recalculation, clear its old approval binding and
  require fresh higher-role PIN approval for the new bill version. Changes inside the
  actor's limit need no approval. No mutation may leave a negative final total.

## Three distinct event and integrity records

1. **Existing `audit_logs` chain:** security and sensitive business actions: login and
   authorization events, discount/PIN approvals, cross-cashier access, sensitive discard
   or repricing. Its current SHA-256 scheme remains unchanged. It is not a per-item cart
   log and does not by itself prove the underlying financial rows.
2. **`bill_events`:** append-only draft history for routine item and bill-state changes.
   It is sequenced per bill and stores the event payload and actor. It is not the audit
   chain and is not the final financial integrity chain.
3. **`financial_chain`:** separate content-bound chain for financial records and
   postings, including future invoices/items, discounts at finalisation, price history,
   cancellations/refunds, shift adjustments, and day-close snapshots. Verification
   rebuilds canonical payloads from source rows, then checks payload, previous hash, and
   row hash. Local hashes do not protect against an attacker who can rewrite the whole
   database; independent checkpoints and verified backups remain necessary.

All required entries are atomic. Under one `BEGIN IMMEDIATE`, a draft bill mutation,
recomputed totals/version, required `bill_events` row, and any required audit record
commit together or roll back together. A financial record mutation and its financial-chain
entry (plus any required audit row) also commit together. Read the previous financial
hash only after acquiring the write transaction.

### Financial `canonical_json` and hash version 1

- Normalize every string and object key to Unicode NFC; reject keys that collide after
  normalization. Sort object keys by Unicode code point.
- Allowed JSON values are objects, arrays, strings, booleans, null, and integers. Reject
  floats and non-finite numbers. Store money as integer paise and quantities as integers.
  Normalize timestamps before encoding to UTC ISO-8601 with six fractional digits and a
  trailing `Z`. Array order is explicit (bill line number, then stable record ID).
- Serialize as UTF-8 JSON with no insignificant whitespace, sorted keys,
  `ensure_ascii=False`, and NaN disabled. Include `hash_version: 1` in every canonical
  envelope. Decimal calculations are rounded before serialization; Decimal values do not
  appear directly in financial payloads.
- For v1, `GENESIS_HASH` is 64 zero hex characters. Compute:
  `row_hash = lowercase_hex(SHA256(b"THONMARABU-FINANCIAL\x00v1\x00" + bytes.fromhex(prev_hash) + UTF8(canonical_json)))`.
  Store the integer `hash_version`, exact canonical JSON, lowercase previous hash, and
  lowercase row hash. Never alter the existing audit-chain formula as part of this work.
- Fixed conformance vectors (both use the 64-zero genesis hash):

  | Canonical JSON UTF-8 text | Expected row hash |
  |---|---|
  | `{"event":"bill_finalized","hash_version":1,"record":{"total_paise":100}}` | `55f4ae69693290af95ea8199803816ac870803b6ae16a768a929b11f7e648e3e` |
  | `{"branch_id":1,"hash_version":1,"product_name":"Café","unit_price_paise":1250}` | `cd5f8fa4ff3e2d6ca9341a192b9ec2fffe7fbe947d32676ca7cd8254da81453b` |

These vectors must be copied into tests exactly. Add tests for decomposed/precomposed
Unicode normalization, key collision rejection, arrays, timestamps, and rejection of
floats.

## Invoice calculation and development safeguard

Future immutable invoices store `calculation_version = "v1_no_tax"`. This version means
the no-tax formula above and must be retained on each invoice so a later software release
cannot silently reinterpret old totals. Invoice and item snapshots include the exact
integer-paise values used for the total. No GST or other tax calculation/schema is part of
Phase 1.

Any future development invoice/receipt preview must visibly display **NOT A TAX INVOICE**.
This is a safeguard label for development artifacts. Stage 7 builds no invoice template,
PDF, printer support, or UI.

## Future invoice finalisation and numbering

The Owner approved this future design. Finalisation belongs to the payment/invoice stage,
not the current Stage 7 implementation:

- Convert the UTC issue timestamp to `Asia/Kolkata`; financial year is 1 April through
  31 March. Do not derive it from the PC date or business-day date.
- Maintain a sequence row per `(branch_id, financial_year)`. Under `BEGIN IMMEDIATE`,
  validate the bill, recheck product availability and discount authorization, allocate
  the next number, insert payment rows plus immutable invoice and item snapshots, update
  bill state, and append the financial-chain record in one transaction.
- A failed operation rolls back the sequence increment, payment rows, invoice rows, bill
  state, and chain entry together, so a failed transaction consumes no number. Once an
  invoice number commits, cancellation does not free or reuse it.
- Enforce unique `(branch_id, financial_year, invoice_number)`. A finalisation retry
  with the same command UUID and request fingerprint returns the existing invoice; a
  reused UUID with different content is an idempotency conflict.
- Store `calculation_version = "v1_no_tax"` on the invoice. No tax schema/calculation
  is introduced. Development output displays **NOT A TAX INVOICE**.

## Migration sequence after approval

All revisions are new and additive after `b7a5c102d649`; never edit an applied
migration.

1. **Branch foundation and catalog backfill:** create `branches`, insert one technical
   default row with globally unique code `DEFAULT`, create `user_branches`, assign
   existing catalog and all existing users to it, and add/backfill `branch_id` on
   categories, products, and price history. For price history, derive branch through its
   product. Rebuild SQLite tables where needed to make branch IDs non-null and add
   composite foreign keys. Replace global category/product uniqueness with the scoped
   constraints above. Update catalog query scope in the later service step.
2. **Branch billing settings and operating foundation:** create the quantity setting,
   discount policy defaults, business days/events/close snapshots, and shifts with branch
   constraints and partial unique indexes.
3. **Draft billing:** create bills, bill items, and append-only bill events; seed no sample
   bills or owner account. Enforce quantity, money, branch, and status constraints.
4. **Financial integrity:** create the versioned append-only financial chain and its
   triggers. Do not backfill made-up financial events; document any baseline checkpoint
   separately.
5. **Later payment/invoice stage:** add immutable invoices/items and FY numbering only
   when payment/finalisation work is approved. Include `calculation_version` and the
   development warning behavior.

Each step needs populated-data upgrade and disposable downgrade tests. SQLite table
rebuilds must preserve rows, indexes, foreign keys, and existing triggers. Downgrade
drops data and remains development-only. Run `alembic current` against the actual
installation database only after its path is verified.

## Service boundaries

- **Branch access:** resolve the current branch from an authenticated session and active
  `user_branches` membership. Repositories require a branch ID on branch-owned reads and
  writes; service methods do not trust a raw caller-supplied ID.
- **Business-day/shift services:** own opening, closing, reopening, open-shift checks,
  close blockers, and immutable event/snapshot writes. Refunds later require an open
  shift on the current business date and never rewrite closed records.
- **Bill service:** create an idempotent draft, add/update/remove items, compute snapshots
  and totals, hold/resume/discard, enforce owner/branch scope, and reject stale versions.
  Own-bill access and cross-cashier permissions are checked here.
- **Discount service:** validate reason, value, subtotal, effective percentage, role
  cap, approver hierarchy, active branch membership, and PIN. It revalidates after every
  item/quantity change and records the approver.
- **Audit service:** records sensitive/security actions only. Every draft interaction uses
  `bill_events`; no one-row-per-cart-click audit behavior.
- **Financial integrity service:** produces and verifies canonical financial payloads.
  It joins the caller's transaction and appends only after `BEGIN IMMEDIATE`.
- **Future invoice service:** finalises an eligible bill and payment atomically, assigns
  the branch/FY invoice number, snapshots line/discount values, writes the financial-chain
  entry, and persists `v1_no_tax`. It is outside Stage 7 until separately approved.

## Proposed implementation stages

These are later-stage sequencing recommendations. Stage 7A is complete; its implementation
report must be reviewed before any Stage 7B work begins.

1. **Stage 7A — Branch and persistence foundation:** add the approved default branch and
   catalog backfill, branch membership/settings, business-day/shift and draft-bill
   schemas, bill events, discount policies, and financial-chain tables in new revisions.
   Add constraints/triggers and prove populated upgrade/downgrade on disposable SQLite
   files.
2. **Stage 7B — Branch-aware catalog and bill services:** make category/product reads
   branch-scoped; create idempotent drafts; add/update/remove snapshotted lines; retain and
   flag later-inactive products; hold/resume/discard; emit bill events; reject stale
   versions and cross-cashier access without permission.
3. **Stage 7C — Discounts and totals:** implement percentage/fixed discount normalization,
   mandatory reason, exact role-cap check, higher-role PIN approval, approver recording,
   subtotal revalidation, and atomic rollback.
4. **Stage 7D — Integrity and verification:** append required audit and financial-chain
   entries inside each business transaction; implement verifiers; exercise idempotency,
   concurrency, failure rollback, branch isolation, and immutable records.
5. **Stage 7E — Review gate and handoff:** run the agreed tests, Ruff, and disposable
   Alembic checks; document any unresolved issue. No UI, payment processing, invoice
   issuance, PDF, printer, inventory, or tax work is included.
6. **Later payment/invoice stage:** implement payment and invoice finalisation together,
   with the approved financial-year sequence and `v1_no_tax` snapshot. Day-close,
   cancellation/refund, and shift-adjustment services also remain separately scoped.

## Test plan

- **Migration/data:** upgrade from `b7a5c102d649` on empty and populated disposable
  databases; assert default branch assignment, user membership, catalog backfill,
  branch-scoped uniqueness, same-branch composite FKs, indexes, trigger behavior, and
  downgrade. Confirm the actual shop DB path/revision only by read-only inspection.
- **Business day/shift:** one open day per branch and one open shift per user; business
  date stable across midnight; close/reopen events and snapshots append-only; normal
  close blocked by open shifts, held bills, unresolved cancellations/adjustments, and
  force-close reconciliation. Test force-close role/reason/actor records, unavailable
  shift owner handling, and no guessed cash count.
- **Held-bill close behavior:** day close fails while a bill is held. Explicit resume or
  authorized discard resolves it; verify no silent carryover or deletion and correct
  event/actor/reason records.
- **Quantity:** accept 1 and configured maximum 99; reject zero, negative, fractional,
  and 100; test a changed per-branch maximum and retain/flag an existing line if the
  maximum is reduced.
- **Availability:** add a valid product, then deactivate it, mark it unavailable, or
  deactivate its category. Verify the saved line and snapshots remain, the service
  returns the correct blocker, and future finalisation rejects until explicit removal.
- **Discounts:** missing/blank reason; percentage and fixed calculations; fixed effective
  percentage; paise rounding; Cashier/In-charge/Owner caps; exact threshold; valid and
  invalid higher-role PIN; approver identity/timestamp; over-subtotal rejection; zero
  subtotal; revalidation after item and quantity changes; stale approval invalidation.
- **Bill events:** expected append-only events and order for add/remove/quantity/hold/
  resume/discard; UPDATE/DELETE blocked; event insert failure rolls back bill changes.
  Confirm routine line edits do not generate audit-log rows.
- **Transactions/concurrency:** failure injection after bill/item/totals/event/audit/hash
  writes leaves no partial state; concurrent edits with stale versions fail cleanly;
  identical branch/actor/client UUID and fingerprint returns the existing result;
  conflicting payload, actor, or branch reuse is rejected without mutation. Repeat this
  for item commands and future invoice-finalisation retries.
- **Authorization/branch scope:** per-role permissions; creator's open-shift rule;
  cross-cashier held access and reason; branch membership required on every lookup;
  cross-branch codes may repeat while same-branch duplicates fail; no cross-branch
  category/product/bill/shift references.
- **Hashes/invoices:** verify both fixed vectors, chain verification, tamper detection,
  source-row recomputation, and atomic financial entry. In the later invoice stage assert
  `v1_no_tax`, no tax columns, and visible **NOT A TAX INVOICE** on development output.

## Remaining Owner decisions for later billing stages

The Owner has specified or approved the following future billing requirements: retain
and flag a line after its product becomes unavailable; validate every discount and
revalidate it after line changes; require higher-role PIN approval above role limits;
reject same-UUID/different-payload retries; and finalise future invoices atomically with
payments using Asia/Kolkata financial years and rollback-safe numbering. Invoice
numbering is approved as a future design. These decisions do not authorize Stage 7B.

There is no additional Owner approval gate for the implemented Stage 7B scope. Branch
support and the financial integrity chain remain deferred. The approved future invoice
design retains Asia/Kolkata financial-year numbering, atomic invoice/payment snapshots,
and rollback-safe numbering; legal invoice/receipt compliance still requires CA review.

## Risks and deferred features

- Existing catalog rows need a branch backfill and SQLite table rebuild. A wrong branch
  mapping could expose or misattribute catalog data; this installation begins with one
  default branch and needs a tested rollback path.
- Existing global uniqueness becomes branch-scoped. With one branch, existing codes and
  names remain unique; future branches may reuse a code/name. Every repository and search
  path must apply authorized branch scope.
- Lowering a configured quantity maximum can leave existing drafts requiring correction.
  The design retains and flags those lines and blocks finalisation.
- Direct database-file access can rewrite local bill events and hash chains. External
  checkpoints, restricted backups, and restore verification remain needed.
- SRS FR-BILL-07 invoice finalisation depends on payments, which Stage 7 excludes.
  Invoice numbering, payment, refund, cancellation, tax/legal receipt compliance,
  day-close operations, shift adjustments, backup/restore service, UI, PDF, and printing
  remain deferred. CA confirmation of legal invoice/receipt requirements remains needed
  before live use.
- The current sandbox has no configured database file, so its applied migration state
  cannot be verified. Do not infer the deployed shop database state from Alembic's source
  graph.
