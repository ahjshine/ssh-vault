# Architecture

Python 3.10+ · Qt 6 (PySide6) · paramiko · pyte · cryptography. Windows only.

```
sshvault/
  app.py            Tray application: single instance, IPC server, timers, app-level actions, --configure / --uninstall-cleanup
  cli.py            `sv` command (list, ping, lock, unlock, open, connect) and SSH_ASKPASS helper mode
  paths.py          Data/program locations, portable mode, how to launch the GUI/CLI (dev or frozen)
  core/             No Qt. Used by the app, the CLI and the tests.
    crypto.py       Argon2id, AES-256-GCM, HMAC, DPAPI, best-effort wiping
    db.py           SQLite connection (WAL, secure_delete) and schema migrations (with pre-migration backup)
    vault.py        Envelope-encrypted vault: servers, secrets, tunnels, import/export records
    models.py       Server / ServerOptions / ServerSecrets / Tunnel + validation
    settings.py     Preferences (JSON, validated, defaults)
    activity.py     HMAC-chained activity log
    backup.py       Portable .vault backups, .vaultdb snapshots, retention, restore
    importers.py    CSV / TXT / JSON / ssh_config parsers with preview + problems
    context.py      Wires vault, settings, log and host keys; effective per-server settings; jump-host chains
  ssh/
    client.py       paramiko transport: host-key policy, auth methods, jump hosts, retries
    hostkeys.py     Shared OpenSSH-format known_hosts
    tunnels.py      Local, remote and dynamic (SOCKS5) forwards
    external.py     ssh.exe launcher: askpass server, argument builder, external terminals
    agent.py        Private named-pipe SSH agent for keys used by ssh.exe
  win/
    startup.py      HKCU Run entry + StartupApproved detection + repair
    cli_integration.py  Command shims, user PATH, Git Bash, legacy 0.1 cleanup
    ipc.py          Client side of the app's named pipe
  ui/               Qt only
    theme.py        Design tokens, palette, stylesheet, icon glyphs, app/tray icon
    widgets.py      Small reusable widgets
    main_window.py  Sidebar, lazily built page stack, lock screen, shortcuts
    native.py       Hidden native window: global hotkey (WM_HOTKEY), session-lock messages (WTS)
    pages.py        Overview, Servers/Favorites, Active Sessions, Port Forwarding, File Transfers, Activity
    settings_page.py
    server_editor.py, dialogs.py   Editors, unlock, Quick Connect, bulk edit, import wizard, backup/restore
    terminal.py     pyte-based terminal widget (VT/xterm emulation, alternate screen, selection, compact scrollback)
    sessions.py     Connections (one transport per server) shared by terminal tabs, SFTP and tunnels
    bridge.py       Runs host-key / passphrase prompts on the UI thread for worker threads
```

## Processes

```
SSHVault.exe (tray app, one per user)            sv.exe (console, short-lived)
  ├─ Qt UI thread                                  ├─ sv list / ping: reads metadata only, no unlock
  ├─ worker threads: SSH connect, SFTP, checks     ├─ sv connect <alias>: asks the app over IPC
  ├─ IPC server  \\.\pipe\sshvault-<hash>  <────────┤     (or unlocks in-process if the app is not running)
  └─ timers: auto-lock, backups, health checks     └─ runs ssh.exe with askpass / private agent
```

## Resource model (always-running tray app)

What exists depends on what the user is doing; everything else is built on demand and released again.

| State | Built / loaded |
|---|---|
| Tray, locked or unlocked | `QApplication`, tray icon + menu, IPC server, hidden native window (hotkey, session lock), SQLite vault, settings. **Not loaded:** main window, pages, paramiko, pyte, `cryptography` (until the first unlock). |
| Window open | Main window; each page is built the first time it is shown (`LazyPages`), and each Settings category the first time it is opened. |
| First connection | `SessionManager`, paramiko, known_hosts; pyte with the first terminal. |
| Window closed to the tray | After 10 s (`RELEASE_DELAY_MS`): with no open terminal or transfer the whole window is destroyed; otherwise only the pages not in use are. Terminals keep running and receiving output (the model is updated, nothing is painted while hidden). Then `trim_memory()` (gc, CRT heap compaction, working-set trim). |
| Last session closed while hidden | The release timer runs again, so the remaining window is freed too. |

