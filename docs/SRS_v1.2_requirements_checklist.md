# SRS v1.2 requirements checklist (authoritative)

This checklist is reconciled with the SRS v1.2 addendum and the Stage 8 implementation.
Status means source/schema/test evidence exists; it does not mean the whole application
has passed physical deployment acceptance.

1. `business_days`: persistent, one OPEN date, closed date never reopens without Owner
   reopen flow. **IMPLEMENTED AND AUTOMATED-TESTED** in the simplified model: one active
   day, retained closed history, no day-reopen operation. The Owner reopen flow is not
   implemented; closed dates cannot currently be reopened.
2. Refunds require `shift_id` and an open shift on the current business date; refund cash
   is reconciled in the shift that paid it out. **IMPLEMENTED AND AUTOMATED-TESTED**:
   refunds attach to the active payout shift, require the active business day, and cash
   refunds reduce expected cash for that shift.
3. Invoice financial year = actual invoice timestamp in Asia/Kolkata (1 April to 31 March),
   not `business_date`. Reports for tax use invoice date. **IMPLEMENTED AND
   AUTOMATED-TESTED** for invoice numbering and India-time sales reports. Tax reports
   remain excluded by the Owner-approved no-tax scope.
4. Hash coverage: financial hashes bind canonical content of invoices, items, payments,
   refunds, cancellations, day-closing snapshots and price history. Verification runs at
   day close, startup and before restore; failure alerts Owner. **IMPLEMENTED AND
   AUTOMATED-TESTED** for those record classes; verification also runs before encrypted
   backup. Startup blocks new work and displays an Owner-attention message on failure;
   day close and backup/restore fail rather than accept a broken chain. Local database
   hashes cannot protect against replacement of the entire database.
5. Clean-machine restore: first-run “Restore from backup” authorized by the backup
   encryption key; Owner login comes from the restored DB. **IMPLEMENTED AND
   AUTOMATED-TESTED**; restore writes to a new file and does not overwrite the active or
   existing database. Packaged first-run GUI acceptance is still blocked by Application
   Control policy.
6. Pending cancellation requests block day close. **IMPLEMENTED AND
   AUTOMATED-TESTED** in the service and SQLite migration guard.
7. Shift adjustments: creator and approver must differ; Owner cannot approve own
   adjustment. **DEFERRED / NOT IMPLEMENTED**; shift adjustments are outside the approved
   simplified Stage 7A scope and remain an operational limitation.
8. Held bills keep price snapshots; only Owner may explicitly reprice, with reason and
   audit; catalog prices and price history unchanged. **IMPLEMENTED AND
   AUTOMATED-TESTED** in Stage 7B.1.

The current release uses `calculation_version = "v1_no_tax"`; receipts are visibly
labelled `SALES RECEIPT — NOT A TAX INVOICE`. GST and statutory invoice requirements are
out of scope. See [the phase scope addendum](SRS_v1.2_phase1_scope_addendum.md) and
[current release acceptance report](FINAL_RELEASE_ACCEPTANCE_REPORT.md).
