# Receipt printing status

## This release

Physical printer integration is intentionally deferred. You do not need a thermal
printer, USB cable, Windows printer driver, ESC/POS library, or cash drawer to install or
operate this release.

The POS continues to generate draft and completed-sale receipt content and display it
on screen using **Preview draft receipt** or **Preview sales receipt**. Drafts retain the
`DRAFT — NOT A TAX INVOICE` disclaimer. Completed receipts retain the
`SALES RECEIPT — NOT A TAX INVOICE` label. Previewing does not submit a Windows print job
or create a print/reprint attempt. Existing receipt records, historical print records,
printer settings and isolated printer implementation code have not been deleted.

The Settings screen explains that physical printing is for a future release. Do not
install a printer driver or look for printer selection/test-print actions in this build.

## After printer support is released

When a future release explicitly enables printing, use its release-specific guide to
install the vendor's signed Windows x64 driver, configure the 80 mm roll, select the
installed queue, check the preview, and print a test receipt. Driver/cutter behavior and
physical paper output must be verified on the purchased printer. This document does not
claim compatibility with the PeriPeri 80 mm printer or any other physical printer.

## Release verification boundary

Automated tests cover receipt content generation and on-screen preview behavior. The
application's fresh import path is tested to ensure `PySide6.QtPrintSupport` and
`app.printing.windows_printer` are not imported. The build script checks that the
PrintSupport runtime files are absent. No physical printing test is applicable to this
release, and no hardware compatibility claim is made.
