"""Generate original Taomu Manuscript Tracker SVG, PNG, and multi-resolution ICO brand assets."""

from __future__ import annotations

import pathlib
import struct
import sys

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen

ROOT = pathlib.Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"

TAOMU_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">
  <defs>
    <linearGradient id="taomuBg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#D96B48"/>
      <stop offset="100%" stop-color="#A83E28"/>
    </linearGradient>
    <linearGradient id="pageGrad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#FFFDF9"/>
      <stop offset="100%" stop-color="#F6ECE3"/>
    </linearGradient>
  </defs>
  <!-- Rounded Peach-Terracotta Emblem -->
  <rect x="12" y="12" width="232" height="232" rx="54" fill="url(#taomuBg)"/>
  <!-- Subtle Inner Highlight -->
  <rect x="20" y="20" width="216" height="216" rx="46" fill="none" stroke="#FFFFFF" stroke-opacity="0.16" stroke-width="3"/>
  <!-- Stylized Manuscript Sheet -->
  <path d="M74 56 H154 L184 86 V196 C184 202 179 206 173 206 H74 C68 206 64 202 64 196 V66 C64 60 68 56 74 56 Z" fill="url(#pageGrad)"/>
  <path d="M154 56 V80 C154 83.5 156.5 86 160 86 H184 Z" fill="#E8C9B8"/>
  <!-- Minimalist Peach-Leaf / Tracking Pulse Mark -->
  <rect x="86" y="102" width="66" height="10" rx="5" fill="#C85A3A" fill-opacity="0.88"/>
  <rect x="86" y="124" width="48" height="10" rx="5" fill="#7D4A3A" fill-opacity="0.45"/>
  <rect x="86" y="146" width="58" height="10" rx="5" fill="#7D4A3A" fill-opacity="0.30"/>
  <!-- Status Confirmation Badge -->
  <circle cx="174" cy="176" r="34" fill="#245C4F"/>
  <circle cx="174" cy="176" r="30" fill="none" stroke="#FAF6F0" stroke-opacity="0.25" stroke-width="2.5"/>
  <path d="M159 176 L170 187 L191 165" fill="none" stroke="#FFFDF9" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
"""


def render_icon(size: int) -> QImage:
    """Render the Taomu icon natively via QPainter so scaling stays razor-sharp at every size."""
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    s = size / 256.0
    p.scale(s, s)

    # Background rounded square
    bg_grad = QLinearGradient(0, 0, 256, 256)
    bg_grad.setColorAt(0.0, QColor("#D96B48"))
    bg_grad.setColorAt(1.0, QColor("#A83E28"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(bg_grad)
    p.drawRoundedRect(QRectF(12, 12, 232, 232), 54, 54)

    # Subtle inner border
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 42), 3))
    p.drawRoundedRect(QRectF(20, 20, 216, 216), 46, 46)

    # Manuscript sheet
    sheet = QPainterPath()
    sheet.moveTo(74, 56)
    sheet.lineTo(154, 56)
    sheet.lineTo(184, 86)
    sheet.lineTo(184, 196)
    sheet.quadTo(184, 206, 174, 206)
    sheet.lineTo(74, 206)
    sheet.quadTo(64, 206, 64, 196)
    sheet.lineTo(64, 66)
    sheet.quadTo(64, 56, 74, 56)
    sheet.closeSubpath()

    page_grad = QLinearGradient(0, 56, 0, 206)
    page_grad.setColorAt(0.0, QColor("#FFFDF9"))
    page_grad.setColorAt(1.0, QColor("#F5EAE0"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(page_grad)
    p.drawPath(sheet)

    # Folded corner
    fold = QPainterPath()
    fold.moveTo(154, 56)
    fold.lineTo(154, 80)
    fold.quadTo(154, 86, 160, 86)
    fold.lineTo(184, 86)
    fold.closeSubpath()
    p.setBrush(QColor("#E6C4B2"))
    p.drawPath(fold)

    # Manuscript text bars
    p.setBrush(QColor(200, 90, 58, 224))
    p.drawRoundedRect(QRectF(84, 100, 68, 11), 5.5, 5.5)
    p.setBrush(QColor(125, 74, 58, 120))
    p.drawRoundedRect(QRectF(84, 123, 50, 10), 5, 5)
    p.setBrush(QColor(125, 74, 58, 82))
    p.drawRoundedRect(QRectF(84, 145, 58, 10), 5, 5)

    # Verification check badge (Jade Slate)
    p.setBrush(QColor("#245C4F"))
    p.drawEllipse(QRectF(140, 142, 68, 68))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(250, 246, 240, 70), 2.5))
    p.drawEllipse(QRectF(144, 146, 60, 60))

    # Crisp checkmark
    check_pen = QPen(QColor("#FFFDF9"), 8.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(check_pen)
    check = QPainterPath()
    check.moveTo(159, 176)
    check.lineTo(170, 187)
    check.lineTo(191, 165)
    p.drawPath(check)

    p.end()
    return img


def qimage_to_png_bytes(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba)


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    (ASSETS / "taomu_logo.svg").write_text(TAOMU_SVG, encoding="utf-8")

    _app = QGuiApplication(sys.argv)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    png_blobs: list[tuple[int, bytes]] = []
    for sz in sizes:
        img = render_icon(sz)
        blob = qimage_to_png_bytes(img)
        png_blobs.append((sz, blob))
        if sz == 256:
            (ASSETS / "taomu_256.png").write_bytes(blob)

    # Pack multi-resolution PNG-in-ICO
    header = struct.pack("<HHH", 0, 1, len(png_blobs))
    offset = 6 + 16 * len(png_blobs)
    entries = bytearray()
    payload = bytearray()
    for sz, blob in png_blobs:
        w = 0 if sz >= 256 else sz
        entries.extend(struct.pack("<BBBBHHII", w, w, 0, 0, 1, 32, len(blob), offset))
        offset += len(blob)
        payload.extend(blob)

    ico_path = ASSETS / "taomu.ico"
    ico_path.write_bytes(header + bytes(entries) + bytes(payload))
    print(f"Generated: {ASSETS / 'taomu_logo.svg'}, {ASSETS / 'taomu_256.png'}, {ico_path} ({ico_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
