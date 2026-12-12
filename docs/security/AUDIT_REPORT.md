# Security audit report — SSH Vault 2.3.0

- **Date:** 2026-12-11
- **Scope:** the whole source tree (`sshvault/`, `packaging/`, `tests/`) at 2.2.0, and the fixes released as 2.3.0.
- **Method:** manual code review against OWASP ASVS / CWE and the SSH-specific checklist in the audit brief, STRIDE
  threat modelling ([THREAT_MODEL.md](THREAT_MODEL.md)), regression tests against a local paramiko test server, and
  an internal adversarial second pass.
- **Not done:** no independent penetration test, no third-party scanners (see *Verification*), no testing against real
  servers.

> This is an **internal review**. It is not a substitute for an independent professional penetration test, and it
> does not show that the application is free of vulnerabilities.

## 1. Architecture summary

| Item | Finding |
|---|---|
| Languages / frameworks | Python 3.15, PySide6 6.12 (Qt widgets), PyInstaller, Inno Setup |
| SSH | paramiko 5.1.0 (integrated terminal, SFTP, tunnels); Windows OpenSSH 9.5p2 `ssh.exe` for external terminals |
| Terminal | pyte 0.8.2 screen model, painted with QPainter. No HTML/DOM rendering, no WebView |
| Credential storage | `vault.db` (SQLite): Argon2id KEK → wrapped random data key → AES-256-GCM per secret (`cryptography` 51.0.1). No OS keyring and no plaintext fallback |
| IPC | Qt named pipe (current-user DACL) plus a 256-bit token; askpass loopback socket with HMAC (multiprocessing authkey); private agent pipe with a client-PID allow-list |
| Features present | Host-key store (OpenSSH format), password/key/agent/keyboard-interactive auth, jump host (one hop), SFTP, L/R/D forwards, import (ssh config, CSV, JSON, TXT), encrypted backups and snapshots, HMAC activity log, `sv` CLI and terminal aliases |
| Absent (N/A) | Electron/Tauri, WebView, cloud sync, telemetry, crash upload, auto-update, SCP, agent forwarding (never requested), session recording |

Sensitive assets, trust boundaries and the attack surface are in THREAT_MODEL.md.

**Privileged operations:**
- decrypting secrets (unlock);
- trusting or replacing host keys;
- launching local processes;
- listening on ports;
- writing downloaded files;
- releasing credentials to `sv` / `ssh.exe`.

## 2. Vulnerability register

Severity reflects realistic exploitability for a single-user Windows desktop app. No CVSS scores were calculated.

### SV-01 — `ssh.exe` argument injection through host / username — **High** — CWE-88
- **Affected:** `sshvault/core/models.py` `validate_server` (157); `sshvault/ssh/external.py` `build_args` (135–).
- **Evidence:** in 2.2.0 the username `-oProxyCommand=calc` passed validation (only whitespace and `@` were
  rejected). `build_args` then appended `f"{username}@{host}"` as an argument, which `ssh.exe` parses as
  `-o ProxyCommand=calc@host` and executes. A host starting with `-` (with an empty agent username) behaved the
  same way, and `,` in a jump host added extra hops.
- **Root cause:** profile fields were treated as values but placed where the program parses options.
- **Impact:** local code execution as the user when an imported profile (ssh config, CSV/JSON, shared `.vault`)
  is opened in an external terminal.
- **Fix:** `HOST_RE` (no leading `-`, no `,`, hostname/IP characters only). Usernames may not start with `-` or
  contain control characters. `_dest()` re-checks at launch time, so rows saved by older versions are refused
  rather than run.
- **Tests:** `test_sv01_*` (6).
- **Verification:** pass on 2.3.0; fail on 2.2.0.
- **Residual risk:** extra options typed by the user after `sv connect <alias>` are passed to ssh on purpose.

