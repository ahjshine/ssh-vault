# Security release checklist

Run for every release. Record the results in AUDIT_REPORT.md or TEST_RESULTS.md: actual commands, actual results,
no estimates.

## Code and tests

- [ ] `python -m pytest tests -q`: all pass. This includes `test_audit.py`, `test_security.py` (no secrets on disk, in
      logs, settings, command lines, environment) and `test_ssh.py` (host-key handling).
- [ ] New security-relevant code paths have a regression test that **fails on the previous version**.
- [ ] No new `subprocess` call uses `shell=True`, and no untrusted value starts an argument with `-`.
- [ ] No new rich-text (`QLabel`/`QMessageBox`) string contains server- or import-supplied text without `html.escape`.
- [ ] Host-key verification still happens before authentication, and no code path calls `trust()` without a prompt.
- [ ] `DISABLED_ALGORITHMS` unchanged, or any change justified.

## Dependencies and supply chain

- [ ] `pip-audit` (or OSV) on the pinned environment. Review advisories for paramiko, cryptography, PySide6 and pyte.
- [ ] `bandit -r sshvault`; every new finding is triaged.
- [ ] Secret scan of the source tree (e.g. gitleaks) shows only synthetic test fixtures.
- [ ] Python and PyInstaller versions recorded. `cryptography`'s bundled OpenSSL is current.

## Build and distribution

- [ ] Built from a clean tree with `packaging/build.ps1`. `SHA256SUMS.txt` regenerated and published with the files.
- [ ] Installer signed with the code-signing certificate, **or** release notes state clearly that it is unsigned.
- [ ] Smoke test of the built executable: tray start, unlock, integrated connect to a local test server,
      external terminal connect, SFTP up/down, lock.
- [ ] Upgrade over the previous version keeps `vault.db` unchanged (hash before and after).

## Documentation

- [ ] CHANGELOG lists security fixes with severity and required user action.
- [ ] Residual risks in AUDIT_REPORT.md are still accurate.
