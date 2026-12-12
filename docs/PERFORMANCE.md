# Performance and resource use

SSH Vault runs all day in the notification area, so memory and CPU at rest are design requirements.
Everything below was measured on the development PC (Windows 11 Pro 26200, 64-bit) on 2026-12-11. Commands to
reproduce are at the end.

## Budgets and results

**Memory columns:**
- **Task Manager** is the private working set: the "Memory" column in Task Manager, and the number the budgets are judged against.
- **Committed** is private bytes: memory reserved by the process, including pages Windows has moved out of RAM.

All numbers include every child process. The integrated client starts no child processes; the external terminal is ssh.exe in its own console window and is not counted.

### Built app, idle in the tray (measured from outside, `measure_idle.py`, 20 s settle, 120 s window)

| Build | Processes | Task Manager | Committed | CPU in 120 s |
|---|---:|---:|---:|---:|
| **2.2.0 `SSHVault.exe --background`, vault locked** | 1 | **1.7 MB** | **28.9 MB** | **16 ms (0.0006 %)** |
| 2.1.0 (before), same method, run from source | 2¹ | 78.9 MB | 83.9 MB | 16 ms in 60 s |

¹ venv launcher plus interpreter, about 1 MB for the launcher. The 2.1.0 executable could not run beside the installed
copy: it used one lock for all copies.

### Scenarios (`bench_memory.py`, the real app driven in-process on the Windows platform)

The local test SSH server runs in a separate process and is excluded. The peak is sampled every 50 ms.

| # | Scenario | Budget | Task Manager | Committed | Peak (Task Manager / committed) |
|---|---|---:|---:|---:|---:|
| 1 | Tray, locked, 4 s after start | 30 MB | 30.4 MB | 33.9 MB | 30.4 / 33.9 |
| 1b | Tray, locked, after the start-up trim (10 s) | 30 MB | **1.6 MB** | 33.9 MB | |
| 2 | Unlock + window open (Overview) | 70 MB | 28.7 MB | 47.0 MB | 67.7 / 98.2² |
| 2b | Window open, every page visited | 70 MB | **43.5 MB** | 62.1 MB | 43.5 / 62.1 |
| 2c | Window closed to the tray (no sessions; window released) | 30 MB | **1.9 MB** | 53.5 MB | |
| 3 | One integrated SSH session | 90 MB | **57.0 MB** | 82.5 MB | 57.0 / 82.5 |
| 4 | Three sessions, each after 20,000 lines of coloured output | 120 MB | **63.1 MB** | 88.5 MB | 67.9 / 92.1 |
| 5 | Three sessions + local forward + 32 MB SFTP upload and download | 150 MB | **67.6 MB** | 89.8 MB | 67.6 / 89.9 |
| 6 | Window closed to the tray, three sessions still connected | — | **3.0 MB** | 89.8 MB | |
| 7 | Everything closed, vault locked, in the tray | 30 MB | **1.8 MB** | 82.4 MB | |

² The unlock peak is Argon2id's 64 MiB working memory (by design; 256 MiB with *stronger protection*). It is freed
as soon as the key is derived.

All Task Manager budgets are met. Idle CPU is effectively zero: 16 ms in two minutes, and the remaining wake-ups are
the hourly backup check and Windows' own messages.

Before this work, scrollback alone would have exceeded the session budgets: pyte's history cost 87 MB per terminal
at the default 5,000 lines, so about 260 MB for three sessions. It now costs about 2 MB per terminal.

## Architecture evaluation

Before changing anything, the Python implementation was compared with lightweight native options by building the
smallest tray app each one allows. Each probe has the same idle duties: tray icon, tooltip, right-click menu,
hidden window and message loop. Each was measured idle in the tray with `packaging/measure_idle.py` (15 s settle,
60 s window).

| Runtime | Task Manager | Committed | Idle CPU (60 s) | Source |
|---|---:|---:|---:|---|
| Rust, pure Win32 (no crates) | 1.0 MB | 1.5 MB | 0 ms | `packaging/arch_probes/tray_win32.rs` |
| C# / .NET Framework 4.8 WinForms | 4.6 MB | 21.7 MB | 0 ms | `packaging/arch_probes/tray_winforms.cs` |
| Python 3.15 + Qt 6 (PySide6), empty `QApplication` | 17.7 MB | 21.2 MB | — | `packaging/bench_memory.py` (import breakdown) |
| SSH Vault 2.1.0 (Python + Qt), before this work | 78.9 MB | 83.9 MB | 16 ms | 2.1.0 source, same method |
| SSH Vault 2.2.0 (Python + Qt), after this work (built exe) | 1.7 MB | 28.9 MB | 16 ms / 120 s | `measure_idle.py` |
| Electron / Tauri (WebView2) | not measured | | | excluded: a browser runtime starts several processes (browser, GPU, renderer); against a 30 MB tray budget that alone is disqualifying |

