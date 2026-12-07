# Windows deployment and thermal printing release report

> This document is the printer/packaging implementation checkpoint and predates Stage 8
> sales, payments and refund work. For current package artifacts, full-suite results,
> and the complete release acceptance classification, see
> [FINAL_RELEASE_ACCEPTANCE_REPORT.md](FINAL_RELEASE_ACCEPTANCE_REPORT.md).

## Acceptance status

**Release is not accepted for the ThinkPad yet.** The Windows onedir package and
Inno Setup installer compile successfully, but the active Windows Application Control
policy blocks the installer’s extracted loader. Installation, upgrade and uninstall
therefore remain unverified. The target ThinkPad and PeriPeri printer were not available.

The installer is
`dist\installer\ThonmarabuPOS_Setup.exe` (45,261,889 bytes, SHA-256
`CC3A619DCB1430540EC3C9DD71BE33FF6F6DC3807EFDE56A91213A881FCFE0C0`). The standalone
application is `dist\ThonmarabuPOS\ThonmarabuPOS.exe` (9,015,111 bytes, file version
0.1.0.0, SHA-256 `493E5BD7273B5E9010D378FEADA468A0042AEEC43A8F6E8FD29C1C9A9CC760E4`).
Both files are currently **unsigned**.

## Existing and completed printer functionality

- Windows printer queues can be selected in Settings, with an 80 mm default and a
  58 mm option. Settings persist per user under `%LOCALAPPDATA%`.
- Draft receipts and the test receipt render English text only. Product names use the
  English snapshot; long item names wrap. The 80 mm layout uses a 70 mm content width
  and a 5 mm raster border on each side. The test page also uses the safe content width.
- The receipt preview appears before printing. It retains the prominent
  `DRAFT — NOT A TAX INVOICE` notice and prints snapshot names, quantities, prices,
  subtotal, discount, total, cashier and IST timestamp.
- Printing uses Qt PrintSupport and raster pages submitted to an installed Windows
  queue. The POS sends no generic ESC/POS commands, cutter pulses or cash-drawer
  commands. Paper form, darkness and automatic cutting are controlled by the installed
  vendor driver when that driver exposes those options.
- The service records each print attempt and audit entry before queue submission. A
  failure leaves bill data unchanged. Repeat attempts now require an explicit service
  confirmation and the UI asks before printing a possible duplicate; a deliberate
  repeat is marked `REPRINT`.
- Queue absence and driver error/aborted states produce actionable messages. Paper-out
  sensors are driver-dependent and cannot be reliably inferred by this software.
  Queue acceptance does not prove that paper came out.

## Build and package verification

- Inno Setup 6.7.3 is installed per user and was used to compile the setup executable.
- The PyInstaller onedir build succeeded on this Windows 11 host using Python 3.12.9
  and PyInstaller 6.22.3. The build script now uses a constrained PATH so host
  application DLL folders are not pulled into the POS package.
- Bundle checks passed for the Windows `qwindows.dll` platform plugin,
  `QtPrintSupport.pyd`, `Qt6PrintSupport.dll`, the icon, `alembic.ini`, and all 11
  Alembic revisions. No `ucrtbase.dll` from the Codex host runtime was bundled.
- The frozen smoke script prepared a new disposable database, applied the full
  migration chain through `8ef0c1a9b2d3`, launched the frozen process with no Python
  directory on PATH, and observed it running for 20 seconds. This was a headless
  startup smoke test against a prepared current-head database; it did **not** verify
  the visible first-run, login, bill, hold/resume, restart or backup/restore flows in
  the frozen UI.
- Installer compilation succeeded. Install testing then returned exit code 1. The
  Code Integrity log recorded event 3033 and blocking event 3077 at 13:39 on
  2026-12-02: a local Code Integrity policy rejected the temporary
  `ThonmarabuPOS_Setup.tmp` extracted by the unsigned installer because it did not meet
  the Enterprise signing level. A prior event 3077 also recorded a block on loading
  the unsigned application executable.
- The correct next step is for the organization’s policy administrator to approve a
  compliant signing identity or publisher/hash allow rule for the application,
  installer and its extracted loader. A regular Authenticode signature may not satisfy
  this Enterprise signing policy. No security setting was changed or bypassed.
- Because the loader was blocked, install, version upgrade, uninstall and runtime
  preservation of user data could not be tested. By design, the installer places
  program files in its application directory while POS data lives separately under
  `%LOCALAPPDATA%\ThonmarabuPOS`; the script contains no uninstall rule that deletes
  that data. This separation is a code review result, not a completed uninstall test.

## Automated test results

- Full pytest: **204 passed in 106.85 seconds**.
- Printer tests: **11 passed in 4.02 seconds**.
- Ruff: **All checks passed**.
- Tests cover isolated-database migrations, first-run/service behavior, billing,
  backup/restore services, printer settings and queue discovery, receipt wrapping and
  raster sizing, print failure behavior, audit/reprint tracking, and explicit reprint
  confirmation. They ran under the development Python environment; they do not replace
  packaged GUI acceptance.
