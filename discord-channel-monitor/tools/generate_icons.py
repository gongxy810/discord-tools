"""Generate assets/app_icon.svg, app_icon.png (256) and multi-size app_icon.ico (16..256).

Run: .venv\\Scripts\\python.exe tools\\generate_icons.py
The ICO stores PNG-compressed images (supported since Windows Vista), so no Pillow is needed.
"""
import os
import struct
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PyQt6.QtCore import QBuffer, QIODevice  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from glass import ASSETS_DIR, BRAND_A, BRAND_B, LIVE_GREEN, app_icon_pixmap  # noqa: E402

ICO_SIZES = (16, 32, 48, 64, 128, 256)

SVG = f"""<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="{BRAND_A}"/>
      <stop offset="1" stop-color="{BRAND_B}"/>
    </linearGradient>
    <linearGradient id="sheen" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#FFFFFF" stop-opacity="0.18"/>
      <stop offset="0.5" stop-color="#FFFFFF" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <rect x="8" y="8" width="240" height="240" rx="56" fill="url(#bg)"/>
  <rect x="8" y="8" width="240" height="240" rx="56" fill="url(#sheen)"/>
  <rect x="9.5" y="9.5" width="237" height="237" rx="55" fill="none" stroke="#FFFFFF" stroke-opacity="0.35" stroke-width="3"/>
  <g fill="none" stroke="#FFFFFF" stroke-width="14" stroke-linecap="round">
    <path d="M 163.7 113.9 A 48 48 0 0 1 163.7 178.1"/>
    <path d="M 92.3 113.9 A 48 48 0 0 0 92.3 178.1"/>
    <path d="M 192.7 102.4 A 78 78 0 0 1 192.7 189.6"/>
    <path d="M 63.3 102.4 A 78 78 0 0 0 63.3 189.6"/>
    <line x1="128" y1="172" x2="128" y2="206"/>
  </g>
  <circle cx="128" cy="146" r="17" fill="#FFFFFF"/>
  <circle cx="200" cy="56" r="30" fill="#FFFFFF"/>
  <circle cx="200" cy="56" r="21" fill="{LIVE_GREEN}"/>
</svg>
"""


def png_bytes(size):
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    app_icon_pixmap(size).save(buffer, "PNG")
    return bytes(buffer.data())


def write_ico(path, images):
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, data in images:
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
        blobs += data
    with open(path, "wb") as f:
        f.write(header + entries + blobs)


def main():
    app = QApplication.instance() or QApplication([])  # noqa: F841 (needed for QPixmap)
    os.makedirs(ASSETS_DIR, exist_ok=True)
    with open(os.path.join(ASSETS_DIR, "app_icon.svg"), "w", encoding="utf-8") as f:
        f.write(SVG)
    with open(os.path.join(ASSETS_DIR, "app_icon.png"), "wb") as f:
        f.write(png_bytes(256))
    write_ico(os.path.join(ASSETS_DIR, "app_icon.ico"), [(s, png_bytes(s)) for s in ICO_SIZES])
    print("wrote app_icon.svg / app_icon.png / app_icon.ico to", ASSETS_DIR)


if __name__ == "__main__":
    main()
