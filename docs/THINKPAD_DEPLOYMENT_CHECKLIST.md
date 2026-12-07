# ThinkPad deployment checklist

Use this checklist on the actual ThinkPad before loading shop data.

## Operating system and install

- [ ] Record the exact Windows edition, version, build and architecture. The pinned Qt
  6.12 runtime supports 64-bit Windows 10 1809+ and Windows 11.
- [ ] If this is Windows 10, confirm it is 22H2 and actively enrolled in a valid ESU
  program. General support ended on 14 October 2025. ESU requires Windows 10 22H2 and
  enrollment; verify the device's actual status with its administrator.
- [ ] Do not install Windows 11 on this i5-4300U ThinkPad by bypassing hardware
  requirements. Check the exact processor and PC against Microsoft's supported list.
- [ ] Use a release signed/approved by the organization's Application Control policy.
  The unsigned setup was blocked on the build host; do not bypass or weaken the policy.
  Keep application files in Program Files and leave the database in the user profile.
- [ ] Confirm the current policy permits the approved POS signer and required application files.
- [ ] Check that `%LOCALAPPDATA%\ThonmarabuPOS\` has sufficient free space and is
  writable by the POS user.

References: [Qt 6.12 Windows support](https://doc.qt.io/qt-6.12/windows.html),
[Microsoft Windows 10 ESU requirements](https://learn.microsoft.com/en-us/windows/whats-new/extended-security-updates),
[Microsoft Windows 10 lifecycle](https://learn.microsoft.com/en-us/windows/release-health/release-information),
[Microsoft supported Intel processors for Windows 11](https://learn.microsoft.com/en-us/windows-hardware/design/minimum/supported/windows-11-supported-intel-processors).

## Display and cashier workflow

- [ ] Record the display resolution, Windows scaling percentage and usable work area.
- [ ] Confirm the usable logical work area is at least 1180×700 for this build. The UI
  test captures 1366×768, 1600×900 and 1920×1080 logical sizes; they are not physical
  DPI/scaling acceptance tests.
- [ ] If using 125%, 150% or 200% scaling, test the actual device and every screen/dialog.
  Do not deploy if essential controls are clipped or inaccessible. A 1366×768 display at
  125–200% does not meet the current minimum geometry target.
- [ ] Check touch targets, text contrast, focus order, and long product names.
- [ ] Complete a practice counter and takeaway sale with discount, split payment,
  cash change and a receipt preview.
- [ ] Verify refund, void request/approval, report totals and CSV export against the
  practice transactions.
- [ ] Check restart persistence with a held bill and an open shift, then close the shift
  and business day and compare cash figures.

## Receipt printing

Physical printing is deferred for this release. No printer, driver, test page or cash
drawer is required. Confirm the on-screen draft and sales receipt previews are readable;
the product labels remain `DRAFT — NOT A TAX INVOICE` and
`SALES RECEIPT — NOT A TAX INVOICE`. Revisit physical printer setup only with a future
release that explicitly restores printing support.

## Data safety and recovery

- [ ] Create an encrypted backup and store its key separately.
- [ ] Restore to a new disposable database and verify the Owner can log in.
- [ ] Confirm a bad key or existing destination is rejected without replacing data.
- [ ] Confirm an unversioned database remains untouched and the app explains the choice.
- [ ] Before each software upgrade, close POS, create an encrypted backup, and test
  using a disposable copy first.
- [ ] Verify uninstall preserves the entire `%LOCALAPPDATA%\ThonmarabuPOS\` folder.

The installer and uninstall checks must use a disposable profile before this step is
accepted. The current host blocked the unsigned install loader, so this remains pending.

## Approval record

- [ ] Owner signs off on this device, OS, display, backup restore,
  and a complete practice shift before shop operation.
