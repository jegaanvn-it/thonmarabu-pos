# Stage 7B Implementation Report

**Status:** Historical Stage 7B implementation plus final 7B.1 verification. Current
corrections and verification are in the follow-up section at the end. Stage 8 and invoice
finalization were not started.

## Implemented

- Added the `f7a21c4d9e80` Alembic revision after `d4f8b12c6a90`. It creates
  `billing_settings`, `discount_policies`, `bills`, `bill_items`, and `bill_events`, and
  seeds Cashier 500 bp, In-charge 1000 bp, and unrestricted Owner policies. Earlier
  migration files were not edited.
- Bills have installation-unique bill and client-request UUIDs, a canonical request
  fingerprint and version, creator/current operator, business-day and shift references,
  `counter`/`takeaway` type, draft/held/discarded status, optimistic version, paise totals,
  discount/approver details, and UTC timestamps. Creation requires the creator's open
  shift on the open business day.
- Bill lines snapshot product code, name, and unit price. Quantity is a positive integer,
  default maximum 99 per line, configurable by the Owner. SQLite checks/triggers guard
  quantity and paise totals, line snapshot immutability, line lifecycle, valid bill
  context, state transitions, and bill/event deletion rules.
- Draft services create bills idempotently, add/update/remove lines, compute subtotal and
  final total, apply/clear discounts, hold/resume/discard, retrieve/list own bills, and
  provide a reasoned, audited path for Owner/In-charge access to other cashiers' held
  bills. Ordinary bill lists return only bills where the actor is creator or current
  operator.
- Discounts use integer basis points for percentages and integer paise for fixed amounts.
  Percentage results use `Decimal` and half-up paise rounding. Each applied discount has
  a reason and actor. Above-limit discounts require a higher-role PIN and record the
  approver. Subtotal/discount changes are revalidated after line changes; a saved higher
  role approval remains valid while it still meets the current policy. Configuration
  changes are rejected if they would invalidate an active bill.
- Existing lines are retained and `BillItem.is_unavailable` reflects current product or
  category availability. New lines for unavailable products are rejected. Existing
  snapshots are not silently removed or repriced.
- `bill_events` append item additions/removals, quantity changes, discount changes, hold,
  resume, and discard. Bill mutations and their required event/audit entries commit or
  roll back together. Day close blocks when any shift remains open or any draft/held bill
  remains; shift close also blocks on a draft/held bill.

## Calculations and integrity boundaries

Draft arithmetic is complete through:

```text
line total = quantity × snapshot unit selling price
subtotal = sum(line totals)
final total = subtotal − authorized discount
```

All money is integer paise in storage; no float is used. The implementation has no GST,
tax calculations, rates, classifications, tax schema, or tax breakdowns.

Three integrity mechanisms are distinct:

- `audit_logs` retain the existing Stage 5 append-only audit hash chain.
- `bill_events` are append-only draft event rows. Their `hash_version` records the
  canonical JSON serialization version; bill events do not have a previous hash or row
  hash and are not a hash chain.
- A separate financial integrity chain is deferred until a future approved
  invoice/payment stage. A future financial mutation and its chain row must be in one
  transaction.

`canonical-json-v1` is used in the bill creation fingerprint. A fixed test vector checks
`{"a":1,"z":"é"}` and hash
`caf29a7678818fe9c4c02ca773415680d64ee847dc98583e6b55be8d3e43f9ad`.

## Transaction and security limits

- Mutating service methods acquire `BEGIN IMMEDIATE`, compare the supplied bill version,
  then write the bill, event, and applicable audit rows in one SQLite transaction.
- Retrying the same client UUID with the same actor and canonical payload returns the
  existing bill ID. Reuse with a different actor or payload raises an idempotency conflict.
- Higher-role approval PIN verification is performed through the existing auth service
  before the billing write transaction so failed PIN audits persist. If PIN verification
  succeeds but the later billing transaction fails, its authentication audit remains;
  the bill, event, and billing audit roll back together. PINs are never stored in bill
  records or logs.
- SQLite triggers enforce the database rules but are SQLite-specific. Direct access to
  the database file remains privileged access; no external financial-chain checkpoint is
  created in this stage.
- The unavailable flag is a live catalog-derived property. No invoice/finalization service
  exists yet to enforce the future rule that an unavailable line must be explicitly
  removed before issuance.

## Migration verification

- Source graph: `f7a21c4d9e80 (head)`, parent `d4f8b12c6a90`.
- Fresh disposable database: upgraded from `d4f8b12c6a90` to head, schema/seed values,
  constraints, indexes and triggers checked, then downgraded to `d4f8b12c6a90`.