### SV-02 — SFTP download path traversal and arbitrary file write — **High** — CWE-22, CWE-73
- **Affected:** `sshvault/ui/pages.py` `download_paths` (1131), `_get_dir` (1221), `safe_local_name` (29).
- **Evidence:** `_get_dir` wrote to `local / a.filename` using the server's directory listing. On Windows,
  `..\..\x.bat`, `C:\x` (an absolute path replaces the base), `name:stream` (ADS) and device names are path
  syntax. Top-level downloads used `PurePosixPath(name).name`, which does not split on `\`. Nested folders had
  no depth limit, and existing files were overwritten without asking.
- **Impact:** a malicious or compromised server can drop files anywhere the user can write, e.g. the Startup
  folder, which means code execution at next sign-in.
- **Fix:**
  - names validated (no separators, `:`, `..`, controls, reserved device names, trailing dot or space);
  - resolved-path containment check;
  - links to folders not followed;
  - depth limit 64;
  - confirmation before replacing an existing file or folder;
  - skipped names reported to the user.
- **Tests:** `test_sv02_*` (3), plus the existing SFTP up/down tests.
- **Verification:** pass on 2.3.0; fail on 2.2.0.
- **Residual risk:** uploads still overwrite remote files without confirmation. That was not changed, because
  checking would mean a network round-trip on the UI thread.

### SV-03 — Windows Terminal sub-command injection through the server name — **Medium** — CWE-77
- **Affected:** `sshvault/ssh/external.py` `launch_terminal` (248).
- **Evidence:** `wt.exe` splits its command line on `;` even inside quoted arguments. The server name was passed
  as `--title`, so `x; new-tab cmd /k calc` starts a second program.
- **Impact:** local code execution from a crafted (e.g. imported) server name, when the user opens it in
  Windows Terminal.
- **Fix:** non-printable characters and `;` removed from the title. The other arguments are an alias restricted
  to `[A-Za-z0-9_-]` and a hex ticket.
- **Test:** `test_sv03_*`.
- **Verification:** pass on 2.3.0; fail on 2.2.0.
- **Residual risk:** none known. The PowerShell, cmd and Git Bash launchers only receive the validated alias.

### SV-04 — Askpass gives one server's password to another server's prompt — **Medium** — CWE-522
- **Affected:** `sshvault/ssh/external.py` `_AskpassServer.answer` (40–).
- **Evidence:** the answer was chosen by `"user@host" in prompt`. With a single stored password it was given to
  *any* prompt containing "password". Keyboard-interactive prompt text is chosen by the server, so a malicious
  jump host (or destination) could ask `Password for admin@other:` and receive the other server's password.
- **Fix:** answer only prompts that start with the ssh-generated prefix naming that server (`user@host's
  password` or `(user@host)`). Unprefixed prompts (OpenSSH before 8.4) are answered only when no jump host
  takes part.
- **Tests:** `test_sv04_*` (2). The existing real `ssh.exe` 9.5 test `test_external_password_via_askpass` still
  passes.
- **Verification:** pass on 2.3.0; fail on 2.2.0.
- **Residual risk:** the destination's own keyboard-interactive prompt still receives that server's stored
  password, which is intended.

### SV-05 — Markup and bidi spoofing in trust dialogs and server prompts — **Medium** — CWE-80, CWE-451
- **Affected:** `sshvault/ui/bridge.py` (`_h`, `confirm_host_key`, `host_key_changed`, `ask_secret` 108).
- **Evidence:** server names and hosts (which can come from imports) were interpolated into rich-text host-key
  dialogs without escaping. Keyboard-interactive prompts (server-chosen) went to `QInputDialog`, which
  auto-detects rich text. A crafted value could hide the real fingerprint or show a fake "SSH Vault master
  password" dialog. *Trust and connect* was also the default button, so Enter trusted a new key.
- **Fix:**
  - HTML escaping;
  - removal of C0/C1 control characters and bidi overrides;
  - server prompts and titles shown as plain text only;
  - *Cancel* is now the default on the first-use trust dialog.
- **Tests:** `test_sv05_*` (2).
- **Verification:** pass on 2.3.0. On 2.2.0 one test fails and the other blocks forever on the old static
  dialog (it cannot be intercepted).
- **Residual risk:** a remote shell can still print text that imitates a prompt inside the terminal. That is
  inherent to terminals.

### SV-06 — Network-exposed port forwards without explicit approval — **Medium** — CWE-1188
- **Affected:** `sshvault/core/vault.py` `server_from_record` (496); `sshvault/ui/server_editor.py`
  `confirm_exposed` (18, 152); `sshvault/ui/pages.py` (706).
- **Evidence:** a non-loopback listen address only produced a warning label. Imported records could contain
  `bind_host: 0.0.0.0, auto_start: true`, which opened a LAN-reachable listener on the next connect with no
  prompt.
- **Fix:** imported exposed forwards are stored with auto-start off. Starting an exposed forward, or saving one
  with auto-start, needs a *Yes* in a warning dialog where *No* is the default.
- **Tests:** `test_sv06_*` (2).
- **Verification:** pass on 2.3.0; fail on 2.2.0.
- **Residual risk:** forwards created *and approved* in older versions keep their auto-start setting.

### SV-07 — Legacy ciphers and MACs accepted by the integrated client — **Medium** — CWE-327
- **Affected:** `sshvault/ssh/client.py` (`DISABLED_ALGORITHMS` 22, `_open_once`).
- **Evidence:** paramiko 5.1 still offers `3des-cbc`, `aes*-cbc`, `hmac-md5(-96)` and `hmac-sha1-96`. A server
  offering only these was used silently (reproduced with the test server limited to each).
- **Fix:** these are disabled for every integrated transport (jump hosts and SFTP included). KEX and host-key
  lists already contain no SHA-1 or `ssh-rsa` signatures in paramiko 5.1. Strict-KEX (Terrapin mitigation) is
  supported by paramiko.
- **Tests:** `test_sv07_*` (4).
- **Verification:** pass on 2.3.0; fail on 2.2.0.
- **Residual risk:**
  - `hmac-sha1` is still allowed (as in OpenSSH's defaults);
  - legacy servers can be reached through the external `ssh.exe`, a deliberate per-connection choice;
  - there is no in-app opt-in.

### SV-08 — Paste can escape bracketed-paste mode / inject keys — **Medium** — CWE-150
- **Affected:** `sshvault/ui/terminal.py` `paste` (~395), `confirm_multiline_paste` (410).
- **Evidence:** clipboard text containing `ESC[201~` ended bracketed paste early, so the following text ran as
  typed commands. Other ESC sequences and control characters were sent as keystrokes. Multi-line paste without
  bracketed mode ran every line without warning.
- **Fix:** C0/C1 controls (except tab and line breaks) removed from pasted text. A multi-line paste asks first
  when the remote shell has not enabled bracketed paste.
- **Tests:** `test_sv08_*` (2), plus the existing bracketed-paste test.
- **Verification:** pass on 2.3.0; fail on 2.2.0.
- **Residual risk:** the user can still confirm pasting harmful commands.

### SV-09 — `sv` CLI trusts whoever owns the predictable pipe name — **Medium** — CWE-283, CWE-346
- **Affected:** `sshvault/win/ipc.py` `pipe_owned_by_me` (63), `request` (113).
- **Evidence:** the pipe name is derived from the user name and data path, both predictable. Named pipes are a
  machine-wide namespace, so another signed-in Windows user can create the name first. The CLI then sent its
  token and accepted the reply: host, user and `known_hosts` path could be swapped, and the password then went
  to an attacker host through askpass.
- **Impact:** credential theft on shared or multi-user PCs. Requires a second local account.
- **Fix:** before sending anything, the CLI checks the pipe's owner SID with `GetSecurityInfo` and requires the
  current user, or Administrators for an elevated copy.
- **Tests:** `test_sv09_*` (2).
- **Verification:** pass on 2.3.0; fail on 2.2.0. The *other-user* case is simulated by forcing the ownership
  check to fail. A real second Windows account was not available.
- **Residual risk:** if the squatter starts first, the app cannot listen and `sv` reports an error (denial of
  service, not disclosure).

### SV-10 — Unreadable `known_hosts` treated as empty (fail-open) and then overwritten — **Low** — CWE-636
- **Affected:** `sshvault/ssh/hostkeys.py` `_load` (42); `sshvault/ssh/client.py` `_verify_host_key`.
- **Evidence:** a read error was swallowed, so a known host looked *unknown*. The user was offered "trust this
  new server" for a host that may have a different trusted key, and `trust()` then saved a file containing only
  that one entry.
- **Fix:** read errors raise `HostKeyStoreError`; the connection is refused with an explanation and the file is
  not rewritten. The display list tolerates the error.
- **Test:** `test_sv10_*`.
- **Verification:** pass on 2.3.0; fail on 2.2.0.
- **Residual risk:** single malformed lines are still skipped individually by paramiko, which matches OpenSSH.

### SV-11 — Private agent pipe accepted remote (SMB) clients — **Low** — CWE-923
- **Affected:** `sshvault/ssh/agent.py` (27, 93).
- **Evidence:** the pipe was created without `PIPE_REJECT_REMOTE_CLIENTS`. The client-PID allow-list and the
  default DACL already blocked practical use.
- **Fix:** the flag is set.
- **Test:** `test_sv11_*`.
- **Verification:** pass on 2.3.0; fail on 2.2.0.
- **Residual risk:** none known.

### SV-12 — Terminals started by bare program name — **Low** — CWE-427 (found by Bandit B607)
- **Affected:** `sshvault/ssh/external.py` `launch_terminal`, `system_exe`.
- **Evidence:** `powershell.exe` and `cmd.exe` were started by name. `CreateProcess` looks in the current folder
  first, so a file planted there would run instead.
- **Fix:** both are started by their full System32 path.
- **Test:** `test_sv12_*` (2).
- **Verification:** pass on 2.3.0.
- **Residual risk:** `wt.exe` and the `ssh.exe` fallback are found through `PATH`. `ssh.exe` is used from
  System32 whenever it is installed.

The same Bandit run flagged an `assert` used for input validation in the SFTP permissions dialog (B101), which
`python -O` would remove. It is replaced by an explicit check.

### Informational — accepted or documented, not changed

| ID | Finding | Rationale / mitigation |
|---|---|---|
| SV-I1 | `cli_access` defaults to **Allow**: any process running as the user can obtain a server's credentials through `sv` while the vault is unlocked (CWE-522) | Same-user code can read process memory anyway (T12). Changing the default would break alias commands. Documented in HARDENING.md with *Confirm* / *Deny* |
| SV-I2 | Server metadata (host, user) is plain text and not integrity-protected. Secret AAD is a constant, not bound to the row (CWE-345) | An attacker who can write `vault.db` can redirect a server. The user still sees a *new host key* prompt. Binding the AAD to rows needs a vault-format migration; planned rather than rushed |
| SV-I3 | `SSHVAULT_SSH` environment variable overrides the `ssh.exe` path (CWE-427) | Only settable by the same user. Used by tests. Documented |
| SV-I4 | `ssh -J` checks the jump host against `ssh.exe`'s *default* known_hosts settings, not SSH Vault's file (not independently verified) | It is still verified, so not a bypass. Possible double prompts |
| SV-I5 | Python cannot reliably erase secrets; page file and crash dumps may hold them | Documented in KNOWN_LIMITATIONS. BitLocker recommended |
| SV-I6 | Installer is not code-signed; there is no update mechanism | Disclosed. SHA256SUMS published |

## 3. Verification results

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | Unknown host key needs confirmation; declined → no auth | **Passed** | `test_ssh.py::test_password_auth_and_first_use_hostkey`, `test_hostkey_declined_and_mismatch_rejected` |
| 2 | Changed host key rejected | **Passed** | same, plus `test_external_changed_hostkey_refused` (real `ssh.exe`) |
| 3 | Authentication only after host verification | **Passed** | code order in `_open_once`; test 1 (declined key → no auth attempt) |
| 4 | Downgrade resistance | **Passed** | `test_sv07_*` |
| 5 | Vault integrity / credential storage | **Passed** | `test_core.py`, `test_security.py::test_no_secret_on_disk_after_full_gui_use`, `test_master_change.py` |
| 6 | Malformed keys | **Passed** | `test_core.py` key validation tests |
| 7 | Local command / argument injection | **Passed** | `test_sv01_*`, `test_sv03_*`, `test_security.py` command-line checks |
| 8 | Malicious SSH config | **Passed** (by review) | `parse_ssh_config` reads Host/HostName/User/Port/IdentityFile/ProxyJump only. ProxyCommand, LocalCommand, Match and Include are ignored, never executed |
| 9 | Terminal escape isolation | **Passed** (by review + probe) | pyte ignores OSC 52 (no clipboard access). Replies limited to DA/DSR. No HTML rendering |
| 10 | Unauthorized clipboard | **Passed** | no remote clipboard API exists; `test_sv08_*` for the paste direction |
| 11 | Privileged IPC access | **Passed** | token check (existing tests), `test_sv09_*` |
| 12 | Cross-session isolation | **Passed** (existing) | `test_gui.py` multi-session tests; each session has its own channel |
| 13 | Path traversal | **Passed** | `test_sv02_*` |
| 14 | Unsafe overwrite | **Passed** (download) | confirmation code path; upload overwrite unchanged (residual) |
| 15 | Port-forward exposure | **Passed** | `test_sv06_*` |
| 16 | SSH agent access restriction | **Passed** | `test_ssh.py::test_external_key_via_private_agent_no_disk`, `test_sv11_*` |
| 17 | Concurrent session races | **Passed** (partial) | `test_resources.py` regression for the shared SFTP client race. No fuzzing |
| 18 | Connection cleanup / cancellation | **Passed** | `test_resources.py` (connections freed, timers stop) |
| 19 | Malformed / oversized input | **Passed** (partial) | IPC 64 KiB and agent 256 KiB limits (review). Depth limit test. No fuzzing |
| 20 | Secrets in logs | **Passed** | `test_security.py` |
| 21 | Backup encryption and restore | **Passed** | `test_core.py` backup tests |
| 22 | Tampered update rejection | **Not applicable** | no updater |
| 23 | Dependency scanning | **Passed** | pip-audit 2.10.1 against OSV: *No known vulnerabilities found* for the app and build dependencies (`paramiko 5.1.0, cryptography 51.0.1, PySide6-Essentials/shiboken6 6.12.1, pyte 0.8.2, wcwidth 0.9.6, bcrypt 5.1.0, pynacl 1.6.2, cffi 2.1.1, pycparser 3.12, invoke 3.0.3, pyinstaller 6.22.3` + hooks, altgraph, pefile, pywin32-ctypes, packaging, setuptools) and for the whole venv (`pip-audit -l -s osv`). The PyPI-service run timed out; OSV was used instead |
| 23b | Static analysis (Bandit 1.9.4) | **Passed after triage** | `bandit -r sshvault`: High 0; Medium 5; Low 36 after fixes (39 before). The 5 Medium (B608, `core/vault.py`) are false positives: the SQL fragments are code constants and all values are bound parameters. Lows: B607 → fixed (SV-12); B101 → fixed; B603 (list-form subprocess with validated arguments), B404 (import), B110/B112 (best-effort cleanup), B105 (`"PASSWORD"` is an auth-type constant) are reviewed and accepted. Report: `build/bandit-2.3.0.txt`. Semgrep not run |
| 23c | Secret scan | **Passed** (manual grep) | only synthetic placeholder keys in `tests/test_core.py`; no credentials in source. No git history exists |
| 24 | Existing functionality | see below | full suite |
| — | Lint / type check | **Not run** | no linter or type checker is configured in the project |

**Commands:**

```
.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider
.venv\Scripts\python.exe -m pytest tests/test_audit.py -q                 # 26 passed
# against the 2.2.0 snapshot (build/pre-audit-2.2.0), blocking prompt test excluded:
PYTHONPATH=build/pre-audit-2.2.0 python -m pytest tests/test_audit.py -k "not sv05_server_prompt"
#   -> 24 failed, 1 passed (test_sv01_normal_hosts_still_valid, which is meant to pass on both)
```

**Full suite on 2.3.0: 100 passed** (72 existing + 28 new, 58 s; `build/test-run-2.3.0.txt`). Item 24 (existing functionality): **Passed**.

## 4. Changes made

**Code:**
- `sshvault/core/models.py`
- `sshvault/core/vault.py`
- `sshvault/ssh/client.py`
- `sshvault/ssh/hostkeys.py`
- `sshvault/ssh/external.py`
- `sshvault/ssh/agent.py`
- `sshvault/win/ipc.py`
- `sshvault/ui/bridge.py`
- `sshvault/ui/terminal.py`
- `sshvault/ui/pages.py`
- `sshvault/ui/server_editor.py`

**Tests:**
- `tests/test_audit.py` (new, 28 tests);
- `tests/sshd.py` (test server can be limited to given ciphers/MACs).

**Dependencies:** none added, none changed.

**Migrations:** none. The vault format is unchanged.

**Compatibility:**
- Saved servers whose host or username is now invalid will refuse to open in an external terminal until they are
  edited.
- Integrated connections to servers that offer only CBC/3DES or MD5 fail with a negotiation error; use the
  external terminal for them.
- On OpenSSH older than 8.4, keyboard-interactive prompts are no longer auto-answered when a jump host is used.
- Enter on the first-use trust dialog now cancels.

**Rollback:** reinstall 2.2.0. No data migration was made, so 2.2.0 reads 2.3.0 vaults unchanged.

## 5. Adversarial second pass (internal)

The fixes were re-read as an attacker. Checks made and results:

- **Tests that pass without touching the boundary?**
  - The new tests were run against the 2.2.0 code: every security test failed there.
  - The SFTP test uses names that only a server can produce on Windows, through a fake SFTP listing, because
    NTFS cannot store `\` in a name.
- **`HOST_RE` bypasses:**
  - Unicode `\w` letters are allowed, but nothing can start with `-`.
  - `[`, `]`, `%` and `:` cannot form an option.
  - `,` is refused, so no extra `-J` hops.
- **Askpass:** the prefix comes from `ssh.exe`, not the server. A server can put any text after the prefix but
  cannot change it. The jump/no-jump distinction is decided by the app, not by input.
- **Containment:**
  - `_inside()` uses resolved paths, so a pre-existing junction inside the destination that points outside is
    refused.
  - A time-of-check/time-of-use race needs a local attacker already running as the user (out of scope).
- **Tunnel approval:** enforced in the start path (`pages.py`) and editor, not only the UI label. Imported
  records are neutralised in the model layer (`server_from_record`), which every import path uses.
- **Found during the second pass and fixed:**
  - the host-key *list* in Settings would raise once `_load` failed closed; it now shows an empty list, while
    `check`/`trust` still refuse;
  - the first draft of the Windows Terminal escaping (`\;`) was ambiguous next to backslashes; replaced by
    removing `;`.
- **Not re-examined:** behaviour of `ssh.exe -J` with SSH Vault's `known_hosts` (SV-I4).

## 6. Remaining risks

- **Accepted risks:** SV-I1 to SV-I6 and the residual risks listed per finding.
- **Unavailable environments:**
  - a second Windows account (SV-09 negative case simulated);
  - a real legacy SSH server;
  - real production servers (by policy).
- **Not run:** Semgrep, gitleaks, fuzzing, a lint/type checker, independent penetration test.
- **Manual checks recommended:** the first-use and changed-key dialogs in the built app; external terminal
  launch with Windows Terminal.

## 7. Release decision

**CONDITIONAL RELEASE.**

No Critical findings were found. Both High findings (SV-01, SV-02) and all Medium and Low findings are fixed and
verified by regression tests. The dependency scan reports no known vulnerabilities, and Bandit has no High or
unresolved Medium findings. Remaining conditions before distribution beyond this PC:

1. either code-sign the installer or keep stating clearly that it is unsigned;
2. manually check the trust dialogs and the Windows Terminal launch in the built app.
