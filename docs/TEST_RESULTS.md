# Test results

Real results from the development PC. Nothing here is copied from expectations.

- **Date**: 2026-12-11
- **System**: Windows 11 Pro (10.0.26200), Python 3.15.3, PySide6 6.12.1, paramiko 5.1.0, pytest 9.2.0
- **Command**: `.venv\Scripts\python -m pytest tests -v`
- **Result**: **54 passed, 0 failed, 0 skipped** in 125 s (last run, after adding the installer `quit` support)

All SSH tests use a local test server (`tests/sshd.py`, paramiko-based, random port on 127.0.0.1) with synthetic
credentials. No real servers were contacted. GUI tests drive the real Qt widgets with the `offscreen` platform.
External-terminal tests run the real Windows `ssh.exe`.

## What the suites cover

| Suite | Covers |
|---|---|
| `test_core.py` | Vault lock/unlock and key wiping, master-password change, CRUD and validation, no plaintext secrets in the database file, ciphertext tampering detected, migration from the 0.1 schema (with backup), newer schema refused, legacy vault copied not moved, settings validation, activity-log chain and tamper detection, portable backup round trip and tamper detection, 0.1 export import, snapshots and retention, importers (CSV/TXT/JSON/ssh_config) |
| `test_ssh.py` | Password auth with first-use host-key confirmation; declined, changed and replaced host keys; strict policy; wrong password; keys with/without passphrase and prompted passphrase; keyboard-interactive; unreachable host with retries; jump host; PTY shell with resize and env; SFTP; local and dynamic (SOCKS5) forwards; remote forward; `ssh.exe` with password via askpass; `ssh.exe` with key via the private agent (no key file on disk); `ssh.exe` rejects a changed host key; agent refuses a foreign process |
| `test_gui.py` | Lock screen (wrong and right password, events logged); every page builds; tray menu contents; integrated terminal end to end (colours, UTF-8, typing, Ctrl+C, resize → PTY window change, production banner, session end, reconnect, disconnect); failed connection reported; terminal emulator (scrollback, alternate screen, application cursor keys, bracketed paste, selection, 256/true colour); port-forward page start/stop with real traffic; SFTP page upload/download/mkdir; IPC launch policies and one-time tickets; IPC rejects a wrong token; IPC quit (used by the installer); server editor validation and save; CSV import wizard (mapping, preview, problems, source not auto-deleted); global hotkey parsing |
| `test_cli.py` | Command shims created, conflicts with existing commands skipped, foreign files untouched, cleanup; `sv list` / `sv ping`; `sv connect` refuses without a console when locked; **alias shim → sv → running app (IPC) → ssh.exe → server** end to end; `sv lock` reaches the app |
| `test_security.py` | After a full GUI session (password + passphrase key servers): no password, passphrase, note or key material anywhere in the data folder or new temp files, nor in the activity log; ssh command line and askpass environment carry no secret; host-key checking never disabled; secret clipboard cleared after the timeout and user's later clipboard untouched; tunnels default to loopback; IPC pipe user-only and token removed on exit |

## Packaged build checks (manual script, same PC)

Run against `dist\SSHVault` built by `packaging\build.ps1`, with an isolated data folder:

| Check | Result |
|---|---|
| `sv.exe --version`, `sv.exe list`, `sv.exe ping <alias>` | Passed |
| `sv.exe connect` with the vault locked and no app running, no console | Refused with a clear message (passed) |
| `SSHVault.exe --background` starts, answers IPC `ping` | Passed |
| Second `SSHVault.exe` launch exits and leaves the first running | Passed |
| `sv.exe lock` locks the running app | Passed |
| `SSHVault.exe --configure startup=off` | Exit code 0 (passed) |
| Portable ZIP: data folder created next to the exe, nothing in `%APPDATA%\SSHVault`; existing 0.1 vault copied and listed | Passed |

## Installer checks (scripted, same PC, Inno Setup 6.7.3)

`SSHVault-Setup-2.0.0.exe` run silently with the app's data redirected to a temp folder:

| Check | Result |
|---|---|
| Install: SSHVault.exe, sv.exe, uninstaller present; Start menu shortcut; uninstall entry "SSH Vault" | Passed |
| Installed `sv.exe --version` and `sv list` (existing vault readable) | Passed |
| No startup entry when the task is off | Passed |
| Upgrade while the app runs in the tray: setup closes it (`sv quit`) and upgrades | Passed (first attempt failed; fixed, see below) |
| Vault data kept after upgrade | Passed |
| Uninstall while the app runs: app closed, program folder, shortcut and uninstall entry removed, data kept | Passed |
| Tasks *startup* + *cli*: Run entry created, data `bin` folder appended at the end of the user PATH, shims written | Passed |
| Uninstall after those tasks: Run entry removed, user PATH byte-for-byte identical to before, shims removed | Passed |

