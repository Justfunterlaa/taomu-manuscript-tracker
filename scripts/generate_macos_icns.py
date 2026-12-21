"""Generate native multi-resolution macOS .icns app icon from assets/taomu_512.png."""

from __future__ import annotations

import os
import pathlib
import struct
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PyQt6.QtGui import QGuiApplication, QImage, QPainter

ROOT = pathlib.Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
SRC_PNG = ASSETS / "taomu_512.png"
OUT_ICNS = ASSETS / "taomu.icns"

# Standard macOS PNG-in-ICNS OSType chunks covering 16px to 1024px (standard + Retina @2x).
ICNS_SPECS: list[tuple[bytes, int]] = [
    (b"icp4", 16),
    (b"icp5", 32),
    (b"icp6", 64),
    (b"ic07", 128),
    (b"ic08", 256),
    (b"ic09", 512),
    (b"ic10", 1024),
    (b"ic11", 32),   # 16x16@2x
    (b"ic12", 64),   # 32x32@2x
    (b"ic13", 256),  # 128x128@2x
    (b"ic14", 512),  # 256x256@2x
]


def _render_padded_icon(src: QImage, canvas_size: int) -> bytes:
    """Draw the squircle centered with macOS HIG-aligned transparent margin (~8% per side)."""
    canvas = QImage(canvas_size, canvas_size, QImage.Format.Format_ARGB32)
    canvas.fill(Qt.GlobalColor.transparent)

    # Keep small 16px icons crisp with slightly fuller fill; larger icons follow Apple HIG ~84% fill.
    fill_ratio = 0.92 if canvas_size <= 32 else 0.84
    inner_size = max(1, int(round(canvas_size * fill_ratio)))
    scaled = src.scaled(
        inner_size,
        inner_size,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    offset_x = (canvas_size - scaled.width()) // 2
    offset_y = (canvas_size - scaled.height()) // 2

    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.drawImage(offset_x, offset_y, scaled)
    painter.end()

    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    canvas.save(buf, "PNG")
    buf.close()
    return bytes(ba)


def main() -> None:
    if not SRC_PNG.exists():
        raise FileNotFoundError(f"Source icon not found: {SRC_PNG}")

    _app = QGuiApplication(sys.argv)
    src = QImage(str(SRC_PNG))
    if src.isNull():
        raise RuntimeError(f"Failed to load source icon image: {SRC_PNG}")

    rendered_cache: dict[int, bytes] = {}
    chunks = bytearray()
    for ostype, size in ICNS_SPECS:
        png_bytes = rendered_cache.get(size)
        if png_bytes is None:
            png_bytes = _render_padded_icon(src, size)
            rendered_cache[size] = png_bytes
        chunk_len = 8 + len(png_bytes)
        chunks.extend(ostype)
        chunks.extend(struct.pack(">I", chunk_len))
        chunks.extend(png_bytes)

    total_len = 8 + len(chunks)
    icns_bytes = b"icns" + struct.pack(">I", total_len) + bytes(chunks)
    OUT_ICNS.write_bytes(icns_bytes)
    print(f"Generated macOS icon: {OUT_ICNS} ({len(icns_bytes)} bytes, {len(ICNS_SPECS)} resolutions)")


if __name__ == "__main__":
    main()
