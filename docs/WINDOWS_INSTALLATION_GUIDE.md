# Windows & ThinkPad installation guide

## Requirements

- **OS:** 64-bit Windows 10 version **22H2** with active Extended Security Updates (ESU) coverage, or 64-bit Windows 11 on hardware meeting Microsoft's processor requirements (the pinned Qt 6.12 runtime supports Windows 10 1809+ x64 and Windows 11 x64; Qt 6.12 is the final Qt release supporting Windows 10).
- **Hardware note:** Do not install Windows 11 on an Intel Core i5-4300U ThinkPad by bypassing Microsoft hardware requirements. Verify actual Windows 10 22H2 ESU coverage with your administrator.
- **Account & permissions:** Administrator approval for installation into Program Files (and compliant signing/Application Control approval), plus standard write access to `%LOCALAPPDATA%\ThonmarabuPOS\`.
- **No external runtime or printer needed:** Python, VS Code, Git, terminal tools, internet access, and physical printers are **not** required after installation. Physical printing is deferred; receipts are generated and previewed on screen.

References: [Windows 10 lifecycle](https://learn.microsoft.com/en-us/windows/release-health/release-information), [Microsoft Windows 10 ESU](https://learn.microsoft.com/en-us/windows/whats-new/enable-extended-security-updates), [Qt 6.12 for Windows](https://doc.qt.io/qt-6.12/windows.html).

## Pre-install verification & Application Control

1. Copy `ThonmarabuPOS_Setup.exe` (or the verified `ThonmarabuPOS` bundle if deploying via approved package) to the target ThinkPad.
2. Verify the installer SHA-256 hash in PowerShell before running:
   ```powershell
   Get-FileHash .\ThonmarabuPOS_Setup.exe -Algorithm SHA256
   ```
   Expected SHA-256 for this build: `16FA8BB1C260AEA6CA068E67C2BDCE597EE13CDB85658A82DA3AC4124B422CF3` (`45,220,408` bytes).
3. **Administrator / Code Integrity approval:** This build's executables are currently **NotSigned**. If Windows Defender Application Control (WDAC) / Code Integrity enforces publisher or Enterprise signing level, the IT/security administrator must first either:
   - Sign `ThonmarabuPOS.exe`, bundled `.dll`/`.pyd` files, and `ThonmarabuPOS_Setup.exe` (including its extracted setup loader via Inno Setup `SignTool`) with a policy-trusted certificate, **or**
   - Approve an administrator rule covering the application bundle and installer/loader without weakening or disabling the policy.

## Installation steps on the ThinkPad

1. Run the authorized `ThonmarabuPOS_Setup.exe` as administrator.
2. Accept the default install folder (`Program Files\ThonmarabuPOS`).
3. Leave **Create a desktop shortcut** checked (enabled by default) and complete the wizard.
4. Confirm both the **Desktop shortcut (`THONMARABU POS`)** and **Start Menu (`THONMARABU POS`)** launch the application without Python or terminal windows.

## First launch & Owner setup

1. Double-click **THONMARABU POS** on the desktop or Start Menu.
2. Choose **Start with a fresh database** for a new shop setup (or **Restore encrypted backup** to load an existing `.tmbak` file into a new database).
3. Create the initial **Owner** account (no default credentials exist), copy the one-time **recovery key** to secure offline storage outside the ThinkPad, and confirm the key when prompted.
4. Sign in, change the temporary password if prompted, and create a second active **Owner** account plus **In-charge** and **Cashier** accounts in **Staff**.

All business data is stored outside Program Files under `%LOCALAPPDATA%\ThonmarabuPOS\`:
- `data\thonmarabu.db` — live SQLite database
- `backups\` — AES-GCM encrypted `.tmbak` backups
- `config\` — local preferences (`printer_settings.json`, `selected_database_path.txt`)
- `logs\` — rotating application logs (`app.log`)

## Database safety, upgrades, and uninstall

- **No silent auto-migration:** Existing unversioned or unsupported databases are never overwritten or auto-migrated. Startup explains the state and preserves the original file untouched.
- **Upgrades:** Create and verify an encrypted backup first. Install the newer `ThonmarabuPOS_Setup.exe` over the existing Program Files folder. `%LOCALAPPDATA%\ThonmarabuPOS\` is untouched.
- **Uninstall:** Uninstalling from Windows Settings removes only Program Files and shortcuts; `%LOCALAPPDATA%\ThonmarabuPOS\` is preserved.

See [`THINKPAD_DEPLOYMENT_CHECKLIST.md`](THINKPAD_DEPLOYMENT_CHECKLIST.md), [`WINDOWS_COMPATIBILITY.md`](WINDOWS_COMPATIBILITY.md), [`WINDOWS_BUILD.md`](WINDOWS_BUILD.md), and [`FINAL_RELEASE_ACCEPTANCE_REPORT.md`](FINAL_RELEASE_ACCEPTANCE_REPORT.md).
