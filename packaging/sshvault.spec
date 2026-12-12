# PyInstaller spec: one folder with SSHVault.exe (windowed) and sv.exe (console) sharing the same libraries.
# Build:  pyinstaller packaging/sshvault.spec --noconfirm   (after: python packaging/make_assets.py)
from pathlib import Path

ROOT = Path(SPECPATH).parent
ASSETS = ROOT / "build" / "assets"
QT_EXCLUDES = ["PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.QtPdf", "PySide6.QtSql",
               "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtDesigner", "PySide6.QtHelp",
               "PySide6.QtXml", "PySide6.QtConcurrent", "PySide6.QtDBus", "tkinter", "unittest", "pytest"]

# Python 3.15+ keeps python3t.dll (needed by abi3t wheels such as cryptography and bcrypt) in a subfolder
# that PyInstaller does not search. Bundle it next to python3.dll when present.
import sys
EXTRA_BIN = [(str(p), ".") for p in (Path(sys.base_prefix) / "abi3t-compat").glob("*.dll")]

gui = Analysis([str(ROOT / "packaging" / "entry_gui.py")], pathex=[str(ROOT)], excludes=QT_EXCLUDES,
               hiddenimports=["sshvault.cli"], binaries=EXTRA_BIN)
cli = Analysis([str(ROOT / "packaging" / "entry_cli.py")], pathex=[str(ROOT)],
               excludes=QT_EXCLUDES + ["PySide6"], binaries=EXTRA_BIN)

gui_pyz = PYZ(gui.pure)
cli_pyz = PYZ(cli.pure)
common = dict(debug=False, strip=False, upx=False, icon=str(ASSETS / "sshvault.ico"),
              version=str(ASSETS / "version_info.txt"), exclude_binaries=True)
gui_exe = EXE(gui_pyz, gui.scripts, [], name="SSHVault", console=False, **common)
cli_exe = EXE(cli_pyz, cli.scripts, [], name="sv", console=True, **common)
COLLECT(gui_exe, gui.binaries, gui.datas, cli_exe, cli.binaries, cli.datas, name="SSHVault", strip=False, upx=False)