Found and fixed during this test: with the original `AppMutex` setting, upgrading while SSH Vault ran in the tray
failed (silent mode exit code 1). Setup and uninstall now ask the running app to exit (with a confirmation in
interactive mode).

The interactive wizard pages and the "delete my data?" uninstall question were not clicked through (silent mode keeps
data by design).

## Not tested

See [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md#not-verified-on-this-build): interactive installer pages, CI run, Explorer restart, Windows 10, screen readers / high contrast, clipboard
history exclusion on the real Windows clipboard (the GUI tests use the offscreen platform).

## Full list

```
tests/test_cli.py::test_shims_created_conflicts_skipped_and_cleaned PASSED
tests/test_cli.py::test_sv_list_and_ping PASSED
tests/test_cli.py::test_sv_connect_without_app_refuses_non_interactive PASSED
tests/test_cli.py::test_alias_shim_end_to_end_through_running_app PASSED
tests/test_core.py::test_create_lock_unlock_wrong_password PASSED
tests/test_core.py::test_lock_wipes_key_buffer PASSED
tests/test_core.py::test_master_password_change PASSED
tests/test_core.py::test_crud_duplicate_alias_validation PASSED
tests/test_core.py::test_secrets_not_plaintext_on_disk PASSED
tests/test_core.py::test_tampered_ciphertext_detected PASSED
tests/test_core.py::test_migration_from_v1 PASSED
tests/test_core.py::test_newer_schema_refused PASSED
tests/test_core.py::test_legacy_vault_adopted_by_copy PASSED
tests/test_core.py::test_settings_persist_validate_reset PASSED
tests/test_core.py::test_activity_log_chain_detects_tampering PASSED
tests/test_core.py::test_portable_backup_roundtrip_and_tamper PASSED
tests/test_core.py::test_legacy_export_import PASSED
tests/test_core.py::test_snapshot_and_retention PASSED
tests/test_core.py::test_importers PASSED
tests/test_gui.py::test_lock_screen_and_unlock PASSED
tests/test_gui.py::test_tray_menu_lists_favorites_and_lock PASSED
tests/test_gui.py::test_integrated_terminal_session PASSED
tests/test_gui.py::test_failed_connection_is_reported PASSED
tests/test_gui.py::test_terminal_widget_emulation PASSED
tests/test_gui.py::test_tunnel_page_start_stop PASSED
tests/test_gui.py::test_file_transfers_page PASSED
tests/test_gui.py::test_ipc_launch_policies_and_tickets PASSED
tests/test_gui.py::test_ipc_rejects_wrong_token PASSED
tests/test_gui.py::test_server_editor_validates_and_saves PASSED
tests/test_gui.py::test_import_wizard_csv PASSED
tests/test_gui.py::test_parse_hotkey PASSED
tests/test_gui.py::test_ipc_quit_for_installer PASSED
tests/test_security.py::test_no_secret_on_disk_after_full_gui_use PASSED
tests/test_security.py::test_ssh_command_line_and_environment_carry_no_secret PASSED
tests/test_security.py::test_host_key_checking_never_disabled PASSED
tests/test_security.py::test_secret_clipboard_is_cleared_and_excluded_from_history PASSED
tests/test_security.py::test_tunnel_defaults_to_loopback_and_flags_exposure PASSED
tests/test_security.py::test_ipc_pipe_is_user_only_and_token_file_private PASSED
tests/test_ssh.py::test_password_auth_and_first_use_hostkey PASSED
tests/test_ssh.py::test_hostkey_declined_and_mismatch_rejected PASSED
tests/test_ssh.py::test_strict_policy_requires_known_key PASSED
tests/test_ssh.py::test_wrong_password PASSED
tests/test_ssh.py::test_key_auth_with_and_without_passphrase PASSED
tests/test_ssh.py::test_interactive_auth PASSED
tests/test_ssh.py::test_unreachable_and_retry PASSED
tests/test_ssh.py::test_jump_host PASSED
tests/test_ssh.py::test_shell_pty_resize_and_env PASSED
tests/test_ssh.py::test_sftp_transfer PASSED
tests/test_ssh.py::test_local_and_dynamic_forward PASSED
tests/test_ssh.py::test_remote_forward PASSED
tests/test_ssh.py::test_external_password_via_askpass PASSED
tests/test_ssh.py::test_external_key_via_private_agent_no_disk PASSED
tests/test_ssh.py::test_external_changed_hostkey_refused PASSED
tests/test_ssh.py::test_agent_rejects_foreign_process PASSED
```

## 2.1.0 — master password change (2026-12-11)

- Full suite from source: **62 passed** (211 s), plus `test_new_vault_requires_strong_master`, run with the GUI tests (22 passed).
- `tests/test_master_change.py`:
  - rotation: an old copy of the vault plus the old password can no longer decrypt current secrets; without rotation it can (documents why rotation is the default);
  - strong key-derivation profile, which is kept on the next change;
  - wrong current password, or the same password reused, changes nothing;
  - a simulated failure halfway through rolls back, and the old password and all secrets stay intact;
  - tampered key-derivation parameters are rejected;
  - strength policy;
  - dialog end to end: blocked for a weak password or a mismatch, slows down after wrong attempts, deletes the snapshot, clears the fields, and the activity log entry contains no secrets.
- Frozen build 2.1.0: `sv --version` reports 2.1.0, and the installer compiled. The frozen GUI was not smoke-tested, because the installed 2.0 app was running (single-instance) — not tested.

## 2.2.0 — resource optimization (2026-12-11)

- Full suite from source: **72 passed** (115 s). New `tests/test_resources.py` (9 tests) covers:
  - tray start builds no window, session manager or host-key store, and no auto-lock or reachability timer runs;
  - pages are built on first visit;
  - the window is released in the tray and rebuilt;
  - sessions survive a release and keep receiving output;
  - connections are freed and the liveness timer stops when the last session closes;
  - the auto-lock single-shot timer is aimed at the deadline;
  - scrollback is compact, bounded, copyable, and `ESC[3J` clears it;
  - hidden terminals don't blink or repaint;
  - SFTP read-ahead is bounded;
  - regression: a download never uses the shared SFTP client on the UI thread.
- Memory and CPU measurements: see [PERFORMANCE.md](PERFORMANCE.md). Built `SSHVault.exe` idle in the tray: 1.7 MB in Task Manager, 28.9 MB committed, 16 ms CPU in 120 s.
- Not tested: the 2.2.0 installer over the installed 2.1.0 copy on this PC (the installer compiled; upgrade not run).

## 2.3.0 — security audit (2026-12-11)

- Full suite from source: **100 passed** (58 s).
- New `tests/test_audit.py` (28 tests) covers findings SV-01 to SV-12. Run against the 2.2.0 code, 24 of them fail
  and one blocks on the old dialog; the remaining one checks that valid host names stay valid.
- pip-audit (OSV): no known vulnerabilities. Bandit: High 0, Medium 5 (false positives, triaged).
- Not run: Semgrep, gitleaks, fuzzing, lint/type checks; independent penetration test.
  Details: [security/AUDIT_REPORT.md](security/AUDIT_REPORT.md).

## 2.4.0 — Windows release checks (2026-12-13)

- Commit [d7f8cd9](https://github.com/ahjshine/ssh-vault/commit/d7f8cd9fcbf341086406e1f29c3839b70b7cfb7b).
  [Main CI](https://github.com/ahjshine/ssh-vault/actions/runs/49142123575) and
  [tag CI](https://github.com/ahjshine/ssh-vault/actions/runs/49142429339) each passed all **109 tests**.
  Both used Python 3.12.10 on Windows and `python -m pytest tests -v --junitxml=test-results.xml`.
  The tag run built the release with PyInstaller 6.22.3 and Inno Setup.
- The nine tests in `tests/test_access_controls.py` cover settings, direct and jump-host launch rules, single-use
  launch approvals, the absolute unlock timer, shared SSH / SFTP / tunnel expiry, lock and disconnect, late
  handshakes, cancellation during host trust and verified JSONL export.
- Additional macOS check with Windows-specific UI hooks stubbed and Qt offscreen: 29 selected tests passed.
  Windows CI is authoritative for the native integrations.
- `bandit -r sshvault` reported the same 41 findings as the baseline, with no new findings by file, ID or
  description. A `detect-secrets scan --all-files` source scan excluded dependency, build and cache directories
  and package-lock.json. Reviewed 14 matches across labels, synthetic fixtures and the published installer hash.
  `pip-audit --no-deps --disable-pip` found no known vulnerabilities in the 15 pinned application and packaging
  dependencies checked in the isolated macOS environment. This was a point-in-time check of that environment.
- Downloaded the unsigned setup EXE, portable ZIP and checksum manifest from the draft and the public release.
  Verified matching bytes, SHA-256, PE headers, ZIP integrity, portable marker and both executable entries.
  The Windows installer wizard, upgrade over an existing Windows installation and interactive use of the
  packaged GUI were not exercised for this release.
- The v2.4.0 release action initially created an empty draft. The packages were recovered from the tagged
  Windows job and uploaded after matching both the CI log and its checksum file. [The workflow correction](https://github.com/ahjshine/ssh-vault/commit/ba5662f2e1cb647339767ac8de3716ff3b14a1f9)
  uses the downloaded artifact paths under `dist/` and checks the manifest before submitting a draft.
  The new verification step passed against the downloaded artifact and rejected a mismatched version locally.
  Its first tag-triggered execution is pending the next release.
