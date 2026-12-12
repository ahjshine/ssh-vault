"""Generate build assets: app icon (.ico) and the PyInstaller version resource. Run from the repo root."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtGui import QGuiApplication  # noqa: E402

from sshvault import __version__  # noqa: E402

OUT = ROOT / "build" / "assets"


def make_icon(path: Path):
    from PySide6.QtGui import QImage
    from sshvault.ui.theme import app_icon
    icon = app_icon(False)
    images = [icon.pixmap(s, s).toImage().convertToFormat(QImage.Format.Format_ARGB32) for s in (16, 24, 32, 48, 64, 256)]
    # Write a PNG-compressed multi-size .ico (supported by Windows Vista+).
    import struct
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    blobs = []
    for img in images:
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        blobs.append((img.width(), bytes(ba)))
    header = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries, data = b"", b""
    for w, png in blobs:
        entries += struct.pack("<BBBBHHII", w % 256, w % 256, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    path.write_bytes(header + entries + data)


def make_version(path: Path):
    nums = tuple(int(x) for x in __version__.split(".")) + (0,)
    path.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={nums}, prodvers={nums}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'SSH Vault'),
      StringStruct('FileDescription', 'SSH Vault'),
      StringStruct('FileVersion', '{__version__}'),
      StringStruct('ProductName', 'SSH Vault'),
      StringStruct('ProductVersion', '{__version__}'),
      StringStruct('LegalCopyright', 'Open-source components: see About')])]),
        VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""", encoding="utf-8")


if __name__ == "__main__":
    app = QGuiApplication([])
    OUT.mkdir(parents=True, exist_ok=True)
    make_icon(OUT / "sshvault.ico")
    make_version(OUT / "version_info.txt")
    print("assets written to", OUT)