- The release build sync uses `--no-dev`, which removed pytest and Ruff from the local
  `.venv` after those checks. An offline restore attempt could not find the locked
  development wheels in cache. Before continuing development, restore the `dev` extra
  with `uv sync --frozen --extra dev --group release` in an environment with the locked
  wheels available.

## Windows policy, target OS and hardware boundary

- This host reports Windows 11 build 26300. The ThinkPad itself was not available, so
  its Windows edition/version/build, ESU enrollment, graphics driver, screen resolution
  and scaling cannot be verified here.
- The pinned Qt 6.12 runtime supports 64-bit Windows 10 version 1809 or later and
  Windows 11; Qt 6.12 is the last Qt release supporting Windows 10. Windows 10 general
  support ended on 14 October 2025. Check that the actual Windows 10 22H2 installation
  is enrolled in a currently valid ESU program before business use. Microsoft lists
  Windows 10 22H2 as an ESU prerequisite. [Microsoft ESU requirements](https://learn.microsoft.com/en-us/windows/whats-new/extended-security-updates)
- The Intel Core i5-4300U is not listed in Microsoft's current supported Windows 11
  Intel processor list. Do not install Windows 11 on the target by bypassing its
  requirements; confirm the exact PC against Microsoft's supported list or use an
  appropriately supported OS/device. [Supported Intel processors](https://learn.microsoft.com/en-us/windows-hardware/design/minimum/supported/windows-11-supported-intel-processors)
- Qt's supported Windows configurations: [Qt 6.12 Windows support](https://doc.qt.io/qt-6.12/windows.html).
- Automated UI tests captured 1366×768 and 1920×1080 layouts and checked key text
  contrast. The actual ThinkPad at 1366×768 and 100%/125% Windows scaling was not
  tested.
- No physical PeriPeri 80 mm printer was available. Driver installation, USB
  enumeration, printable area, paper feed, darkness, cutter, paper-out reporting,
  disconnection behavior and physical output remain unverified. The local virtual
  printer is not evidence of hardware compatibility.

## Files changed for this delivery

- Printer rendering and settings: `app/printing/receipt.py`,
  `app/printing/windows_printer.py`, `app/printing/printer_settings.py`.
- Reprint guard and prompt: `app/services/receipt_service.py`, `app/ui/pages.py`.
- Printer tests: `tests/test_receipt_printing.py`.
- Windows packaging: `packaging/build_windows.ps1`,
  `packaging/build_installer.ps1`, `packaging/thonmarabu_pos.iss`.
- Guidance: `README.md`, `docs/PRINTER_SETUP_GUIDE.md`,
  `docs/THINKPAD_DEPLOYMENT_CHECKLIST.md`, `docs/TRACKED_ISSUES.md`, and this report.

## Commands for a repeatable Windows build

Run from the project root in an authorized Windows build environment:

```powershell
.\packaging\build_windows.ps1
.\packaging\build_installer.ps1 -AppVersion 0.1.0
```

The first command syncs the locked release dependencies and verifies the standalone
bundle. The second compiles `dist\installer\ThonmarabuPOS_Setup.exe`. The current
unsigned installer must not be distributed to a device whose policy rejects it.

## Clean ThinkPad deployment checklist

1. Record the ThinkPad's exact Windows edition, version and build. Confirm Windows 10
   22H2 is enrolled in valid ESU, or use an OS and device configuration supported by
   Microsoft and Qt. Do not bypass Windows 11 hardware requirements.
2. Have the organization's policy administrator approve the release signing identity
   or allow rule for both the POS executable and installer loader. Confirm the policy
   permits the printer driver. Keep policy enforcement enabled.
3. Use a signed, reviewed installer. Install to Program Files. Do not copy shop data
   into the installation directory.
4. Install the PeriPeri vendor's signed 64-bit Windows 10 driver, connect USB, print a
   Windows test page, set an 80 mm roll, and enable the automatic cutter in driver
   preferences if supported. No cash drawer setup is needed.
5. Select the installed queue in POS Settings, send a POS test receipt, and verify
   English text, width, wrapping, darkness, feed and cutter on paper. Test offline and
   paper-out behavior on the actual device.
6. Initialize the POS database at the intended per-user path. Create the Owner using
   first-run setup, save the recovery key offline, and create a second Owner.
7. Practice login, a bill, hold/resume, restart persistence, encrypted backup and
   restore to a separate disposable file. Verify the restored Owner login.
8. Test the actual display at 1366×768 and 100%/125% scaling, then verify upgrade and
   uninstall preserve `%LOCALAPPDATA%\ThonmarabuPOS`.

Invoice finalization, invoice numbering, payments, GST/tax, refunds, cancellations,
PDF/receipt printing of final invoices, and inventory remain outside this draft build.
