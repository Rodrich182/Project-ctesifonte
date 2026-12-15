"""Iconos vectoriales dibujados con QPainter (estilo SF Symbols, sin depender de fuentes)."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF


def _poly(*pts) -> QPolygonF:
    return QPolygonF([QPointF(x, y) for x, y in pts])


def _tri(p: QPainter, pts, k):
    p.save()
    p.setBrush(p.pen().color())
    p.drawPolygon(_poly(*[(x * k, y * k) for x, y in pts]))
    p.restore()


def _draw(name: str, p: QPainter, k: float):
    """Dibuja sobre una rejilla de 24x24 escalada por k."""
    c = p.pen().color()
    if name == "play":
        _tri(p, [(7, 4.5), (20, 12), (7, 19.5)], k)
    elif name == "pause":
        p.setBrush(c)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(6 * k, 4.5 * k, 4 * k, 15 * k), 1.2 * k, 1.2 * k)
        p.drawRoundedRect(QRectF(14 * k, 4.5 * k, 4 * k, 15 * k), 1.2 * k, 1.2 * k)
    elif name == "step_back":
        p.drawLine(QPointF(6 * k, 6 * k), QPointF(6 * k, 18 * k))
        _tri(p, [(18, 6), (9, 12), (18, 18)], k)
    elif name == "step_fwd":
        p.drawLine(QPointF(18 * k, 6 * k), QPointF(18 * k, 18 * k))
        _tri(p, [(6, 6), (15, 12), (6, 18)], k)
    elif name == "to_start":
        p.drawLine(QPointF(4.5 * k, 6 * k), QPointF(4.5 * k, 18 * k))
        _tri(p, [(13, 6), (6.5, 12), (13, 18)], k)
        _tri(p, [(20, 6), (13.5, 12), (20, 18)], k)
    elif name == "to_end":
        p.drawLine(QPointF(19.5 * k, 6 * k), QPointF(19.5 * k, 18 * k))
        _tri(p, [(11, 6), (17.5, 12), (11, 18)], k)
        _tri(p, [(4, 6), (10.5, 12), (4, 18)], k)
    elif name == "plus":
        p.drawLine(QPointF(12 * k, 5 * k), QPointF(12 * k, 19 * k))
        p.drawLine(QPointF(5 * k, 12 * k), QPointF(19 * k, 12 * k))
    elif name == "minus":
        p.drawLine(QPointF(5 * k, 12 * k), QPointF(19 * k, 12 * k))
    elif name == "locate":
        p.drawEllipse(QPointF(12 * k, 12 * k), 6 * k, 6 * k)
        p.setBrush(c)
        p.drawEllipse(QPointF(12 * k, 12 * k), 2 * k, 2 * k)
        for a, b in (((12, 2), (12, 5.5)), ((12, 18.5), (12, 22)), ((2, 12), (5.5, 12)), ((18.5, 12), (22, 12))):
            p.drawLine(QPointF(a[0] * k, a[1] * k), QPointF(b[0] * k, b[1] * k))
    elif name == "follow":
        _tri(p, [(12, 3), (19.5, 20), (12, 15.5), (4.5, 20)], k)
    elif name == "fit":
        for (x, y, dx, dy) in ((4, 4, 1, 1), (20, 4, -1, 1), (4, 20, 1, -1), (20, 20, -1, -1)):
            p.drawLine(QPointF(x * k, y * k), QPointF((x + 5 * dx) * k, y * k))
            p.drawLine(QPointF(x * k, y * k), QPointF(x * k, (y + 5 * dy) * k))
        p.drawEllipse(QPointF(12 * k, 12 * k), 2.5 * k, 2.5 * k)
    elif name == "folder":
        path = QPainterPath()
        path.moveTo(3 * k, 7 * k)
        path.lineTo(3 * k, 18.5 * k)
        path.quadTo(3 * k, 19.5 * k, 4 * k, 19.5 * k)
        path.lineTo(20 * k, 19.5 * k)
        path.quadTo(21 * k, 19.5 * k, 21 * k, 18.5 * k)
        path.lineTo(21 * k, 8.5 * k)
        path.quadTo(21 * k, 7.5 * k, 20 * k, 7.5 * k)
        path.lineTo(11.5 * k, 7.5 * k)
        path.lineTo(9.5 * k, 5 * k)
        path.lineTo(4 * k, 5 * k)
        path.quadTo(3 * k, 5 * k, 3 * k, 6 * k)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(3 * k, 10 * k), QPointF(21 * k, 10 * k))
    elif name == "film":
        p.drawRoundedRect(QRectF(3 * k, 5 * k, 18 * k, 14 * k), 2.5 * k, 2.5 * k)
        p.drawLine(QPointF(7 * k, 5 * k), QPointF(7 * k, 19 * k))
        p.drawLine(QPointF(17 * k, 5 * k), QPointF(17 * k, 19 * k))
        for y in (8.5, 12, 15.5):
            p.drawLine(QPointF(3 * k, y * k), QPointF(7 * k, y * k))
            p.drawLine(QPointF(17 * k, y * k), QPointF(21 * k, y * k))
    elif name == "doc":
        path = QPainterPath()
        path.moveTo(6 * k, 3 * k)
        path.lineTo(14 * k, 3 * k)
        path.lineTo(19 * k, 8 * k)
        path.lineTo(19 * k, 21 * k)
        path.lineTo(6 * k, 21 * k)
        path.closeSubpath()
        p.drawPath(path)
        p.drawPolyline(_poly((14 * k, 3 * k), (14 * k, 8 * k), (19 * k, 8 * k)))
        for y in (12, 15, 18):
            p.drawLine(QPointF(9 * k, y * k), QPointF(16 * k, y * k))
    elif name == "pin":
        path = QPainterPath()
        path.moveTo(12 * k, 21 * k)
        path.cubicTo(7 * k, 15 * k, 5 * k, 12 * k, 5 * k, 9.5 * k)
        path.arcTo(QRectF(5 * k, 2.5 * k, 14 * k, 14 * k), 180, -180)
        path.cubicTo(19 * k, 12 * k, 17 * k, 15 * k, 12 * k, 21 * k)
        p.drawPath(path)
        p.drawEllipse(QPointF(12 * k, 9.5 * k), 2.5 * k, 2.5 * k)
    elif name == "compare":
        p.drawRoundedRect(QRectF(3 * k, 5 * k, 18 * k, 14 * k), 2.5 * k, 2.5 * k)
        p.drawLine(QPointF(12 * k, 3 * k), QPointF(12 * k, 21 * k))
        p.save()
        p.setBrush(c)
        p.setOpacity(0.35)
        p.drawRect(QRectF(3.5 * k, 5.5 * k, 8.5 * k, 13 * k))
        p.restore()
    elif name == "swap":
        p.drawLine(QPointF(4 * k, 8 * k), QPointF(19 * k, 8 * k))
        p.drawPolyline(_poly((15 * k, 4 * k), (19 * k, 8 * k), (15 * k, 12 * k)))
        p.drawLine(QPointF(20 * k, 16 * k), QPointF(5 * k, 16 * k))
        p.drawPolyline(_poly((9 * k, 12 * k), (5 * k, 16 * k), (9 * k, 20 * k)))
    elif name == "sun":
        p.drawEllipse(QPointF(12 * k, 12 * k), 4 * k, 4 * k)
        for i in range(8):
            a = i * math.pi / 4
            p.drawLine(
                QPointF((12 + 7 * math.cos(a)) * k, (12 + 7 * math.sin(a)) * k),
                QPointF((12 + 9.5 * math.cos(a)) * k, (12 + 9.5 * math.sin(a)) * k),
            )
    elif name == "moon":
        outer = QPainterPath()
        outer.addEllipse(QPointF(12 * k, 12 * k), 8 * k, 8 * k)
        inner = QPainterPath()
        inner.addEllipse(QPointF(16.5 * k, 8 * k), 7 * k, 7 * k)
        p.drawPath(outer.subtracted(inner))
    elif name == "auto":
        p.drawEllipse(QPointF(12 * k, 12 * k), 8 * k, 8 * k)
        half = QPainterPath()
        half.moveTo(12 * k, 4 * k)
        half.arcTo(QRectF(4 * k, 4 * k, 16 * k, 16 * k), 90, -180)
        half.closeSubpath()
        p.save()
        p.setBrush(c)
        p.drawPath(half)
        p.restore()
    elif name == "cpu":
        p.drawRoundedRect(QRectF(6 * k, 6 * k, 12 * k, 12 * k), 2 * k, 2 * k)
        p.drawRect(QRectF(9.5 * k, 9.5 * k, 5 * k, 5 * k))
        for v in (9, 12, 15):
            p.drawLine(QPointF(v * k, 3 * k), QPointF(v * k, 6 * k))
            p.drawLine(QPointF(v * k, 18 * k), QPointF(v * k, 21 * k))
            p.drawLine(QPointF(3 * k, v * k), QPointF(6 * k, v * k))
            p.drawLine(QPointF(18 * k, v * k), QPointF(21 * k, v * k))
    elif name == "expand":
        p.drawPolyline(_poly((14 * k, 4 * k), (20 * k, 4 * k), (20 * k, 10 * k)))
        p.drawLine(QPointF(20 * k, 4 * k), QPointF(13 * k, 11 * k))
        p.drawPolyline(_poly((10 * k, 20 * k), (4 * k, 20 * k), (4 * k, 14 * k)))
        p.drawLine(QPointF(4 * k, 20 * k), QPointF(11 * k, 13 * k))
    elif name == "map":
        p.drawPolygon(_poly((3 * k, 6 * k), (9 * k, 4 * k), (15 * k, 6 * k), (21 * k, 4 * k), (21 * k, 18 * k),
                            (15 * k, 20 * k), (9 * k, 18 * k), (3 * k, 20 * k)))
        p.drawLine(QPointF(9 * k, 4 * k), QPointF(9 * k, 18 * k))
        p.drawLine(QPointF(15 * k, 6 * k), QPointF(15 * k, 20 * k))
    elif name == "drone":
        for cx, cy in ((6, 6), (18, 6), (6, 18), (18, 18)):
            p.drawEllipse(QPointF(cx * k, cy * k), 3.2 * k, 3.2 * k)
        p.drawLine(QPointF(8.3 * k, 8.3 * k), QPointF(15.7 * k, 15.7 * k))
        p.drawLine(QPointF(15.7 * k, 8.3 * k), QPointF(8.3 * k, 15.7 * k))
        p.setBrush(c)
        p.drawRoundedRect(QRectF(10 * k, 10 * k, 4 * k, 4 * k), 1 * k, 1 * k)
    elif name == "gear":
        p.drawEllipse(QPointF(12 * k, 12 * k), 3 * k, 3 * k)
        p.drawEllipse(QPointF(12 * k, 12 * k), 7 * k, 7 * k)
        for i in range(8):
            a = i * math.pi / 4
            p.drawLine(
                QPointF((12 + 7 * math.cos(a)) * k, (12 + 7 * math.sin(a)) * k),
                QPointF((12 + 9.5 * math.cos(a)) * k, (12 + 9.5 * math.sin(a)) * k),
            )
    elif name == "chevron_down":
        p.drawPolyline(_poly((6 * k, 9 * k), (12 * k, 15 * k), (18 * k, 9 * k)))
    elif name == "chevron_right":
        p.drawPolyline(_poly((9 * k, 6 * k), (15 * k, 12 * k), (9 * k, 18 * k)))
    elif name == "sidebar":
        p.drawRoundedRect(QRectF(3 * k, 5 * k, 18 * k, 14 * k), 2.5 * k, 2.5 * k)
        p.drawLine(QPointF(9 * k, 5 * k), QPointF(9 * k, 19 * k))
        for y in (8.5, 11, 13.5):
            p.drawLine(QPointF(5 * k, y * k), QPointF(7 * k, y * k))
    elif name == "close":
        p.drawLine(QPointF(7 * k, 7 * k), QPointF(17 * k, 17 * k))
        p.drawLine(QPointF(17 * k, 7 * k), QPointF(7 * k, 17 * k))
    elif name == "photo":
        p.drawRoundedRect(QRectF(3 * k, 5 * k, 18 * k, 14 * k), 2.5 * k, 2.5 * k)
        p.drawPolyline(_poly((3.5 * k, 17 * k), (9 * k, 11 * k), (13 * k, 15 * k), (16 * k, 12.5 * k), (20.5 * k, 17 * k)))
        p.drawEllipse(QPointF(16 * k, 9 * k), 1.6 * k, 1.6 * k)


_cache: dict = {}


def pixmap(name: str, color: str | QColor, size: int = 18, weight: float = 1.7) -> QPixmap:
    key = (name, QColor(color).name(QColor.HexArgb), size, weight)
    if key in _cache:
        return _cache[key]
    dpr = 3.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), weight * size / 18, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    _draw(name, p, size / 24)
    p.end()
    _cache[key] = pm
    return pm


def icon(name: str, color: str | QColor, size: int = 18, weight: float = 1.7) -> QIcon:
    return QIcon(pixmap(name, color, size, weight))