**Decision: keep Python + Qt and restructure it to work on demand.**
- After the changes it meets every budget, and its idle CPU is zero.
- The security-critical code stays the code that is already reviewed and tested: the vault format, Argon2id/AES-GCM handling, host-key policy, IPC authentication and askpass/agent.
- A full native rewrite (Rust or C++) would reach roughly 1–5 MB idle. It would mean re-implementing and re-verifying SSH, SFTP, tunnels, terminal emulation and the vault. That is a large risk to security and stability in exchange for memory that is already inside the budget.
- .NET WinForms has a low idle floor but needs a .NET SSH and terminal stack, so it has the same rewrite cost.

The one target not met is the *preferred* idle target of under 20 MB if it is read as committed memory. On the
Task Manager figure it is met (1.7 MB). Python and Qt alone commit about 21 MB before any app code runs. See
"Deviations".

## Deviations (unavoidable, documented)

1. **Committed memory in the tray is about 29 MB, not under 20 MB.**
   - Python and Qt commit about 21 MB before any SSH Vault code runs. The budget is met on the Task Manager figure (1.7 MB).
   - The startup trim lets Windows take back pages that are no longer used. It does not reduce what the process has reserved; touched pages come back on demand, the same treatment Windows gives minimized programs.
   - Getting under 20 MB committed would need the native rewrite weighed above.
2. **Committed memory does not fall back after heavy use.**
   - After the window, three sessions and a 32 MB transfer have been closed, Task Manager shows 1.8 MB but committed memory stays at about 82 MB.
   - Python's and the C runtime's heaps keep freed blocks for reuse instead of returning them to Windows, and fragmentation prevents compaction.
   - This memory is not in use. Windows pages it out because nothing touches it, but it counts toward the system commit charge until SSH Vault exits.
   - Restarting the process to shed it would lose the unlocked state and open sessions, so it was not done.
3. **Unlocking briefly needs 64 MiB, or 256 MiB with *stronger protection*.** This is Argon2id's memory hardness, the property that makes password guessing expensive. It was not weakened.
4. **Opening the window costs about 30–45 MB** while it is open (Qt widgets, fonts, style). It is released 10 s after the window goes back to the tray.

## Bug found by the benchmark

Starting a download while the remote file list was refreshing could **freeze the window forever**. This was
already present in 2.1.0. `download_paths` called `stat()` on the UI thread with the same paramiko SFTP client the
listing thread was using, and that client is not safe for concurrent requests. The download now decides between
file and folder in its own worker thread with its own client, and the listing after a remote operation runs under
the client's lock. Covered by `test_download_never_uses_the_shared_sftp_client_on_the_ui_thread`.

## What was changed

| Area | Before | After |
|---|---|---|
| Start in the tray | main window with all 8 pages, SSH stack (paramiko), terminal emulator (pyte) and crypto library all loaded | tray icon, IPC server, hidden native window and SQLite only; everything else on demand |
| Pages | all built at start | each built the first time it is shown |
| Window closed to the tray | kept in memory | released after 10 s. With an open terminal or transfer only that page is kept; terminals keep running. Then the freed memory is returned to Windows |
| Terminal scrollback | pyte keeps one Python object per cell: **87 MB for 5,000 lines** in one terminal | bounded and stored as style runs: **2 MB for 5,000 lines**; output is also processed 2× faster |
| Hidden terminals | repainted on output, cursor timer running | only the screen model is updated; the cursor blinks only while focused |
| SFTP downloads | unlimited read-ahead | at most 64 × 32 KiB requests in flight (≈2 MiB); uploads stream in 32 KiB writes |
| Timers | auto-lock check every 20 s, connection check every 3 s, sessions list every 1 s, reachability checks every N minutes, all running in the tray | auto-lock is one single-shot timer aimed at the deadline; the connection check runs only while connected, the list only while visible, reachability checks only while the window is visible |
| Closed connections | kept | released with their last session |
| Global hotkey / session lock | handled by the main window (so it always had to exist) | handled by a small never-shown native window |
| Single instance | one lock for all copies | one per data folder, so a portable or test copy never hands off to the installed one |

## Reproduce

```powershell
# full scenario benchmark (isolated data folder, local test SSH server in a separate process)
.venv\Scripts\python.exe packaging\bench_memory.py --json build\bench.json
```

```powershell
# idle in the tray, measured from outside, for the built app
.venv\Scripts\python.exe packaging\measure_idle.py --isolate --init-vault --settle 15 --cpu-window 60 -- dist\SSHVault\SSHVault.exe --background
```

```powershell
# the native comparison probes
rustc -O -C panic=abort packaging\arch_probes\tray_win32.rs -o build\probes\tray_win32.exe
```

```powershell
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" -nologo -target:winexe -o+ -out:build\probes\tray_winforms.exe packaging\arch_probes\tray_winforms.cs
```
