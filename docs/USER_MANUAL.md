# THONMARABU POS operator guide

This guide covers the current Windows POS workflows. The POS stores prices and amounts
in rupees and paise, works offline, and does not calculate GST. Its sales receipts are
not statutory tax invoices.

## First start and Owner setup

1. Start **THONMARABU POS** from the Windows Start menu.
2. For a new installation, choose **Start with a fresh database**. For a replacement
   computer, choose **Restore encrypted backup**, select the `.tmbak` file, enter its
   key, and choose a new database file. Restore does not overwrite an existing database.
3. On a fresh database, create the Owner user and a 4- to 6-digit numeric login
   password (`0-9`). Write down the one-time recovery key and keep it somewhere separate
   from the POS computer. Confirm that the key was saved when prompted.
4. Before relying on the installation, create a second active Owner account. If one
   Owner account or its credentials become unavailable, the other Owner can manage staff
   and recover the installation.
5. Sign in. Change the first-login password if prompted. Set an approval PIN when
   required for discount approvals.

The database and backups are stored under `%LOCALAPPDATA%\ThonmarabuPOS`. Never move the
live database while the POS is open.

## Prepare the menu

An Owner creates categories and dishes in **Dish book**. Use the search box, category
filter and availability/state filter to find dishes quickly. Set the dish name, category,
selling price and availability. Dish codes are generated and cannot be changed. A price
change requires a reason and creates a price history record. Deactivate a category or
dish to hide it from normal selection; do not try to delete historical menu records.

The POS retains each bill's dish code, name and selling-price snapshot. If a dish becomes
unavailable while already on a draft, the line remains visible and is flagged; remove it
before completing the sale.

## Open a business day and shift

1. The Owner opens the business day from **Overview** or **Shifts**. Only one business
   day may be open.
2. Each cashier signs in and selects **Open my shift**. Enter the opening cash amount in
   rupees and paise. A cashier can have only one open shift.
3. A sale can be created only while the cashier's shift and business day are open.
4. At shift close, count the cash and enter the actual amount. The POS compares it with
   opening cash plus recorded cash sales minus cash refunds paid from this shift. Explain
   any difference. An Owner/In-charge closing another user's shift must enter a reason.

The business day cannot close until open shifts and active bills are resolved. Pending
void requests also block day close. Closed business days and shifts remain in history and
cannot be reopened in this build.

## Create and complete a sale

1. Open **Point of sale** and choose **New counter** or **New takeaway**.
2. Find a dish by typing its code/name or selecting its category, then add it to the
   current bill. Use the quantity controls to update the line. The default maximum is
   99 items on one line.
3. To discount, select **Discount**, enter a reason and apply an allowed percentage or
   fixed amount. If approval is required, an authorized higher-role user enters their
   approval PIN. The discount is checked again if the bill contents change.
4. Select **Hold bill** to pause work. Resume it from **Held bills**. Cross-cashier access
   needs the right permission and a reason. An Owner may explicitly reprice a held line;
   this does not change the menu price history.
5. Remove a line before completion if a dish is unavailable. Use **Discard draft** when
   the order will not be sold; discarding keeps its history.
6. To take payment, choose **Complete sale**. Review the total and enter one or more cash,
   UPI or card payments so the applied amounts exactly equal the final total. For cash,
   enter the tendered amount; the POS calculates change. UPI/card payments require manual
   confirmation by the operator and are not checked against a payment provider.
7. Confirm the sale. Its sales reference and receipt token are allocated only when the
   entire finalization transaction succeeds. A completed sale cannot be edited. A retry
   of the same finalization request returns the same sale.

Prices are final customer-facing prices. The total is subtotal minus authorized discount.
There is no GST, tax, HSN/SAC or tax-inclusive/exclusive calculation. Completed output is
labelled `SALES RECEIPT — NOT A TAX INVOICE`.

## Sales history, refunds and void requests

Open **Sales history** to search finalized transactions by receipt number, token, cashier,
payment method or reference, and inspect the full bill breakdown (items, payments, refunds
and void history).

From **Sales history** or **Reports**, select a completed sale:

- **Record refund** records a partial/full payout with a reason and payment method. It is
  assigned to the current open shift on the active business day.
- **Request void** submits a reasoned cancellation request. An authorized Owner/In-charge
  reviews it in **Reports → Refunds & Voids** via **Approve / reject void**. Approval
  records a full reversal against the approver's open shift; the original sale remains in
  history.

Refund and void operations are permanent records. Review the selected reference and
amount before confirming. They do not trigger actual bank, UPI or card-terminal actions.

## Reports, audit logs and receipt previews

Open **Reports**, set the date range and select **Refresh report**. Report dates follow the
invoice timestamp in India time. The summary separates gross subtotal, discounts,
completed sales after discount, refunds, payment methods and voids, with tabs for
**Sales & Items**, **Cashier & Shifts**, and **Refunds & Voids**. **Export CSV** saves
the displayed report data to a file you choose.

Authorized Owners and In-charge users can open **Audit logs** to filter user, catalog,
shift, billing, refund, void and backup events and verify both the audit and financial
integrity chains.

Use **Preview draft receipt** for a draft, or select a completed sale and choose
**Preview sales receipt**. This release shows an English receipt preview on screen. It
does not send jobs to Windows or require a printer connection/driver. Physical receipt
printing is planned for a future release. Existing receipt data and print-history records
are retained; previews do not create physical-print or reprint records.

## Settings, backup and restore

In **Settings**, Owners can configure role discount limits, line quantity limits, approval
PINs, restaurant name/subtitle/address/contact for receipt previews, inspect active
database/storage information, and run **Verify integrity chains**.

To back up data, choose **Create encrypted backup**. Enter and confirm a strong key,
then copy the `.tmbak` file to separate protected storage. Keep the key separately; the
POS cannot recover it. Use **Verify backup file** to test a `.tmbak` file without
restoring it. The backup requires the current schema and a valid financial integrity chain.

Practice restoring to a new disposable file before depending on a backup. Restore uses
the Owner account contained in that backup. Do not restore over an existing or active
database. See [the backup and restore guide](BACKUP_AND_RESTORE_GUIDE.md).

## Roles and sensitive actions

- **Owner:** creates staff and menu entries, changes prices and discount policies, opens
  business days, manages settings and approves protected actions.
- **In-charge:** can perform assigned availability, report, refund and approval duties;
  cannot change Owner-only catalog or policy settings.
- **Cashier:** opens a personal shift, creates and manages assigned bills, takes manual
  payment confirmations, prints receipts and views permitted shift information.

The service layer checks permissions even when a screen or action is hidden. Privileged
overrides require a reason and are recorded in the audit history.

## Before live counter use

Complete the administrator-approved Windows Application Control signing/allowlisting
step, a real installation and upgrade check, and the target ThinkPad's Windows/ESU/display
checks. Physical printing is deferred and is not required for this release. Review outstanding limitations in the
[release acceptance report](FINAL_RELEASE_ACCEPTANCE_REPORT.md). Do not use this POS as a
GST-compliant invoicing system.
