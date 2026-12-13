# Security

## Threat model

Protects saved credentials against: someone who copies your files or backups, other Windows users on the same PC,
casual access to an unlocked-but-unattended PC (auto-lock), man-in-the-middle attacks on SSH (host keys), and
accidental exposure through logs, command lines, temp files, clipboard history or network-exposed forwards.

Does **not** protect against malware running as your Windows user while the vault is unlocked (it can read process
memory or the clipboard), a compromised server, or a forgotten master password (there is no recovery).

## Vault encryption

- Master password → **Argon2id** (64 MiB, 3 passes, 4 lanes, random 16-byte salt) → key-encryption key.
- A random 256-bit **data key** encrypts each secret with **AES-256-GCM** (unique 96-bit nonce per value, field-specific
  associated data). The data key is stored wrapped by the key-encryption key, so changing the master password
  re-wraps one key instead of re-encrypting everything.
- Encrypted: passwords, private keys, key passphrases, notes, post-login commands, environment variables.
- Plain text (so the app and `sv list` work while locked): name, command, host, port, username, sign-in type,
  description, environment, tags, colour, favorite, options, timestamps, port-forward definitions, activity log.
- Tampering with ciphertext is detected (GCM authentication); a wrong password is reported without revealing anything.
- SQLite `secure_delete` overwrites deleted records inside the database file.

## Changing the master password

*Settings > Security > Change master password…* requires the current password (attempts slow down after mistakes)
and a new password that passes the strength policy (12+ characters; not common, not a run, not containing the app,
user or server names, not a variation of the current password). By default it then:

1. generates a **new data key** and re-encrypts every stored secret with it, inside one SQLite transaction;
2. wraps the new key with the new password using a fresh salt (optionally the *strong* Argon2id profile:
   256 MiB, 4 passes);
3. verifies that the new password opens the new key and the new key opens every secret **before** committing;
4. checkpoints the write-ahead log so old ciphertext does not linger there (`secure_delete` overwrites freed pages).

If anything fails, nothing changes and the old password keeps working. Without rotation (optional), an older copy of
the vault plus the old password would still yield the data key that decrypts today's secrets; with rotation it does
not. Snapshots and the pre-upgrade backup remain openable with the old password, so the dialog offers to delete them.
Exported `.vault` backups are protected by their own backup password and are unaffected.

## Locking and secret lifetime

- Locked = the data key is not in memory. It is held in a `bytearray` that is overwritten on lock. Python cannot
  guarantee that no other copies exist (immutable `bytes` objects, the garbage collector, swap), so this is
  **best-effort zeroization**, not a guarantee.
- Auto-lock after inactivity (Windows idle time), on Windows lock / user switch, via `sv lock`, tray or Ctrl+L.
  The optional maximum unlock time also applies during continuous activity. Locking clears one-time launch
  approvals. Expired, reused or mismatched approvals are refused even when direct CLI access is allowed.
- Established sessions stay open by default. Enable disconnect on lock or run `sv lock --disconnect` to
  drop integrated transports, including their forwards and SFTP. Pending handshakes discard late results.
  Local timers run in the app event loop. Sleep, suspension or a stalled process can delay enforcement.
  External clients and remote jobs are outside this control.
- The shortest enabled integrated connection limit across all hops applies at authentication. Integrated-only
  server preferences are checked before the app or standalone CLI releases credentials to external launches.
  These are user-editable guardrails. They cannot provide central authorization, prevent owner access to a
  saved secret, or revoke separate copies of keys or passwords.
- **No persistent unlock cache.** Version 0.1 kept a DPAPI-protected session key on disk; 2.0 removed it. The CLI uses
  the running app over access-controlled IPC (see Architecture) or asks for the master password itself.
- Windows Hello unlock is **not implemented** (see Known limitations). A Windows PIN is never used as a substitute.

## Never

- No secret is written to settings, logs, the activity log, temp files or crash output (tested: `tests/test_security.py`).
- No secret is passed on a command line or in an environment variable. `ssh.exe` receives passwords through
  `SSH_ASKPASS` (answered over a one-time HMAC-authenticated loopback channel) and keys through a private in-memory
  agent; decrypted keys are never written to disk.
- Host-key checking is never disabled: unknown keys require confirmation (or are rejected under the *strict* policy);
  changed keys are rejected unless you explicitly confirm a replacement after verifying it.

## Clipboard

Copied passwords are marked so Windows does not keep them in clipboard history or sync them, and are cleared after
20 seconds (configurable) unless you copied something else meanwhile. Revealing or copying a password asks for the
master password (configurable).

## Activity log

Each entry is chained with HMAC-SHA256 using a random key protected by DPAPI for your Windows account. *Verify
integrity* detects edited or deleted entries in the middle of the log. Limitation: software running as your user can
unprotect the key and rewrite the whole chain or cut off the newest entries.

Redacted JSONL export checks the same rows it exports against the local chain. Server labels are truncated
HMAC-SHA256 values with a fresh random key for each export. The key is discarded. The export omits free text,
raw aliases and the local MACs. It retains timestamps and cannot be independently verified as a signed record.

## Terminal commands and IPC

- Shims are written only to SSH Vault's own folder, which is appended to the **end** of your user PATH. Names that
  already exist elsewhere on PATH are skipped and reported; files SSH Vault did not create are never touched.
- The named pipe accepts only your Windows user; each request must carry the random token from your private data
  folder. Policy *Ask me each time* / *No* is available in Settings > Security.

## Port forwarding

Forwards bind to `127.0.0.1` unless you choose another address; the UI warns when a forward is reachable from other
devices. Ports already in use are reported instead of silently failing.

## Backups and import

`.vault` backups are encrypted with a separate password (Argon2id + AES-256-GCM, header authenticated) and verified
after writing. Restores take a snapshot first. Imported plain-text files are never deleted automatically; the import
wizard offers deletion and explains that SSDs cannot guarantee secure deletion.

## Distribution

Builds are **not code-signed**; SmartScreen warns on first run. Verify downloads against `SHA256SUMS.txt`. The app
makes no network connections other than the SSH connections and reachability checks you start.