- Populated disposable database: existing users, catalog, business day and shift survived
  upgrade; billing constraints/triggers were exercised; downgrade removed only Stage 7B
  objects and preserved prior rows.
- The configured development DB path resolves to
  `C:\Users\rocki\AppData\Local\Packages\openai.codex_2p2nqsd0c76g0\AC\#!sandbox.{14a008cc-1eb2-423d-bbf0-7ed536ee62ba}\ThonmarabuPOS\data\thonmarabu.db`.
  That file is absent, so its applied migration revision cannot be verified. No migration
  was run against a shop database.

## Verification results

- Full pytest: **157 passed in 87.16s**.
- Ruff: **All checks passed!**
- `alembic heads`: **f7a21c4d9e80 (head)**.
- Tests cover bill creation/idempotency, item snapshots and edits, unavailable products,
  role discount limits and approval PINs, discount revalidation, hold/resume/cross-cashier
  access/discard, audit/event records, rollback, concurrent edits, business-day close,
  canonical hash vector, and fresh/populated migration upgrade/downgrade.

## Deferred and unresolved

- Invoice finalization/numbering, payments, refunds, cancellations, receipts, PDF/printing,
  UI, inventory, branch support, and advanced shift reconciliation remain deferred.
- A future invoice snapshot must persist `calculation_version = "v1_no_tax"`; future
  development invoice/receipt output must visibly display **NOT A TAX INVOICE**. Neither
  is implemented in this draft because no invoice or UI exists.
- CA/legal invoice and receipt review remains external. GST/tax remains out of Phase 1.
- The authoritative eight-item SRS v1.2 checklist is now in
  docs/SRS_v1.2_requirements_checklist.md; the scope addendum maps all eight items and
  labels deferred requirements explicitly.
- The configured development database is absent and the actual shop database state is
  unknown. Passing disposable-database tests does not establish production readiness.

## Historical Stage 7B final verification (2026-11-30)

This verification table records the source state before the Stage 7B.1 follow-up. Its
FAIL and NOT PROVEN entries below are superseded by the final verification section at
the end of this report.

Verification date: 2026-11-30. This was a source, migration and test review. No
application code or migrations were changed. The documentation changes record the
findings and reconcile the supplied Owner checklist.

