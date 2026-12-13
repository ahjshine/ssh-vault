# SSH Vault — User Guide

Everything here is done in the app window. No terminal knowledge is needed.

## 1. First start

1. Open **SSH Vault** from the Start menu.
2. Choose a **master password** (at least 8 characters) and type it twice. It encrypts every saved password and key.
   **It cannot be recovered.** If you forget it, your saved servers are lost unless you have a backup and its password.
3. You land on **Overview**.

If you used SSH Manager 0.1 before, your servers are already there: unlock with your old master password.

## 2. Add a server

1. Click **Add server** (or press **Ctrl+N**).
2. Fill in **Name** (e.g. *Production API*), **Host** (name or IP), **Port** and **Username**.
   The **Command** is filled in from the name; it is the short name used by Quick Connect and the optional terminal command.
3. Under **Sign-in** choose:
   - **Password** — type it. Use the eye button to check it (asks for your master password).
   - **Private key** — drag the key file onto the box, or click *Choose file…*. If the key has a passphrase, type it.
     The key is copied into the vault; you may delete the original file afterwards.
   - **SSH agent** — uses keys loaded in the Windows OpenSSH agent. Nothing is stored.
   - **Ask every time** — nothing is stored; you are asked when connecting (also for one-time codes).
4. Optional sections (click to open):
   - **Details**: environment (production/staging/…), tags, description, colour, favorite, encrypted notes.
   - **Connection**: timeout, keepalive, retries, **jump host** (connect through another saved server), host-key policy.
   - **Terminal and session**: open in the integrated or an external terminal, font size, start folder, commands to run
     after login, environment variables.
   - **Port forwarding**: forwards that belong to this server.
5. Click **Add server**.

## 3. Connect

- **Double-click** a server (or select it and press Enter).
- **Quick Connect**: press **Ctrl+Alt+S** anywhere in Windows (or Ctrl+K in the window, or the tray menu), type a few
  letters, press Enter. **Shift+Enter** opens it in an external terminal.
- From the **tray icon** (notification area): *Favorite Servers* and *Recent Connections*.

The first time you connect to a server, SSH Vault shows its **fingerprint** and asks you to trust it. If a server's
identity later changes, the connection is **blocked** and you see the old and new fingerprints; you can replace the
trusted key only after ticking that you verified it.

## 4. The terminal

Each connection opens a tab on **Active Sessions**.

| Action | How |
|---|---|
| Copy | Select with the mouse, then **Ctrl+Shift+C** or right-click > Copy (double-click selects a word) |
| Paste | **Ctrl+Shift+V**, **Shift+Insert**, right-click > Paste or middle-click |
| Scroll back | Mouse wheel or **Shift+PgUp / Shift+PgDn** |
| Interrupt | **Ctrl+C** (goes to the server, as do all Ctrl+letter keys) |
| Next / previous tab | **Ctrl+PgDn / Ctrl+PgUp** |
| Close tab | **Ctrl+Shift+W** or the tab's × |

Production servers show a red **PRODUCTION** banner. When a session ends, the tab stays open with a **Reconnect** button.
The list on the left shows every connection, its state, how long it has been connected and how many tabs and
forwards it has; use *Disconnect* to close everything for a server.

Prefer Windows Terminal or PowerShell? Right-click a server > **Connect in external terminal**, or make it the default
in *Settings > Connections* (or per server). Passwords and keys are handed over without appearing on any command
line or in any file.

## 5. Manage servers

On **Servers**: search box, environment and tag filters, sort, and two views (grouped list / compact table).
Right-click a server for Connect, Browse files, **Test connection**, Edit, **Duplicate**, Favorites, Copy password
(cleared from the clipboard after 20 s), Copy address, Delete. Select several (Ctrl/Shift+click) to **Edit selected**
(environment, tags, username, port, favorite) or **Delete selected**.

## 6. File transfers

**File Transfers**: pick a server and click *Connect*. Left is this PC, right is the server.

- Upload: drag files from the left pane or from Explorer onto the right pane, or select and click **Upload →**.
- Download: drag from the right pane to the left, or select and click **← Download**.
- Folders are copied with their contents. Each transfer shows progress and can be cancelled.
- Right-click on the server side for New folder, Rename, Permissions (e.g. 644, 755) and Delete.

## 7. Port forwarding

**Port Forwarding** > **Add forward**, choose the server, then:

- **Local** — reach a service on/through the server from this PC (e.g. database on `127.0.0.1:5432`).
- **Remote** — let the server reach a service on this PC.
- **Dynamic** — a SOCKS proxy through the server.

Forwards listen on `127.0.0.1` (this PC only) unless you type another address; a warning appears if other devices on
your network could use it. Select a forward and click **Start / Stop**. Tick *Start automatically* to start it each
time you connect to that server.

## 8. Lock, tray and startup

- **Lock vault**: sidebar button, **Ctrl+L**, or tray > Lock Vault. Open sessions stay connected by default.
  Unlock again to use saved credentials.
- The vault locks automatically after 15 minutes without keyboard/mouse activity and when you lock Windows
  (*Settings > Security*).
