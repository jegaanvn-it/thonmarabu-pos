# ThinkPad deployment and hardware acceptance checklist

Use this checklist on the actual shop ThinkPad before loading live business data.
No item below is marked verified until executed directly on the target ThinkPad.

## 1. Hardware and storage baseline

- [ ] **Processor (Intel Core i5-4300U):** Confirm exact CPU model in System Information (`msinfo32`). Verify responsive UI navigation, bill calculations, receipt preview rendering, and Argon2id login/backup speed (no unacceptable lag).
- [ ] **Memory (8 GB RAM):** Confirm installed/usable RAM (`8 GB`) and verify smooth operation during POS billing, reporting, and encrypted backup/restore with normal background Windows services running.
- [ ] **Storage (SSD):** Confirm SSD health and sufficient free space for Program Files (`~150 MB`), SQLite database (`%LOCALAPPDATA%\ThonmarabuPOS\data\`), logs, and encrypted `.tmbak` backups.
- [ ] **Graphics (Intel integrated graphics):** Confirm Intel HD Graphics driver is installed and stable (no rendering artifacts, blank windows, or Qt widget glitches during page transitions or receipt previews).
- [ ] **Display & Touchscreen (1366×768):** Confirm native `1366×768` resolution and test finger-touch tapping on dish tiles, `+`/`-` quantity buttons, navigation rail, date pickers, dialogs, and scroll areas.

## 2. Operating system, security, and ESU eligibility

- [ ] Record the exact Windows edition, version, build, and architecture (`64-bit` required; Qt 6.12 supports 64-bit Windows 10 1809+ and Windows 11).
- [ ] **Windows 10 22H2 ESU eligibility:** Windows 10 general support ended on 14 October 2025. If running Windows 10, confirm it is version **22H2** and verify active **Extended Security Updates (ESU)** enrollment and current security patches with the device administrator (do not infer ESU from OS version alone).
- [ ] **No Windows 11 bypass:** The Intel Core i5-4300U is not on Microsoft's supported Windows 11 Intel processor list; do not deploy Windows 11 via hardware-requirement bypass.
- [ ] **Application Control / Signing approval:** Confirm the organization's security administrator has approved a compliant code-signing identity (Enterprise signing level if required by WDAC) or explicit allow rule covering `ThonmarabuPOS.exe`, bundled `.dll`/`.pyd` files, `ThonmarabuPOS_Setup.exe`, and Inno Setup's extracted setup loader (`is-*.tmp`). Do not weaken or disable Application Control.
- [ ] Confirm `%LOCALAPPDATA%\ThonmarabuPOS\` is writable by the POS Windows account without admin prompts during daily operation.

References: [Qt 6.12 Windows support](https://doc.qt.io/qt-6.12/windows.html),
[Microsoft Windows 10 ESU requirements](https://learn.microsoft.com/en-us/windows/whats-new/enable-extended-security-updates),
[Microsoft Windows 10 lifecycle](https://learn.microsoft.com/en-us/windows/release-health/release-information),
[Microsoft supported Intel processors for Windows 11](https://learn.microsoft.com/en-us/windows-hardware/design/minimum/supported/windows-11-supported-intel-processors).

## 3. Display scaling and responsiveness

Current `MainWindow` minimum is **640×440** logical pixels (`LoginWindow` minimum is **420×340**) with scrollable navigation, forms, splitters, and draft bill lists. Offscreen tests verified `910×485`, `1092×582`, `1366×768`, `1600×900`, and `1920×1080`, which do not replace on-device DPI testing:

- [ ] Record the active Windows scaling percentage (**100%**, **125%**, **150%**, or **200%**) and usable logical work area above the taskbar.
- [ ] Verify every screen (`Overview`, `Point of sale`, `Held bills`, `Dish book`, `Shifts`, `Sales history`, `Reports`, `Staff`, `Audit logs`, `Settings`) and dialogs (Payment split, Discount, Approval PIN, Receipt preview, Backup/Restore) at the chosen scaling with zero clipped buttons or unreadable text.
- [ ] Confirm touch targets, text contrast, keyboard navigation (`Tab`, `Ctrl+1/2/3`, `Ctrl+F`, `F9`), and long Tamil/English dish names render cleanly.

## 4. Installer, end-to-end cashier workflow, and persistence

Run first using a disposable practice database before shop operation:

- [ ] Verify SHA-256 hashes of `ThonmarabuPOS_Setup.exe` and installed `ThonmarabuPOS.exe` before testing.
- [ ] Run an authorized clean install via `ThonmarabuPOS_Setup.exe`, confirm **Desktop shortcut** and **Start Menu** entry are created, and launch the app from the shortcut.
- [ ] Complete **First launch → Start with a fresh database → Owner setup → Save & confirm recovery key → First-login password change → Create second Owner, In-charge, and Cashier accounts**.
- [ ] Verify **Dish book** (categories, items, search/filter, availability, Owner price change) and **Shifts** (open business day, open shift).
- [ ] Complete **Counter & Takeaway sales** with item edits, discount + higher-role PIN approval, hold/resume, split payment (Cash + UPI/Card), cash change, and **on-screen receipt preview** (`DRAFT — NOT A TAX INVOICE` / `SALES RECEIPT — NOT A TAX INVOICE`).
- [ ] Verify **Sales history** search & bill detail inspection, **Refunds & Voids** (Cashier request → Manager/Owner approve/reject + partial refund), **Reports** (all 3 tabs + CSV export), and **Audit logs** + integrity chain check.
- [ ] Close the app, restart Windows or relaunch from the desktop shortcut, confirm full persistence, then close all shifts and the business day.
- [ ] Create an **encrypted backup** (`.tmbak`), verify it with **Verify backup file**, restore to a new disposable `.db` file, confirm bad key/existing destination rejection, and verify uninstall/upgrade preserves `%LOCALAPPDATA%\ThonmarabuPOS\`.

## 5. Receipt printing status

Physical thermal printing, USB printer drivers, and ESC/POS cutter commands are deferred for this release. No printer hardware is required; verify only that on-screen draft and sales receipt previews are crisp and legible.

## 6. Sign-off

- [ ] Security / IT Administrator approves Application Control signing or allow rule.
- [ ] Owner verifies hardware, Windows/ESU status, scaling, backup restore, and a complete practice shift prior to live counter use.
