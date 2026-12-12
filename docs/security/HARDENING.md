# Hardening guide — SSH Vault 2.3.0

The defaults are secure for a single-user PC. These settings tighten them further. The trade-off is listed with
each one.

| Setting | Where | Default | Tighter | Cost |
|---|---|---|---|---|
| *Terminal commands may use the unlocked vault* (`sv`, aliases) | Settings > Security | Allow | **Confirm** or **Deny** | With *Allow*, any program running as you can read a server's credentials through `sv` while the vault is unlocked. *Confirm* asks each time |
| Auto-lock | Settings > Security | 15 min | 1–5 min | Unlock more often |
| Lock when Windows locks | Settings > Security | On | — | — |
| Clipboard clear after copying a password | Settings > Security | 20 s | 10 s | — |
| Key derivation | Change master password > *Stronger protection* | Standard (64 MiB) | Stronger (256 MiB) | Unlock takes about 1 s and briefly uses 256 MiB |
| Host key policy | Server editor > *Host key* | Ask on first use | **Strict** (key must already be trusted) | Trust the key first: connect once and verify the fingerprint, or restore host keys from a `.vault` backup |
| Auto-start port forwards | Settings | On | Off | Start forwards manually |
| Close idle connections | Settings | On | — | — |

## Recommendations

- Compare the fingerprint on first connection with one obtained out of band, e.g. `ssh-keygen -lf
  /etc/ssh/ssh_host_ed25519_key.pub` run on the server console.
- Prefer Ed25519 keys protected by a passphrase. Remove the original key file yourself after importing it; SSH Vault
  never deletes it.
- Keep forwards on `127.0.0.1`. SSH Vault asks before a forward listens on any other address.
- Store `.vault` backups somewhere other than the PC, and use a backup password different from the master password.
- Use BitLocker. Windows can write process memory to the page file or a crash dump, and Python cannot reliably
  erase copies of secrets (see KNOWN_LIMITATIONS).

## Legacy servers

The integrated terminal refuses servers that offer only CBC/3DES ciphers or MD5/SHA1-96 MACs. For such a system,
set the server's connection method to **External terminal**. Windows' `ssh.exe` then applies its own algorithm
policy, and you can add options for that one connection, e.g. `sv connect old-box -o Ciphers=+aes128-cbc`. That
is an explicit, per-use decision.

## Not applicable

There is no cloud sync, telemetry, crash upload or auto-update, so there is nothing to disable. Updates are
installed manually. Check the SHA-256 of a downloaded installer against `SHA256SUMS.txt` before running it.
The installer is **not code-signed**.