| Check | Result | Source and tests | Evidence, gap, and code-change status |
|---|---|---|---|
| 1. Discount policy administration | FAIL | app/services/billing_service.py, set_role_discount_limit; MANAGE_SETTINGS. tests/test_permissions_service.py::test_permission_matrix_matches_seeded_srs_roles; tests/test_billing_services.py::test_setting_changes_cannot_invalidate_active_bills. | The decorator requires MANAGE_SETTINGS and the method also checks that the actor's role is Owner. Policy update and audit call occur before the same commit, so source shows atomicity. However, the method accepts no reason argument and records the constant “Owner changed discount policy”; the caller cannot supply a mandatory reason. No test proves a successful policy change has an atomic audit entry or directly rejects Cashier/In-charge calls to this method. Code fix and focused tests are required for the reason requirement; add the stated policy-write tests with that fix. |
| 2. Fixed discount normalization | PASS; zero-subtotal policy NOT PROVEN | app/services/billing_service.py, _discount_amount, _effective_basis_points, set_discount; tests/test_billing_services.py::test_discount_role_limits_fixed_normalization_and_higher_role_pin; tests/test_billing_services.py::test_discount_cannot_exceed_subtotal_and_is_revalidated_after_quantity_change. | Fixed input remains stored as paise in discount_input_value; the service computes effective basis points as Decimal(discount_paise) × 10000 ÷ subtotal_paise for policy checks and event/audit data. It does not quantize this ratio and does not persist a normalized percentage column; the bill keeps the original fixed input and discount amount, while the event/audit stores the effective basis points as text. Percentage amounts calculate subtotal × basis points ÷ 10000 and round half-up to a whole paise. At zero subtotal, set_discount rejects fixed zero earlier because input must be positive; a positive fixed discount is rejected because it exceeds subtotal. A percentage discount computes to 0 paise and is accepted with 0% effective basis points. No test covers zero subtotal, and the supplied requirement does not say whether a percentage discount on an empty bill must be rejected. No code change is required absent that policy decision. |
| 3. Bill creation event | PASS in source; failure-injection coverage NOT PROVEN | app/services/billing_service.py, create_bill and _append_event; tests/test_billing_services.py::test_creation_idempotency_snapshots_item_updates_and_removal; tests/test_billing_services.py::test_event_failure_rolls_back_item_and_totals. | A new bill and bill_created event are inserted in one BEGIN IMMEDIATE transaction and committed once. Initial item events are in that same transaction. The duplicate idempotent lookup returns before appending another creation event. The idempotency test asserts one bill_created event after retry. The event-failure test injects failure for a later item mutation, not for creation; failed creation rollback follows the source exception path but has no dedicated failure-injection assertion. No implementation fix is indicated; creation-failure test coverage remains a recommendation. |
| 4. Canonical serialization | PASS | app/core/canonical_hash.py; app/services/billing_service.py, _request_fingerprint, create_bill and _append_event; tests/test_billing_services.py::test_canonical_hash_has_fixed_vector_and_rejects_floats. | canonical-json-v1 is used for the bill request fingerprint and as the hash_version on bill events. Serialization sorts object keys, uses compact separators, emits Unicode directly as UTF-8, normalizes aware datetimes to UTC with microseconds and Z, and rejects floats and non-string object keys. SHA-256 covers canonical JSON of an envelope containing hash_version and payload. The fixed vector for {"a":1,"z":"é"} passes. Bill events store canonical JSON payload text plus the hash_version identifier; they have no previous hash or row hash and are not hash-chained. |
| 5. Discount approval revalidation | NOT PROVEN for all requested cases | app/services/billing_service.py, set_discount, _revalidate_discount_for_subtotal, add_item, update_item_quantity, remove_item and set_role_discount_limit; tests/test_billing_services.py::test_approved_percentage_remains_valid_after_item_addition, test_discount_cannot_exceed_subtotal_and_is_revalidated_after_quantity_change, test_setting_changes_cannot_invalidate_active_bills, and test_discount_role_limits_fixed_normalization_and_higher_role_pin. | The shared revalidation path recalculates the discount, prevents discount-over-subtotal, checks the original actor and validates the saved approver's active status and current role. An approved percentage remains approved after an item addition in a direct test. Quantity-change and policy-reduction tests exercise invalidation/rollback on bills without a recorded higher-role approval. Removing an item invokes the shared subtotal revalidation in source, but there is no discount-after-removal test. set_discount records approver_user_id and approved_at after successful PIN verification; the PIN test asserts the approver ID and approved_at == NOW, and the item-add test asserts the approver identity remains. Revalidation retains a still-sufficient approver or clears both fields if approval is no longer needed. Approval revalidation after removal and policy changes on already-approved discounts are not directly proven by tests. No source defect was confirmed for these paths; focused regression tests are recommended before sign-off. |
| 6. Migration lineage | PASS | migrations/versions/a37d9c6e1b50_stage_7a_business_day_and_shifts.py; migrations/versions/d4f8b12c6a90_stage_7a1_day_and_shift_corrections.py; migrations/versions/f7a21c4d9e80_stage_7b_draft_billing.py. | Explicit revision links are b7a5c102d649 → a37d9c6e1b50 → d4f8b12c6a90 → f7a21c4d9e80. The Stage 7A.1 revision is the direct parent of Stage 7B. The Stage 7B migration is additive; no previously applied migration was changed. |
| 7. SRS v1.2 traceability | PASS | docs/SRS_v1.2_requirements_checklist.md; docs/SRS_v1.2_phase1_scope_addendum.md. | The checklist file exists and preserves the Owner-provided eight items verbatim. The addendum now maps each item and identifies deferred stages. Item 8 requires 7B.1 Owner-only held-bill repricing with reason, audit and bill event, leaving catalog and price history unchanged; this is not implemented. The approved 7B.1 requirement to block shift/day close while any draft or held bill exists is also not implemented: day close checks open shifts and held bills only, and shift close has no bill check. Both gaps are recorded in docs/TRACKED_ISSUES.md. |

### Verification tests

No tests were added in this verification-only pass. The confirmed policy-reason gap is
recorded as a required fix with focused tests; no failing test was inserted into the
existing suite. Existing tests do not directly
cover successful discount-policy audit atomicity, create-event failure injection,
discount revalidation after removal, or zero-subtotal percentage discounts. The service
source establishes the create-event transaction and removal revalidation paths; the
remaining points are coverage gaps or a policy question.

Fresh focused test run: pytest tests/test_billing_services.py
tests/test_stage7b_migration.py tests/test_permissions_service.py -q — 18 passed in
34.91s. Alembic source head check: f7a21c4d9e80 (head). Ruff was not rerun because this
verification changed documentation only; the implementation run recorded All checks
passed.

## Historical changed files

- **Models and migration:** `app/models/bill.py`, `app/models/__init__.py`,
  `migrations/versions/f7a21c4d9e80_stage_7b_draft_billing.py`.
- **Services and repositories:** `app/services/billing_service.py`,
  `app/services/billing_errors.py`, `app/repositories/billing_repository.py`,
  `app/repositories/business_day_repository.py`, `app/services/business_day_service.py`,
  `app/core/canonical_hash.py`, `app/schemas/billing.py`.