**Nothing polls in the tray.** Global hotkey and session lock are window messages. Auto-lock is one single-shot timer
aimed at the moment the idle limit can be reached (re-aimed if there was input meanwhile). Reachability checks run
only while the window is visible. The connection liveness check (5 s) runs only while a connection is up; the
sessions list refresh (1 s) only while that page is visible; the cursor blinks only in a focused terminal. The
hourly backup check is the only timer left in an idle, locked tray.

**Terminal scrollback** is bounded (setting, default 5,000 lines) and stored compactly: when a line scrolls off it
is converted from pyte's per-cell objects (~17 KB/line) to style runs (~0.4 KB/line).

**SFTP** streams: uploads in 32 KiB writes, downloads with at most 64 read-ahead requests (≈2 MiB) in flight.

**Single instance**: a named mutex per data folder (`SSHVault-SingleInstance` for the default folder, a suffixed
name for a portable or `SSHVAULT_HOME` folder) plus the IPC pipe; a second launch asks the first to show its window
and exits.

**IPC**: `QLocalServer` with `UserAccessOption` (only the same Windows user can open the pipe), JSON lines, and a
random 256-bit token written to the user's data folder at start-up and deleted on exit. Operations: `ping`, `show`,
`lock`, `unlock`, `get_launch`. `get_launch` returns the connection material for one server; it requires the vault
to be unlocked (the app asks), obeys the *terminal access* policy (allow / confirm / deny), and accepts one-time
**tickets** (60 s, bound to one server) that the app creates when *it* opens an external terminal.

## Connections

*Integrated* (default): `SessionManager` keeps one authenticated paramiko transport per server; each terminal tab is
a PTY channel on it, the SFTP page and port forwards reuse it. Decrypted secrets live only for the duration of the
connect call. Terminal output is fed to pyte from a reader thread via a Qt signal, painted at most every 12 ms.

*External*: `sv connect` runs `ssh.exe`. Passwords are answered by `sv.exe` acting as `SSH_ASKPASS`, which fetches the
answer from a one-time, HMAC-authenticated loopback listener inside the parent `sv` process. Keys are served by a
private named-pipe SSH agent that only answers processes descended from that `ssh.exe`. Host keys use the same
known_hosts file as the integrated client with `StrictHostKeyChecking=ask` (or `yes` for the strict policy).

## Data

`%APPDATA%\SSHVault\` (or `data\` next to the exe in portable mode, or `SSHVAULT_HOME`):

| File | Contents |
|---|---|
| `vault.db` | SQLite: metadata in plain text, secrets AES-GCM encrypted, tunnels, activity log |
| `settings.json` | Preferences only (no secrets) |
| `known_hosts` | Trusted host keys (OpenSSH format) |
| `log.key` | Activity-log HMAC key, DPAPI-protected |
| `ipc.token` | IPC token while the app runs |
| `backups\` | `.vaultdb` snapshots |
| `bin\`, `bin-sh\` | Command shims (only if terminal commands are enabled) |

Schema migrations run in a transaction after copying the database to `vault.db.pre-vN.bak`; a database from a newer
version is refused instead of being modified.

## Packaging

PyInstaller (`packaging/sshvault.spec`) builds one folder with `SSHVault.exe` (windowed) and `sv.exe` (console).
`packaging/installer.iss` (Inno Setup 6) installs per user into `%LOCALAPPDATA%\Programs\SSH Vault`, runs
`SSHVault.exe --configure startup=on|off cli=on` for the selected tasks, and on uninstall runs
`--uninstall-cleanup [--delete-data]` after asking. User data is outside the program folder, so upgrades keep it.
The portable ZIP is the same folder plus `portable.txt`.