- Closing or minimizing the window keeps SSH Vault in the tray. Use tray > **Exit** to quit.
- *Settings > General > Start SSH Vault when I sign in* starts it in the tray, locked. The status line shows whether
  Windows will really run it (e.g. if it was turned off in Task Manager > Startup apps) and offers **Repair**.

## 8a. Change the master password

*Settings > Security > Change master password…*

1. Type your current password, then the new one twice. The meter shows its strength; the button is available only for
   a strong password (at least 12 characters — four unrelated words work well).
2. Keep **Re-encrypt all secrets with a new key** ticked (recommended).
3. Optionally tick **Stronger protection against password guessing** (unlocking then takes about a second).
4. If offered, tick **Delete older vault copies** to remove automatic snapshots that still open with the old password.
5. Click **Change password**, then create a new backup when asked.

After two wrong current passwords you must wait a few seconds before trying again.

## 8b. Access controls

Open **Settings > Security**. Each new limit is off by default. Pick a duration between 1 and 1,440 minutes.
- **Maximum time unlocked** counts from unlock, even while you are active. The earlier of this deadline
  and your existing inactivity limit locks the vault.
- **Integrated session limit** starts when authentication succeeds. Opening another tab, SFTP view or
  forward reuses the same connection and time remaining. At expiry the connection closes, including its
  transfers and forwards. Reconnect to start a new session. Changes apply to new connections.
- Turn on **Disconnect integrated sessions when the vault locks** to close them on every lock. For a
  one-time disconnect use the tray's **Lock and disconnect…** or `sv lock --disconnect`, even if already locked.
  Save your work first. A transfer interrupted by disconnect can leave a partial file.

For a shorter limit, edit the server and expand **Connection**. The shortest enabled limit across global
settings, the target and its jump hosts wins. For example, a 60-minute global limit, a 30-minute server
limit and a 15-minute jump host limit give you 15 minutes.

Enable **Block external terminals and sv for this server** to keep launches inside the app. This also
blocks an external launch through a restricted jump host. Existing OpenSSH processes run independently.
Local controls cannot revoke a remote credential or stop someone who controls your Windows account from
changing these settings. [See the comparison with centrally managed access](HASHICORP_COMPARISON.md).

## 9. Terminal commands (optional)

*Settings > Command line > Enable terminal commands* lets you type a server's command (e.g. `webserver`) in PowerShell,
Command Prompt, Windows Terminal or Git Bash. Open a **new** terminal window afterwards. Also available: `sv list`,
`sv ping`, `sv lock`, `sv unlock`, `sv open`, `sv quit`.

- If SSH Vault is running, it supplies the login (asking you to unlock if needed).
- If it is not running, the terminal asks for the master password once for that connection.
- *Settings > Security > Terminal commands may use the unlocked vault*: Yes / Ask me each time / No.
- Names that already exist on your PC (e.g. `hostname`) are skipped and listed as conflicts; nothing is overwritten.
- **Repair / regenerate** fixes missing commands; turning the option off removes them all.

## 10. Import, backup and restore

- **Import**: *Servers > Import…*. Choose a CSV, TXT, JSON, `~/.ssh/config` or backup file. For CSV you match columns to
  fields. A preview shows every server with its status (ready, problem, already exists); untick what you don't want,
  edit cells if needed, choose what happens with existing commands (skip / replace / keep both), then **Import**.
  After importing a plain-text file you can delete it; note that on SSDs a normal delete cannot guarantee the data is
  unrecoverable.
- **Backup**: *Settings > Backups > Create backup…*. Choose a backup password. The `.vault` file contains servers,
  secrets, trusted host keys and (optionally) preferences, encrypted, and is verified after saving. Use it to move to a
  new PC.
- **Automatic snapshots** (weekly by default, 10 kept) are copies of the encrypted vault in the backup folder.
- **Restore**: *Restore from file…* or double-click a snapshot. Enter the password, check the preview (integrity is
  verified), choose how to handle existing servers, click **Restore**. A snapshot of your current vault is taken
  first, so you can undo a restore.

## 11. Activity

**Activity** lists connections, failures, unlocks, changes, imports and backups (never passwords or command output).
**Verify integrity** checks for edits or removals inside the local chain.
**Export redacted…** verifies the entire log and writes a new JSON Lines file, even when the view is filtered.
It keeps the time, level, event type and a randomised label per server. The same server gets a different label
on each export. No aliases or free-text details are included. Timing can still reveal patterns.
Choose a new filename. If verification fails, investigate the original log before sharing anything.
**Full CSV (sensitive)…** includes aliases and details. Review it before sharing.

## 12. Settings overview

General · Appearance (light/dark/system, accent, text size, density, animations) · Connections (defaults, external
terminal, automatic forwards, background reachability checks) · Terminal (colour scheme, font, size, scrollback) ·
Security (auto-lock, lock with Windows, clipboard clearing, master password) · Host keys (view/forget trusted
servers) · Command line · Backups · Shortcuts (with conflict detection) · Advanced (data folder, move vault,
diagnostics, reset preferences, reset application) · About (version and open-source licenses).

## 13. Uninstall

*Settings > Apps > Installed apps > SSH Vault > Uninstall*. You are asked whether to keep your data (default) or
delete it. If SSH Vault is running, setup and uninstall close it first (after asking). Terminal commands and
the startup entry are always removed. Upgrading keeps your data.
