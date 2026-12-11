# Windows compatibility and hardware matrix

This release is an x64 PyInstaller desktop bundle built with Python 3.12 and PySide6 /
Qt 6.12.0. It is a Windows desktop application, not a universal promise for every PC.
Release acceptance is still blocked by Windows Application Control and by the missing
target ThinkPad test.

## Operating systems

| Environment | Qt/runtime status | Deployment status |
|---|---|---|
| Windows 11 x64 on hardware meeting Microsoft's requirements | Qt 6.12 lists it as supported | Intended target; installation still needs an approved/signed package and a real acceptance test. |
| Windows 10 x64, version 22H2 with active applicable ESU coverage | Qt 6.12 supports Windows 10 1809+ x64; Qt 6.12 is its last Windows 10-supporting release | Conditional target only while Microsoft security updates are confirmed active for the exact edition/device. |
| Windows 10 without active security-update coverage | Qt may run on supported technical versions | Not approved for shop deployment with business data. Windows 10 general support ended 14 October 2025. |
| Windows 10 earlier than 1809, 32-bit Windows, ARM Windows | Outside this package's verified target | Unsupported. |

Qt's runtime support table is at [Qt 6.12 for Windows](https://doc.qt.io/qt-6.12/windows.html).
Microsoft's current [commercial Windows 10 ESU instructions](https://learn.microsoft.com/en-us/windows/whats-new/enable-extended-security-updates)
apply to Windows 10 22H2 and specify prerequisite updates and licensing. Ask the device
administrator to verify actual enrollment and current coverage. Do not infer ESU from
the Windows version alone. Do not bypass Windows 11 hardware requirements.

## Hardware target

| Component | Target | Verification |
|---|---|---|
| Architecture | 64-bit x86 Windows | Build host only; no ARM bundle. |
| CPU | Modern x64 dual-core or better; no dedicated GPU requirement | Older i5-4300U not benchmarked. Windows 11 support is determined by Microsoft's current device/processor requirements. |
| Memory | 4 GB minimum target where practical; 8 GB recommended | Not benchmarked on a low-memory target. |
| Storage | SSD preferred; allow space for application, SQLite database, logs and encrypted backups | No target-device disk/performance test. |
| Graphics | Integrated graphics expected to work; no GPU-heavy rendering required | No old Intel HD Graphics device test. |
| Connectivity | No internet required for core POS workflows after installation | Offline application tests exist; installer/signature and target-device acceptance remain pending. |
| Printer | Not required for this release | Receipt preview is on screen; physical printing is deferred. |

These are target requirements, not claims of physical verification. The actual ThinkPad's
exact Windows edition/build, ESU status, CPU, RAM, SSD, graphics driver and performance
must be recorded before deployment. An i5-4300U ThinkPad must not receive Windows 11
through a hardware-requirement bypass.

## Display, scaling and input

The UI smoke test resizes all ten main pages and captures them at **1366×768, 1600×900,
and 1920×1080 logical window coordinates**, and also verifies smaller scaled geometries
(**910×485** and **1092×582** on `MainWindow`; **683×364** on `LoginWindow`). It checks
named controls, keyboard navigation, minimum touch-target heights, and color contrast. It
is an offscreen software test, not a physical-display test.

Current `MainWindow` minimum is **640×440 logical pixels** (`LoginWindow` minimum is
**420×340**), with scrollable navigation rail, forms, and draft line lists so smaller
logical work areas under 125%–200% Windows scaling remain reachable:

| Windows scaling on 1366×768 | Approximate logical area | Fits minimum client size |
|---:|---:|---|
| 100% | ~1366×728 | Yes (≥ 640×440) |
| 125% | ~1092×614 | Yes (≥ 640×440) |
| 150% | ~910×512 | Yes (≥ 640×440) |
| 200% | ~683×384 | `LoginWindow` fits (420×340); `MainWindow` 440 px height is tight at 200% |

**100%, 125%, 150%, and 200% physical DPI behavior and touch hardware on the target
ThinkPad have not been verified.** Confirm the actual ThinkPad at its chosen scale and do
not deploy if any essential screen, dialog, or action is clipped.

## Package status

The app uses Qt Widgets and includes Qt's Windows platform plugin. Qt PrintSupport and
the Windows printer backend are intentionally excluded; no USB printer, driver, internet
connection, or cash drawer is required. Program files install separately from
`%LOCALAPPDATA%\ThonmarabuPOS\`, where the database and backups live. Existing
unversioned databases are never automatically migrated.

The build artifacts are unsigned. This host's Application Control policy blocked the
executable/installer loader. Until the policy administrator approves a compatible signer
or allow rule and an authorized install test passes, the package is not accepted for
deployment.
