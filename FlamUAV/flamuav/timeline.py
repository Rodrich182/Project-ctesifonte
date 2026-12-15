"""Línea de tiempo con perfil de altura, cabezal de reproducción y marcadores A/B."""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF

from .telemetry import fmt_time
from .theme import current, ui_font
from .widgets import ThemedWidget


class Timeline(ThemedWidget):
    seek = Signal(float)
    scrubbing = Signal(bool)

    PAD_L, PAD_R = 14, 14

    def __init__(self, parent=None):
        super().__init__(parent)
        self.duration = 0.0
        self.t = 0.0
        self.a: float | None = None
        self.b: float | None = None
        self.profile = None  # (t, alt)
        self.speed_profile = None
        self.video_range: tuple[float, float] | None = None
        self.srt_range: tuple[float, float] | None = None
        self._hover: float | None = None
        self.results = None
        self._drag = False
        self.setMouseTracking(True)
        self.setFixedHeight(96)
        self.setCursor(Qt.PointingHandCursor)

    # ---------------------------------------------------------------- API
    def set_duration(self, d: float):
        self.duration = max(0.0, d)
        self.update()

    def set_profile(self, t: np.ndarray | None, alt: np.ndarray | None):
        if t is None:
            self.profile = None
        else:
            # ~1 punto por píxel es suficiente
            n = min(len(t), 1600)
            idx = np.linspace(0, len(t) - 1, n).astype(int)
            a = np.nan_to_num(alt[idx], nan=0.0)
            self.profile = (t[idx], a)
        self.update()

    def set_results(self, res):
        self.results = res
        self.update()

    def set_position(self, t: float):
        self.t = t
        self.update()

    def set_markers(self, a, b):
        self.a, self.b = a, b
        self.update()

    # ---------------------------------------------------------------- geometría
    def _track_rect(self) -> QRectF:
        return QRectF(self.PAD_L, 22, self.width() - self.PAD_L - self.PAD_R, self.height() - 44)

    def _x(self, t: float) -> float:
        r = self._track_rect()
        return r.left() + (t / self.duration if self.duration else 0) * r.width()

    def _t(self, x: float) -> float:
        r = self._track_rect()
        if not self.duration:
            return 0.0
        return max(0.0, min(self.duration, (x - r.left()) / r.width() * self.duration))

    # ---------------------------------------------------------------- ratón
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.duration:
            self._drag = True
            self.scrubbing.emit(True)
            self.seek.emit(self._t(e.position().x()))

    def mouseMoveEvent(self, e):
        self._hover = self._t(e.position().x()) if self.duration else None
        if self._drag:
            self.seek.emit(self._hover)
        self.update()

    def mouseReleaseEvent(self, e):
        if self._drag:
            self._drag = False
            self.scrubbing.emit(False)

    def leaveEvent(self, _):
        self._hover = None
        self.update()

    # ---------------------------------------------------------------- pintura
    def paintEvent(self, _):
        pal = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self._track_rect()

        bg = QPainterPath()
        bg.addRoundedRect(r, 8, 8)
        p.fillPath(bg, QColor(pal.card))
        p.setPen(QPen(QColor(pal.separator), 1))
        p.drawPath(bg)

        if not self.duration:
            p.setPen(QColor(pal.text3))
            p.setFont(ui_font(9))
            p.drawText(r, Qt.AlignCenter, "Carga un vídeo o un SRT para activar la línea de tiempo")
            return

        p.save()
        p.setClipPath(bg)
        # rango A–B sombreado
        if self.a is not None and self.b is not None:
            xa, xb = sorted((self._x(self.a), self._x(self.b)))
            band = QColor(pal.marker_b)
            band.setAlpha(28)
            p.fillRect(QRectF(xa, r.top(), xb - xa, r.height()), band)

        # perfil de altura
        if self.profile is not None:
            ts, alt = self.profile
            amax = max(1.0, float(alt.max()))
            amin = min(0.0, float(alt.min()))
            xs = r.left() + ts / self.duration * r.width()
            ys = r.bottom() - 4 - (alt - amin) / (amax - amin) * (r.height() - 12)
            poly = QPolygonF([QPointF(x, y) for x, y in zip(xs.tolist(), ys.tolist())])
            area = QPolygonF(poly)
            area.append(QPointF(xs[-1], r.bottom()))
            area.append(QPointF(xs[0], r.bottom()))
            grad = QLinearGradient(0, r.top(), 0, r.bottom())
            c1 = QColor(pal.accent)
            c1.setAlpha(70)
            c2 = QColor(pal.accent)
            c2.setAlpha(8)
            grad.setColorAt(0, c1)
            grad.setColorAt(1, c2)
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
            p.drawPolygon(area)
            line = QColor(pal.accent)
            line.setAlpha(170)
            p.setPen(QPen(line, 1.4))
            p.setBrush(Qt.NoBrush)
            p.drawPolyline(poly)
            p.setPen(QColor(pal.text2))
            p.setFont(ui_font(7.5))
            p.drawText(QRectF(r.left() + 6, r.top() + 2, 140, 14), Qt.AlignLeft | Qt.AlignVCenter,
                       f"altura relativa · máx {amax:.0f} m")

        # fotogramas procesados por el pipeline (color = error)
        if self.results is not None:
            from .results import err_color_attr
            res = self.results
            for i in range(res.n):
                x = self._x(float(res.t[i]))
                c = QColor(getattr(pal, err_color_attr(float(res.err[i]), res.status[i])))
                p.fillRect(QRectF(x - 1, r.bottom() - 7, 2.4, 7), c)
        # parte reproducida
        played = QColor(pal.text)
        played.setAlpha(14)
        p.fillRect(QRectF(r.left(), r.top(), self._x(self.t) - r.left(), r.height()), played)
        p.restore()

        # marcas de tiempo
        p.setFont(ui_font(7.5))
        p.setPen(QColor(pal.text3))
        step = self._nice_step(self.duration, r.width())
        t = 0.0
        while t <= self.duration + 1e-6:
            x = self._x(t)
            p.drawLine(QPointF(x, r.bottom() + 2), QPointF(x, r.bottom() + 5))
            p.drawText(QRectF(x - 30, r.bottom() + 5, 60, 14), Qt.AlignCenter, fmt_time(t, ms=False))
            t += step

        # hover
        if self._hover is not None and not self._drag:
            x = self._x(self._hover)
            hc = QColor(pal.text)
            hc.setAlpha(80)
            p.setPen(QPen(hc, 1, Qt.DashLine))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))

        # marcadores
        for tm, col, letter in ((self.a, pal.marker_a, "A"), (self.b, pal.marker_b, "B")):
            if tm is None:
                continue
            x = self._x(tm)
            c = QColor(col)
            p.setPen(QPen(c, 1.5))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            flag = QRectF(x - 8, r.top() - 17, 16, 15)
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(flag, 4, 4)
            p.setPen(QColor("white"))
            p.setFont(ui_font(8, QFont.Bold))
            p.drawText(flag, Qt.AlignCenter, letter)

        # cabezal
        x = self._x(self.t)
        p.setPen(QPen(QColor(pal.accent), 2))
        p.drawLine(QPointF(x, r.top() - 2), QPointF(x, r.bottom() + 2))
        p.setPen(QPen(QColor("white"), 2))
        p.setBrush(QColor(pal.accent))
        p.drawEllipse(QPointF(x, r.top() - 2), 6, 6)

        # etiqueta del hover
        if self._hover is not None:
            txt = fmt_time(self._hover)
            p.setFont(ui_font(8, QFont.DemiBold))
            fm = p.fontMetrics()
            w = fm.horizontalAdvance(txt) + 12
            hx = max(r.left(), min(r.right() - w, self._x(self._hover) - w / 2))
            box = QRectF(hx, 2, w, 17)
            p.setPen(QPen(QColor(pal.separator), 1))
            p.setBrush(QColor(pal.hud))
            p.drawRoundedRect(box, 8.5, 8.5)
            p.setPen(QColor(pal.text))
            p.drawText(box, Qt.AlignCenter, txt)

    @staticmethod
    def _nice_step(duration: float, width: float) -> float:
        target = duration / max(1.0, width / 70)
        for s in (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600):
            if s >= target:
                return float(s)
        return 3600.0 * math.ceil(target / 3600)
