# Threat model — SSH Vault 2.3.0

Method: STRIDE per trust boundary. These threats come from reading the code. The mitigations named are the
ones that exist in the code and, where stated, are covered by tests.

## System

A single-user Windows desktop application written in Python 3 and PySide6 (Qt widgets).

- **No** embedded browser/WebView, Electron, cloud sync, telemetry, crash upload or auto-updater.
- One process: the GUI and tray. It holds the unlocked vault and runs integrated SSH, SFTP and tunnels with
  paramiko.
- Helper processes:
  - `sv.exe` (CLI and SSH_ASKPASS helper);
  - Windows' `ssh.exe` for external terminals;
  - the terminal program that hosts them (Windows Terminal, PowerShell, cmd or Git Bash).

## Assets

| Asset | Where |
|---|---|
| Passwords, private keys, key passphrases, notes, post-login commands, env vars | `vault.db`, AES-256-GCM under a random data key wrapped by an Argon2id key |
| Master password / derived keys | Process memory, while unlocked only |
| Trusted host keys | `known_hosts` in the data folder (shared with `ssh.exe`) |
| Live sessions, tunnels, SFTP transfers | GUI process |
| IPC token | `ipc.token` in the user's private data folder |
| Backups | `.vault` files (encrypted with a backup password) and automatic snapshots (encrypted like the vault) |

## Trust boundaries and entry points

1. **Remote SSH server → app.** Inputs: host key, banners, auth prompts (keyboard-interactive), terminal output
   (escape sequences), SFTP names and metadata, port-forward traffic.
2. **Imported files → vault.** `~/.ssh/config`, CSV/JSON/TXT lists, `.vault` backups, `known_hosts` text.
3. **Other local processes of the same user → app.** `sv` named pipe plus token, askpass TCP loopback socket with HMAC,
   per-connection agent pipe with a client-PID check.
4. **Other Windows users on the same PC → app.** Named pipe namespace, listening ports, data folder ACLs.
5. **Clipboard → terminal** (paste) and **app → clipboard** (copy password, auto-cleared).
6. **App → local programs.** Launches `ssh.exe`, `wt.exe`, `powershell.exe`, `cmd.exe` or `bash.exe` with arguments derived
   from server profiles.

## STRIDE

| # | Threat (boundary) | Prerequisite | Impact | Mitigation in 2.3.0 |
|---|---|---|---|---|
| T1 | **Spoofing:** man-in-the-middle presents its own host key (1) | Network position | Credentials captured | Host key checked *before* authentication. Unknown key needs explicit trust (Cancel is the default button). Changed key blocked unless the user ticks a confirmation. Strict mode refuses unknown keys. Jump host and destination are verified separately. An unreadable `known_hosts` blocks instead of asking (SV-10) |
| T2 | **Tampering:** algorithm downgrade (1) | Server or MITM limits algorithms | Weak transport crypto | KEX/host-key lists contain no SHA-1 (paramiko 5.1). CBC/3DES ciphers and MD5/SHA1-96 MACs disabled (SV-07). Strict-KEX (Terrapin) supported by paramiko |
| T3 | **Elevation:** imported profile injects `ssh.exe` options, e.g. `ProxyCommand` (2→6) | User imports a crafted file | Local code execution | Host/user validation plus refusal in the launcher (SV-01) |
| T4 | **Elevation:** server name injects Windows Terminal sub-commands (2→6) | Crafted name | Local code execution | `;` removed from titles (SV-03). Aliases are restricted to `[A-Za-z0-9_-]` |
| T5 | **Tampering:** SFTP names write outside the chosen folder (1) | Malicious server, user downloads a folder | Arbitrary file write (e.g. Startup folder) | Names validated; path containment; depth limit; overwrite confirmation (SV-02) |
| T6 | **Information disclosure:** server prompt phishes another server's password (1, 3) | Malicious jump or destination server | Credential theft | Askpass answers only ssh-generated prefixes (SV-04). Prompts shown as plain text (SV-05) |
| T7 | **Spoofing:** markup in names or prompts imitates trust dialogs (1, 2) | Crafted name or prompt | User trusts the wrong key | HTML escaped; bidi/control characters removed (SV-05) |
| T8 | **Elevation:** clipboard content breaks out of bracketed paste (5) | Malicious web page copied | Commands run on the server | ESC/control characters removed from pastes; multi-line paste confirmed when not bracketed (SV-08) |
| T9 | **Spoofing:** another Windows user squats the `sv` pipe (4) | Logged-in second user | Token captured; fake connection details | CLI verifies the pipe owner before sending anything (SV-09) |
| T10 | **Information disclosure:** network-reachable port forward (1, 2) | Crafted import or careless setting | Internal services exposed to the LAN | Loopback default; explicit approval for non-loopback; imported exposed forwards never auto-start (SV-06) |
| T11 | **Information disclosure:** offline copy of vault or backup (2) | File access | Brute force | Argon2id 64 MiB (256 MiB "stronger"); AES-GCM; parameter bounds stop KDF downgrade |
| T12 | **Information disclosure:** same-user malware while unlocked (3) | Code running as the user | All secrets | **Out of scope / residual.** Auto-lock, lock on Windows lock, optional `cli_access=confirm/deny`. See AUDIT_REPORT residual risks |
| T13 | **Denial of service:** huge output, endless folders, oversize IPC (1, 3) | Malicious server or process | Memory/CPU exhaustion | Bounded scrollback; IPC lines limited to 64 KiB; agent messages limited to 256 KiB; download depth limit 64 |
| T14 | **Repudiation:** unrecorded actions | — | No audit trail | HMAC-chained activity log of connects, unlocks, trust and CLI access. Never logs secrets (tested) |
| T15 | **Tampering:** malicious update | — | — | **Not applicable:** no updater. The installer is unsigned (disclosed) |
