# Incident response — SSH Vault

## A. You think your PC, vault file or a backup may be compromised

1. **Lock the vault** (tray > Lock, or `sv lock`) and disconnect sessions.
2. If malware is suspected, **assume every secret the vault held while unlocked is exposed.** Encryption at rest does
   not protect against code running as you while the vault is unlocked.
3. From a clean device, **rotate credentials** on every server, starting with production and jump hosts:
   - change passwords;
   - remove the old public key from `~/.ssh/authorized_keys` and deploy a new key;
   - revoke agent-forwarded or other keys you no longer use.
4. Review the servers' `auth.log` / `journalctl -u ssh` for logins you did not make.
5. Change the master password with *new data key* (the default). Old backups keep the old password: delete
   copies you no longer control.
6. Check SSH Vault's **Activity** page for unexpected `cli_access`, `connect` or `hostkey_trusted` entries.

## B. "Server identity changed" warning

1. Do **not** replace the key. Click **Don't connect**.
2. Ask the server's administrator whether the server was reinstalled or its keys were rotated. Get the new
   fingerprint through another channel.
3. Only if it matches, connect again, tick the confirmation and replace the key.
4. If it does not match, treat the network path as hostile (step A.3 for any credential typed since the warning).

## C. A vulnerability in SSH Vault is reported

1. Acknowledge within 5 working days. Reproduce with synthetic credentials on a disposable server only.
2. Assign a severity using the register format in AUDIT_REPORT.md. Write a failing regression test first.
3. Fix with the smallest change, run the full suite and [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md), then release.
4. Publish the fix with a description of the affected versions and of any action users must take (e.g. rotating
   credentials). Credit the reporter if they agree.

## D. Lost master password

There is no recovery by design. Restore from a `.vault` backup whose password you know, or re-enter the servers.
