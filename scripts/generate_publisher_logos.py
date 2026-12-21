"""Generate crisp 128x128 HiDPI publisher brand logos into assets/publishers/."""

from __future__ import annotations

import pathlib
import sys

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "assets" / "publishers"


def _begin_tile(c1: str, c2: str, size: int = 128) -> tuple[QImage, QPainter]:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor(c1))
    grad.setColorAt(1.0, QColor(c2))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(grad)
    p.drawRoundedRect(QRectF(4, 4, size - 8, size - 8), 26, 26)

    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 38), 2))
    p.drawRoundedRect(QRectF(5, 5, size - 10, size - 10), 25, 25)
    return img, p


def _draw_centered_text(p: QPainter, rect: QRectF, text: str, font_family: str, px: int, bold: bool = True, color: str = "#FFFFFF") -> None:
    f = QFont(font_family)
    f.setPixelSize(px)
    f.setBold(bold)
    p.setFont(f)
    p.setPen(QColor(color))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)


def make_ieee() -> QImage:
    img, p = _begin_tile("#0072B5", "#004B7A")
    # Classic IEEE kite-diamond symbol at top
    diamond = QPolygonF([QPointF(64, 18), QPointF(88, 38), QPointF(64, 58), QPointF(40, 38)])
    p.setPen(QPen(QColor("#FFFFFF"), 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolygon(diamond)
    # Inner vertical/curved pulse inside kite
    p.drawLine(QPointF(64, 24), QPointF(64, 52))
    p.drawLine(QPointF(52, 38), QPointF(76, 38))
    _draw_centered_text(p, QRectF(8, 66, 112, 42), "IEEE", "Segoe UI", 34, bold=True)
    p.end()
    return img


def make_scholarone() -> QImage:
    img, p = _begin_tile("#3B3B8F", "#212159")
    # Two intersecting clarivate-style arcs/rings
    p.setPen(QPen(QColor(255, 255, 255, 190), 4.0))
    p.drawEllipse(QRectF(24, 20, 44, 44))
    p.setPen(QPen(QColor("#A7D8FF"), 4.0))
    p.drawEllipse(QRectF(56, 20, 44, 44))
    _draw_centered_text(p, QRectF(8, 68, 112, 40), "ScholarOne", "Segoe UI", 18, bold=True)
    p.end()
    return img


def make_elsevier() -> QImage:
    img, p = _begin_tile("#FF7614", "#D64D00")
    # Minimalist stylized tree canopy + trunk emblem
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 235))
    p.drawEllipse(QRectF(42, 18, 44, 34))
    p.drawEllipse(QRectF(30, 28, 32, 26))
    p.drawEllipse(QRectF(66, 28, 32, 26))
    p.setPen(QPen(QColor("#FFFFFF"), 5.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(64, 46), QPointF(64, 68))
    p.drawLine(QPointF(50, 68), QPointF(78, 68))
    _draw_centered_text(p, QRectF(8, 76, 112, 34), "ELSEVIER", "Georgia", 18, bold=True)
    p.end()
    return img


def make_springer_nature() -> QImage:
    img, p = _begin_tile("#0E4A80", "#082C4E")
    # Iconic minimalist chess-knight head silhouette
    knight = QPainterPath()
    knight.moveTo(46, 66)
    knight.lineTo(82, 66)
    knight.lineTo(78, 42)
    knight.quadTo(76, 22, 58, 20)
    knight.lineTo(54, 15)
    knight.lineTo(50, 23)
    knight.lineTo(39, 34)
    knight.lineTo(44, 41)
    knight.lineTo(55, 37)
    knight.quadTo(53, 50, 46, 66)
    knight.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#FFFFFF"))
    p.drawPath(knight)
    _draw_centered_text(p, QRectF(6, 72, 116, 22), "SPRINGER", "Georgia", 15, bold=True)
    _draw_centered_text(p, QRectF(6, 92, 116, 20), "NATURE", "Georgia", 14, bold=False, color="#C7E0F4")
    p.end()
    return img


def make_wiley() -> QImage:
    img, p = _begin_tile("#005A66", "#00363E")
    # Bold architectural W mark + wordmark
    w_path = QPainterPath()
    w_path.moveTo(28, 26)
    w_path.lineTo(43, 66)
    w_path.lineTo(58, 36)
    w_path.lineTo(73, 66)
    w_path.lineTo(88, 26)
    p.setPen(QPen(QColor("#FFFFFF"), 7.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(w_path)
    _draw_centered_text(p, QRectF(8, 76, 112, 34), "WILEY", "Segoe UI", 22, bold=True)
    p.end()
    return img


def make_mdpi() -> QImage:
    img, p = _begin_tile("#22426E", "#142947")
    # Signature clean white framed box around MDPI
    p.setPen(QPen(QColor("#FFFFFF"), 4.5))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(18, 34, 92, 60), 8, 8)
    _draw_centered_text(p, QRectF(18, 34, 92, 60), "MDPI", "Segoe UI", 28, bold=True)
    p.end()
    return img


def make_paperplaza() -> QImage:
    img, p = _begin_tile("#2E4A6F", "#1B2E47")
    # Control feedback loop emblem
    p.setPen(QPen(QColor("#8EC5FC"), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(26, 22, 76, 38), 10, 10)
    p.setBrush(QColor("#FFFFFF"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QRectF(20, 35, 12, 12))
    p.drawEllipse(QRectF(96, 35, 12, 12))
    _draw_centered_text(p, QRectF(8, 68, 112, 22), "PaperCept", "Segoe UI", 17, bold=True)
    _draw_centered_text(p, QRectF(8, 90, 112, 20), "IFAC / CSS", "Segoe UI", 13, bold=False, color="#CBD5E1")
    p.end()
    return img


def make_editorial_manager() -> QImage:
    img, p = _begin_tile("#6A3D82", "#47255B")
    # Stylized pen nib + EM
    nib = QPainterPath()
    nib.moveTo(64, 16)
    nib.lineTo(80, 44)
    nib.lineTo(72, 58)
    nib.lineTo(56, 58)
    nib.lineTo(48, 44)
    nib.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#FFFFFF"))
    p.drawPath(nib)
    p.setBrush(QColor("#5B3270"))
    p.drawEllipse(QRectF(60, 38, 8, 8))
    _draw_centered_text(p, QRectF(8, 66, 112, 24), "Editorial", "Segoe UI", 18, bold=True)
    _draw_centered_text(p, QRectF(8, 88, 112, 22), "Manager", "Segoe UI", 15, bold=False, color="#E9D5FF")
    p.end()
    return img


def make_openreview() -> QImage:
    img, p = _begin_tile("#9B2226", "#6A1417")
    # Open double ring icon + OR
    p.setPen(QPen(QColor("#FFFFFF"), 5.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(36, 18, 56, 56), 35 * 16, 290 * 16)
    p.setPen(QPen(QColor("#FCA5A5"), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawArc(QRectF(47, 29, 34, 34), 215 * 16, 290 * 16)
    _draw_centered_text(p, QRectF(6, 78, 116, 32), "OpenReview", "Segoe UI", 17, bold=True)
    p.end()
    return img


def make_arxiv() -> QImage:
    img, p = _begin_tile("#B91C1C", "#841212")
    # Iconic crossed ribbon chi mark
    p.setPen(QPen(QColor(255, 255, 255, 235), 7.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(42, 22), QPointF(86, 66))
    p.setPen(QPen(QColor("#FDE68A"), 7.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(86, 22), QPointF(42, 66))
    _draw_centered_text(p, QRectF(8, 74, 112, 36), "arXiv", "Georgia", 26, bold=True)
    p.end()
    return img


def make_generic_web() -> QImage:
    img, p = _begin_tile("#226F5C", "#164A3D")
    # Minimalist globe emblem
    p.setPen(QPen(QColor("#FFFFFF"), 3.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(38, 18, 52, 52))
    p.drawEllipse(QRectF(52, 18, 24, 52))
    p.drawLine(QPointF(38, 44), QPointF(90, 44))
    _draw_centered_text(p, QRectF(8, 76, 112, 32), "WEB", "Segoe UI", 22, bold=True)
    p.end()
    return img


GENERATORS = {
    "ieee_portal": make_ieee,
    "scholarone": make_scholarone,
    "elsevier_track": make_elsevier,
    "springer_nature": make_springer_nature,
    "wiley": make_wiley,
    "mdpi": make_mdpi,
    "paperplaza": make_paperplaza,
    "editorial_manager": make_editorial_manager,
    "openreview": make_openreview,
    "arxiv": make_arxiv,
    "generic_web": make_generic_web,
}


def main() -> None:
    _app = QGuiApplication(sys.argv)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for key, fn in GENERATORS.items():
        img = fn()
        out = OUT_DIR / f"{key}.png"
        img.save(str(out), "PNG")
    print(f"Generated {len(GENERATORS)} publisher logos in {OUT_DIR}")


if __name__ == "__main__":
    main()
