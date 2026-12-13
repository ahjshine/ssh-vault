# Changelog

## 2.4.0 — local access controls (2026-12-13)

- Set maximum unlock and integrated session durations. A server or jump host can shorten the global limit.
- Keep selected connections inside SSH Vault. End integrated sessions on lock, from the tray, or through
  `sv lock --disconnect`. This interrupts transfers and closes tunnels. External OpenSSH sessions stay open.
- Export verified, pseudonymised activity as JSON Lines. Full CSV remains available and contains sensitive data.
- **Low severity, launch approval handling.** Stale GUI approvals could fall through to the normal terminal
  policy. Lock now invalidates them. A cancelled handshake cannot restore a disconnected session.
- Upgrade the app and CLI together. Reopen pending launch requests. No schema change. The new restrictions
  and automatic disconnection are off by default. See the [user guide](docs/USER_GUIDE.md#8b-access-controls).

## 2.3.0 — security hardening (2026-12-11)

Internal security audit; see docs/security/AUDIT_REPORT.md. No data migration.

### Security
- **High (SV-01):** a server's username or host could start with `-` and be read by `ssh.exe` as an option
  (`-oProxyCommand=…`), so an imported profile could run a local program. Now refused when saving and when launching.
- **High (SV-02):** folder downloads used file names chosen by the server, so `..\` or `C:\` names could write outside
  the chosen folder. Names are now validated and contained. Downloads ask before replacing existing files, and nesting
  is limited.
- **Medium:**
  - Windows Terminal title `;` injection (SV-03);
  - askpass could give one server's password to another server's prompt (SV-04);
  - markup and bidi spoofing in trust dialogs and server prompts (SV-05). Enter on the first-use trust dialog now
    cancels;
  - forwards that listen on the network now need explicit approval, and imported ones never auto-start (SV-06);
  - 3DES/CBC ciphers and MD5/SHA1-96 MACs disabled in the integrated client (SV-07);
  - pasted text can no longer break out of bracketed paste, and a multi-line paste asks first when unprotected
    (SV-08);
  - `sv` verifies that the pipe belongs to you before sending anything (SV-09).
- **Low:** PowerShell and Command Prompt are started by their full System32 path (SV-12). An unreadable `known_hosts` now blocks connections instead of treating hosts as new (SV-10); the agent
  pipe rejects network clients (SV-11).

### Compatibility
- Servers that offer only CBC/3DES or MD5 need the external terminal.
- Saved servers with an invalid host or username must be edited before external use.

## 2.2.0 — resource use

Measured results and method: [docs/PERFORMANCE.md](docs/PERFORMANCE.md).

### Changed
- Starting in the tray no longer builds the main window or loads the SSH stack (paramiko), the terminal emulator
  (pyte) or the crypto library; each loads on first use. The global hotkey and Windows session-lock handling moved
  to a small hidden native window.
- Pages, and the categories inside Settings, are built the first time they are opened.
- Closing the window to the tray releases it after 10 seconds. With an open terminal or transfer, only that page is
  kept, and sessions stay connected. When the last session ends while the window is hidden, the rest is released
  too. Freed memory is then returned to Windows.
- Terminal scrollback is stored compactly: 5,000 lines use about 2 MB instead of 87 MB per terminal. Output is also
  processed about twice as fast. `ESC[3J` (`clear`) now clears the scrollback.
- Hidden terminals no longer repaint, and the cursor blinks only in the focused terminal.
- Timers no longer poll in the tray:
  - auto-lock is a single timer aimed at the deadline;
  - reachability checks run only while the window is visible;
  - the connection check runs only while connected;
  - the sessions list refreshes only while it is visible.
- SFTP downloads limit read-ahead to 64 requests (about 2 MiB); uploads already streamed.
- Closed connections are released with their last session.
- The single-instance lock is per data folder, so a portable copy runs beside an installed one.

### Fixed
- Starting a download while the remote file list was refreshing could freeze the window. This was present
  since 2.0. The SFTP client used for listing was also used from the UI thread at the same time.

### Added
- `packaging/bench_memory.py` (scenario benchmark), `packaging/measure_idle.py` (idle memory and CPU of any
  program), and `packaging/arch_probes/` (minimal native tray apps for comparison).

## 2.1.0

### Added
- High-security master password change (*Settings > Security > Change master password…*):
  - a new data key is generated and every saved secret is re-encrypted with it (default), so older copies of the
    vault file cannot reveal current secrets with the old password;
  - optional stronger key derivation (Argon2id 256 MiB / 4 passes) for the master password;
  - strength policy with a live meter: at least 12 characters, no common passwords, keyboard/alphabet runs, the app
    or server names, or small variations of the current password;
  - Caps Lock warning, increasing wait after wrong current-password attempts, fields cleared afterwards;
  - one transaction with a self-check before committing; the old ciphertext is pushed out of the SQLite log;
  - optional deletion of older vault copies (snapshots, upgrade backup) that still open with the old password;
  - outstanding terminal tickets and a copied password are cleared; offer to create a new backup.
- The same strength policy applies when creating a new vault.
- Key-derivation parameters read from the vault file are range-checked.
- `sv quit`; the installer and uninstaller close a running SSH Vault instead of failing.

## 2.0.0 — SSH Vault

Complete rewrite of SSH Manager 0.1 as a desktop application.

### Added
- Tray application with single instance, Quick Connect (global hotkey Ctrl+Alt+S), favorites, recent and active
  sessions, lock/unlock; close and minimize to tray; optional start at sign-in (starts locked, in the tray), with
  status detection and repair.
- New window: Overview, Servers, Favorites, Active Sessions, Port Forwarding, File Transfers, Activity, Settings;
  light/dark/system themes, accent colours, density, text size, reduced motion.
- Server profiles: description, environment, tags, colour, favorite, encrypted notes; password, private key (with
  passphrase, drag and drop), SSH agent or ask-every-time sign-in; timeout, keepalive, retries, jump host, host-key
  policy, start folder, post-login commands, environment variables, per-server terminal settings, port-forward presets.
- Search, filters, sort, grouped list and table views, multi-select, bulk edit and delete, duplicate, test connection,
  context menus.
- Integrated terminal (tabs, colours, Unicode, alternate screen, scrollback, copy/paste, resize, reconnect,
  production banner) and external terminals (Windows Terminal, PowerShell, Command Prompt, Git Bash, custom).
- SFTP file manager with two panes, drag and drop (also from Explorer), progress, cancel, folders, rename, delete,
  permissions.
- Port forwarding: local, remote, dynamic (SOCKS5); auto-start; loopback by default with exposure warnings.
- Import wizard: CSV (column mapping), TXT, JSON, `~/.ssh/config`, backups and 0.1 exports, with preview, validation,
  conflict handling and optional deletion of the plain-text source.
- Encrypted `.vault` backups (verified after writing), automatic snapshots with retention, restore with preview and a
  pre-restore snapshot.
- Activity log with HMAC integrity chain, filter and CSV export.
- Optional terminal commands per server plus `sv list | ping | lock | unlock | open | connect`.
- Per-user installer, portable build, GitHub Actions build, SHA-256 checksums.

### Changed
- Vault schema 2 (automatic, backed-up migration from 0.1). Envelope encryption with a wrapped data key.
- The CLI no longer keeps a persistent DPAPI unlock cache; it uses the running app over access-controlled IPC.
- Private keys are no longer written to temp files when connecting through `ssh.exe` (private in-memory agent).

### Removed
- tkinter GUI, `install.ps1` / `uninstall.ps1`, the `ssh-mgr` command (replaced by `sv`).

## 0.1.0 — SSH Manager
- Initial prototype: encrypted vault, per-server commands, tkinter window, DPAPI unlock cache.