- **Tests:** `tests/test_billing_services.py`, `tests/test_stage7b_migration.py`, and
  `tests/test_stage7a_migration.py` (older 7A checks now pin the intended 7A.1 revision
  instead of the moving `head` alias).
- **Documentation:** `README.md`, `docs/decisions.md`,
  `docs/SRS_v1.2_requirements_checklist.md`,
  `docs/SRS_v1.2_phase1_scope_addendum.md`, `docs/STAGE7_DATABASE_IMPACT_REVIEW.md`,
  `docs/STAGE7A_IMPLEMENTATION_REPORT.md`,
  `docs/STAGE7A_1_IMPLEMENTATION_REPORT.md`, and `docs/TRACKED_ISSUES.md`.

## Final 7B.1 corrections and verification

Verification date: 30 November 2026 (client time). Stage 8 was not started.

| Check | Final result | Implementation and test evidence |
|---|---|---|
| Discount policy administration | **PASS** | `billing_service.set_role_discount_limit()` requires a reason, enforces Owner role/permission and writes the audit record in the same transaction as the policy update. `test_discount_policy_change_requires_reason_and_audits_atomically` and parametrized `test_non_owner_cannot_change_discount_policy` cover it. |
| Fixed discount normalization | **PASS** | Fixed input remains integer paise. `_effective_basis_points()` computes `Decimal(discount_paise) * 10000 / subtotal_paise` for role-limit validation; it does not round or persist a normalized percentage column. Percentage amounts round half-up to paise. `test_discount_role_limits_fixed_normalization_and_higher_role_pin`, `test_approved_fixed_discount_is_revalidated_after_subtotal_reduction`, and `test_percentage_discount_is_rejected_when_subtotal_is_zero` cover normalization, revalidation and zero subtotal. |
| Bill creation event | **PASS** | `create_bill()` appends one `bill_created` event in the same `BEGIN IMMEDIATE` transaction as the bill and initial items. A same-request UUID retry returns before a second event. `test_creation_idempotency_snapshots_item_updates_and_removal` checks retry behavior; `test_initial_item_event_failure_rolls_back_bill_creation` injects event failure and proves rollback. |
| Canonical serialization | **PASS** | `app/core/canonical_hash.py::canonical_json()` uses sorted keys, compact JSON, UTF-8 with `ensure_ascii=False`, normalizes supported UTC datetimes and rejects floats/non-string keys. Billing uses it for request fingerprints and bill-event payloads with `canonical-json-v1`. `test_canonical_hash_has_fixed_vector_and_rejects_floats` passes. Events store canonical payload JSON plus `hash_version`; they are append-only and **not hash-chained**. |
| Approval revalidation | **PASS** | `add_item()`, `remove_item()`, `update_item_quantity()` and `set_role_discount_limit()` revalidate the discount and approval sufficiency. Tests: `test_approved_percentage_remains_valid_after_item_addition`, `test_approved_fixed_discount_is_revalidated_after_subtotal_reduction`, `test_discount_cannot_exceed_subtotal_and_is_revalidated_after_quantity_change`, `test_approved_discount_remains_valid_after_policy_change`, and `test_setting_changes_cannot_invalidate_active_bills`. |
| Migration lineage and data safety | **PASS** | Direct chain: `7b4676f7a82e → a91d3f4c6e20 → c84b1e6ad921 → d5e1b4c7a230 → e31c5b7a9d42 → b7a5c102d649 → a37d9c6e1b50 → d4f8b12c6a90 → f7a21c4d9e80 → c52a8d14f7e6`. `c52a8d14f7e6` directly revises `f7a21c4d9e80`; no earlier migration was edited. `test_fresh_stage7b_migration_upgrade_schema_and_downgrade` and `test_populated_stage7b_migration_preserves_prior_data_and_enforces_guards` pass on disposable databases. |
| SRS v1.2 traceability | **PASS** | The exact eight-item checklist is present in `docs/SRS_v1.2_requirements_checklist.md`. The addendum maps the items and identifies deferred requirements. Checklist item 8 is implemented and covered by `test_owner_can_reprice_held_bill_with_append_only_history` and `test_reprice_audit_failure_rolls_back_held_bill`. |

Final full verification: **179 passed, 1 AnyIO/pytest deprecation warning**; `ruff check .`:
**All checks passed**. An optional `ruff format --check .` reports 38 files needing formatting;
no broad repository-wide reformat was applied. See
[`TONIGHTS_COMPLETE_DELIVERY_REPORT.md`](TONIGHTS_COMPLETE_DELIVERY_REPORT.md) for the
overall delivery, launch and backup status.
