# SSH Vault

A Windows desktop app that keeps your SSH servers, passwords and private keys in a local encrypted vault and
connects you with one click: in its own terminal, in Windows Terminal or PowerShell, or (optionally) by typing a
one-word command such as `webserver` in any terminal.

Everything stays on your PC. There is no account, no cloud, no telemetry.

- **Servers**: search, environments, tags, colours, favorites, duplicate, bulk edit, import from CSV/TXT/JSON/`~/.ssh/config`.
- **Integrated terminal**: tabs, colours, Unicode, full-screen apps (vim, htop), copy/paste, scrollback, reconnect.
- **File transfers** (SFTP), **port forwarding** (local, remote, SOCKS), **jump hosts**.
- **Tray app**: Quick Connect (Ctrl+Alt+S anywhere), favorites, recent and active sessions; starts at sign-in, locked.
- **Security**: Argon2id + AES-256-GCM vault, auto-lock, host-key verification, tamper-evident activity log,
  encrypted backups, master password change with key rotation. Details in [docs/SECURITY.md](docs/SECURITY.md).
- **Light on resources**: about 2 MB in Task Manager while waiting in the tray (about 29 MB committed), no CPU at rest; the window and
  everything else load on demand. See [docs/PERFORMANCE.md](docs/PERFORMANCE.md).

## Install

Download from the release page (or build it yourself, below):

| File | What it is |
|---|---|
| `SSHVault-Setup-2.3.0.exe` | Per-user installer (no admin rights). Start menu entry, optional startup, optional terminal commands, uninstaller. |
| `SSHVault-2.3.0-portable.zip` | Unzip anywhere and run `SSHVault.exe`. Data is kept in a `data` folder next to it. |
| `SHA256SUMS.txt` | Checksums. Verify with `Get-FileHash <file>`. |

**The installer and executables are not code-signed.** Windows SmartScreen will show "Windows protected your PC" the
first time; choose *More info > Run anyway* only if the checksum matches.

Requirements: Windows 10 or 11 (64-bit). The Windows **OpenSSH Client** is needed only for the optional external
terminal and terminal commands (it is built in; if missing: *Settings > System > Optional features*).

Upgrading from **SSH Manager 0.1**: your vault is copied automatically on first start and you unlock it with the same
master password. See [docs/MIGRATION.md](docs/MIGRATION.md).

## Use

See the [User Guide](docs/USER_GUIDE.md). In short: create a master password, *Add server*, double-click it.

## Build from source

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest tests
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

`build.ps1` produces `dist\SSHVault\` (app folder), the portable ZIP, the installer (only if
[Inno Setup 6](https://jrsoftware.org/isinfo.php) is installed) and `SHA256SUMS.txt`. The GitHub Actions workflow in
`.github/workflows/build.yml` runs the tests and builds all three on every push; tags `v*` create a draft release.

Run from source without building: `.venv\Scripts\pythonw -m sshvault`.

## Documentation

- [User Guide](docs/USER_GUIDE.md)
- [Architecture](docs/ARCHITECTURE.md) · [Security](docs/SECURITY.md)
- [Migration from 0.1](docs/MIGRATION.md)
- [Test results](docs/TEST_RESULTS.md) · [Known limitations](docs/KNOWN_LIMITATIONS.md) · [Changelog](CHANGELOG.md)
