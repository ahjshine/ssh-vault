# Migrating from SSH Manager 0.1

## What happens automatically

On the first start of SSH Vault 2.x with the default installed data folder

1. If `%APPDATA%\SSHManager\vault.db` exists and SSH Vault has no vault yet, it is **copied** (never moved) to
   `%APPDATA%\SSHVault\vault.db`. The 0.1 file is not modified.
2. The copy is upgraded from schema 1 to 2. Before upgrading, a copy is saved as `vault.db.pre-v2.bak`.
   `.pem` servers become *Private key* servers; all passwords and keys keep their encryption.
3. You unlock with your **existing master password**. A message confirms that your servers were copied.

0.1 exports (`.sshmgr` files) can be restored with *Settings > Backups > Restore from file…* or the import wizard.

## Differences that matter

| 0.1 | 2.x |
|---|---|
| `ssh-mgr` command, aliases always installed | Optional terminal commands, off by default (*Settings > Command line*) plus the `sv` tool |
| Unlock cached on disk with DPAPI (`session.bin`) | Removed. The running app holds the unlocked vault; terminals ask it over a private channel |
| `.pem` key written to a temp file while connecting | Keys stay in memory (private SSH agent) |
| tkinter window | Full desktop app with tray, integrated terminal, SFTP, port forwarding |

## Removing 0.1

When the 0.1 commands are still installed, *Settings > Command line* shows **Remove old SSH Manager commands**. It
removes the old PATH entry, command shims, `.bashrc` block, Start menu shortcut, unlock cache and program folder
(`%LOCALAPPDATA%\SSHManager`). The old vault file in `%APPDATA%\SSHManager` is **kept**; delete it yourself when you no
longer need it.

If you enable SSH Vault's terminal commands while the 0.1 commands are still installed, the 0.1 folder comes first on
PATH, so a command such as `webserver` still runs the 0.1 version until you remove it.

## Going back

SSH Vault never changes the 0.1 vault, so 0.1 keeps working with its own file. Servers added in 2.0 are not visible in 0.1.
