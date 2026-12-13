# Known limitations (2.2.0)

## Not implemented

- **Windows Hello unlock.** Doing it properly needs a Hello-protected key (Windows Hello / `KeyCredentialManager`
  or a TPM-bound key wrapping the vault key) and has not been built or tested. The vault is unlocked with the master
  password only. A Windows PIN is never used as a substitute.
- **Code signing.** Installer and executables are unsigned; SmartScreen warns on first run.
- **Keyboard-interactive one-time codes in the external terminal path**: when connecting through `ssh.exe`, the
  askpass helper answers only the saved password. Servers that ask for a one-time code work in the integrated
  terminal (*Ask every time* or the extra prompt), or by choosing *Ask every time* and letting `ssh.exe` prompt.
- **PuTTY `.ppk` keys** are not accepted; convert them with PuTTYgen (*Conversions > Export OpenSSH key*).
- **Mouse reporting** inside full-screen terminal apps (clicking in htop/mc) is not forwarded; keyboard works.

## Behaviour to know

- **Environment variables** set on a server are sent only by the integrated terminal (as SSH `env` requests; most
  servers accept only names listed in `AcceptEnv`). External terminals do not get them.
- **Locking** keeps sessions open by default. Optional time limits and disconnect on lock apply only to
  integrated connections. External OpenSSH sessions and remote processes can continue after a local lock.
  Disconnect may leave partial file transfers. See [access controls](USER_GUIDE.md#8b-access-controls).
- **Memory zeroization is best effort.** Python may keep copies of secrets in memory until they are reused.
- **Activity log integrity**: detects edits and deletions in the middle of the log, not a full rewrite by software
  running as your own user, and not removal of the newest entries.
- **Password strength** is estimated offline from length, character variety, a short built-in list of common
  passwords and patterns; it cannot know whether you reuse the password on other sites.
- **Existing vaults** created with a weaker master password are not forced to change it.
- **Memory floor**: Python and Qt themselves commit about 21 MB before any SSH Vault code runs, so committed memory
  in the tray stays around 29 MB even though Task Manager shows about 2 MB after the startup trim (see
  [PERFORMANCE.md](PERFORMANCE.md)). Unlocking briefly uses 64 MiB more (256 MiB with *stronger protection*) for
  Argon2id; that is the point of the key derivation and is released immediately.
- **Committed memory after heavy use** stays higher (about 80 MB after three sessions and a large transfer were
  closed) because Python's and the C runtime's heaps keep freed memory for reuse; Task Manager shows about 2 MB.
- **Large scrollback settings** cost about 0.4 KB per line per terminal: the default 5,000 lines is about 2 MB, the
  maximum 100,000 lines about 40 MB per open terminal.
- **Reopening the window from the tray** after it was released rebuilds it (a fraction of a second); the page you
  were on and scroll positions are not kept, but open terminals are.
- **Moving the vault** (*Settings > Advanced*) copies it and keeps the old file; delete the old file yourself.
- **Theme changes**: some icons keep their old colour until SSH Vault is restarted.
- **Terminal emulation** uses pyte (VT100/xterm subset). Common programs (bash, vim, htop, less, tmux, top) work; rare
  escape sequences may be ignored. Wide characters are supported; some complex emoji sequences may not line up.
- **Terminal commands** take effect in terminal windows opened after enabling them.
- **Portable mode** still adds the startup entry or PATH entry if you turn those on; the ZIP itself changes nothing
  on the PC.

## Not verified on this build

- Recovery of the tray icon after **Explorer restarts** relies on Qt's handling of the `TaskbarCreated` message and was
  not tested (restarting Explorer was avoided on the development PC).
- The **installer** was built and tested in silent mode (install, upgrade while running, uninstall, tasks); the
  interactive wizard pages were not clicked through. The CI workflow has not been run yet (no repository was pushed).
- **High-contrast mode** and screen readers were not tested beyond accessible names on controls.
- Windows 10 was not tested; development and tests ran on Windows 11.
