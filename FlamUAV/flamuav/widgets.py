"""Controles reutilizables con aspecto Apple: control segmentado, interruptor, visor de imagen."""
from __future__ import annotations

import numpy as np
import cv2
from PySide6.QtCore import (
    Property, QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt, Signal,
)
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton, QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget,
)

from . import icons
from .theme import ThemeManager, current, ui_font


# --------------------------------------------------------------------------- utilidades
def ndarray_to_qimage(arr: np.ndarray) -> QImage:
    if arr is None:
        return QImage()
    arr = np.ascontiguousarray(arr)
    if arr.ndim == 2:
        h, w = arr.shape
        return QImage(arr.data, w, h, arr.strides[0], QImage.Format_Grayscale8).copy()
    h, w, ch = arr.shape
    if ch == 3:
        rgb = cv2.cvtColor(arr, cv2.COLOR_BGR2RGB)
        return QImage(rgb.data, w, h, rgb.strides[0], QImage.Format_RGB888).copy()
    rgba = cv2.cvtColor(arr, cv2.COLOR_BGRA2RGBA)
    return QImage(rgba.data, w, h, rgba.strides[0], QImage.Format_RGBA8888).copy()


def card(object_name: str = "Card") -> QFrame:
    f = QFrame()
    f.setObjectName(object_name)
    return f


def label(text: str = "", name: str | None = None, wrap: bool = False) -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


class ThemedWidget(QWidget):
    """Widget pintado a mano que se repinta al cambiar de tema."""

    def __init__(self, parent=None):
        super().__init__(parent)
        ThemeManager.get().changed.connect(lambda *_: self.on_theme())

    def on_theme(self):
        self.update()


# --------------------------------------------------------------------------- segmentado
class SegmentedControl(ThemedWidget):
    currentChanged = Signal(int)

    def __init__(self, items: list[str], parent=None, icons_: list[str] | None = None, compact: bool = False):
        super().__init__(parent)
        self.items = items
        self.icons = icons_
        self._index = 0
        self._pos = 0.0
        self.compact = compact
        self._anim = QPropertyAnimation(self, b"pillPos", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.setFont(ui_font(9 if compact else 9.5))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(24 if compact else 28)

    def _get_pos(self):
        return self._pos

    def _set_pos(self, v):
        self._pos = v
        self.update()

    pillPos = Property(float, _get_pos, _set_pos)

    def sizeHint(self):
        fm = self.fontMetrics()
        w = sum(fm.horizontalAdvance(t) + (30 if self.icons else 22) for t in self.items) + 4
        return QSize(w, self.height())

    def minimumSizeHint(self):
        return QSize(40 * len(self.items), self.height())

    def currentIndex(self) -> int:
        return self._index

    def setCurrentIndex(self, i: int, animate: bool = True, emit: bool = False):
        i = max(0, min(len(self.items) - 1, i))
        if i == self._index and not emit:
            return
        self._index = i
        if animate and self.isVisible():
            self._anim.stop()
            self._anim.setStartValue(self._pos)
            self._anim.setEndValue(float(i))
            self._anim.start()
        else:
            self._pos = float(i)
            self.update()
        if emit:
            self.currentChanged.emit(i)

    def mousePressEvent(self, e):
        seg = self.width() / max(1, len(self.items))
        i = int(e.position().x() // seg)
        if i != self._index:
            self.setCurrentIndex(i)
            self.currentChanged.emit(i)

    def paintEvent(self, _):
        pal = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal.segment_bg))
        p.drawRoundedRect(r, 8, 8)
        n = len(self.items)
        seg = (r.width() - 4) / n
        pill = QRectF(r.left() + 2 + self._pos * seg, r.top() + 2, seg, r.height() - 4)
        sh = QColor(0, 0, 0, 25 if not pal.dark else 60)
        p.setBrush(sh)
        p.drawRoundedRect(pill.translated(0, 0.8), 6.5, 6.5)
        p.setBrush(QColor(pal.segment_sel))
        p.drawRoundedRect(pill, 6.5, 6.5)
        for i, t in enumerate(self.items):
            cell = QRectF(r.left() + 2 + i * seg, r.top(), seg, r.height())
            if i > 0 and abs(i - self._pos) > 0.6 and abs(i - 1 - self._pos) > 0.6:
                p.setPen(QPen(QColor(pal.separator), 1))
                p.drawLine(QPointF(cell.left(), cell.top() + 7), QPointF(cell.left(), cell.bottom() - 7))
            f = QFont(self.font())
            f.setWeight(QFont.DemiBold if i == self._index else QFont.Normal)
            p.setFont(f)
            p.setPen(QColor(pal.text))
            if self.icons and self.icons[i]:
                fm = p.fontMetrics()
                tw = fm.horizontalAdvance(t) if t else 0
                total = 14 + (5 + tw if t else 0)
                x0 = cell.center().x() - total / 2
                p.drawPixmap(QRectF(x0, cell.center().y() - 7, 14, 14), icons.pixmap(self.icons[i], pal.text, 14),
                             QRectF())
                if t:
                    p.drawText(QRectF(x0 + 19, cell.top(), tw + 4, cell.height()), Qt.AlignVCenter | Qt.AlignLeft, t)
            else:
                p.drawText(cell, Qt.AlignCenter, t)


# --------------------------------------------------------------------------- interruptor
class Switch(QAbstractButton):
    def __init__(self, parent=None, checked=False):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self._k = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(38, 22)
        ThemeManager.get().changed.connect(lambda *_: self.update())

    def _get(self):
        return self._k

    def _set(self, v):
        self._k = v
        self.update()

    knob = Property(float, _get, _set)

    def _animate(self, on):
        self._anim.stop()
        self._anim.setStartValue(self._k)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def paintEvent(self, _):
        pal = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        off = QColor(pal.segment_bg if not pal.dark else "#48484A")
        on = QColor(pal.green)
        c = QColor(
            int(off.red() + (on.red() - off.red()) * self._k),
            int(off.green() + (on.green() - off.green()) * self._k),
            int(off.blue() + (on.blue() - off.blue()) * self._k),
        )
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(QRectF(0, 0, 38, 22), 11, 11)
        x = 2 + self._k * 16
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawEllipse(QRectF(x, 2.6, 18, 18))
        p.setBrush(QColor("white"))
        p.drawEllipse(QRectF(x, 2, 18, 18))


# --------------------------------------------------------------------------- visor de imagen
class ImageView(ThemedWidget):
    """Muestra una imagen ajustada al hueco con esquinas redondeadas."""

    doubleClicked = Signal()

    def __init__(self, placeholder: str = "Sin imagen", parent=None, min_h: int = 120):
        super().__init__(parent)
        self._pm: QPixmap | None = None
        self.placeholder = placeholder
        self.caption = ""
        self.caption_color: str | None = None
        self.setMinimumHeight(min_h)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_array(self, arr: np.ndarray | None):
        self._pm = None if arr is None else QPixmap.fromImage(ndarray_to_qimage(arr))
        self.update()

    def set_pixmap(self, pm: QPixmap | None):
        self._pm = pm
        self.update()

    def mouseDoubleClickEvent(self, _):
        if self._pm is not None:
            self.doubleClicked.emit()

    def paintEvent(self, _):
        pal = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, 10, 10)
        p.fillPath(path, QColor("#000000") if self._pm else QColor(pal.card_alt))
        if self._pm is None or self._pm.isNull():
            p.setPen(QColor(pal.text3))
            p.drawPixmap(QRectF(r.center().x() - 14, r.center().y() - 26, 28, 28),
                         icons.pixmap("photo", pal.text3, 28), QRectF())
            p.setFont(ui_font(9.5))
            p.drawText(r.adjusted(8, 30, -8, 0), Qt.AlignHCenter | Qt.AlignVCenter, self.placeholder)
        else:
            pw, ph = self._pm.width(), self._pm.height()
            s = min(r.width() / pw, r.height() / ph)
            tw, th = pw * s, ph * s
            target = QRectF(r.center().x() - tw / 2, r.center().y() - th / 2, tw, th)
            p.save()
            p.setClipPath(path)
            p.drawPixmap(target, self._pm, QRectF(self._pm.rect()))
            p.restore()
        if self.caption:
            p.setFont(ui_font(8.5, QFont.DemiBold))
            fm = p.fontMetrics()
            w = fm.horizontalAdvance(self.caption) + 14
            box = QRectF(r.left() + 7, r.top() + 7, w, 19)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 150))
            p.drawRoundedRect(box, 9.5, 9.5)
            p.setPen(QColor(self.caption_color or "white"))
            p.drawText(box, Qt.AlignCenter, self.caption)
        p.setPen(QPen(QColor(pal.separator), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 10, 10)


# --------------------------------------------------------------------------- tabla clave/valor
class KeyValueGrid(QWidget):
    def __init__(self, keys: list[tuple[str, str]], columns: int = 2, parent=None):
        super().__init__(parent)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(5)
        self.values: dict[str, QLabel] = {}
        for i, (key, title) in enumerate(keys):
            r, c = divmod(i, columns)
            k = label(title, "Key")
            v = label("—", "Value")
            v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.grid.addWidget(k, r, c * 2)
            self.grid.addWidget(v, r, c * 2 + 1)
            self.values[key] = v
        for c in range(columns):
            self.grid.setColumnStretch(c * 2 + 1, 1)

    def set_values(self, d: dict[str, str]):
        for k, lb in self.values.items():
            lb.setText(d.get(k, "—"))


def hbox(*widgets, spacing=6, margins=(0, 0, 0, 0)) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for w in widgets:
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, int):
            lay.addSpacing(w)
        elif isinstance(w, QWidget):
            lay.addWidget(w)
        else:
            lay.addLayout(w)
    return lay


def vbox(*widgets, spacing=6, margins=(0, 0, 0, 0)) -> QVBoxLayout:
    lay = QVBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for w in widgets:
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, int):
            lay.addSpacing(w)
        elif isinstance(w, QWidget):
            lay.addWidget(w)
        else:
            lay.addLayout(w)
    return lay


# --------------------------------------------------------------------------- botón redondo
class RoundButton(QAbstractButton):
    """Botón circular relleno con el color de acento (reproducir/pausa)."""

    def __init__(self, icon_name: str = "play", size: int = 36, parent=None):
        super().__init__(parent)
        self.icon_name = icon_name
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self._hover = False
        ThemeManager.get().changed.connect(lambda *_: self.update())

    def set_icon_name(self, name: str):
        self.icon_name = name
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def paintEvent(self, _):
        pal = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(pal.accent)
        if self.isDown():
            c = c.darker(115)
        elif self._hover:
            c = c.lighter(110)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawEllipse(r.translated(0, 1))
        p.setBrush(c)
        p.drawEllipse(r)
        s = self.width() * 0.48
        off = 1.2 if self.icon_name == "play" else 0
        p.drawPixmap(QRectF(r.center().x() - s / 2 + off, r.center().y() - s / 2, s, s),
                     icons.pixmap(self.icon_name, "white", int(s)), QRectF())


def fit_to_screen(win, w: int, h: int, margin: int = 60):
    """Redimensiona una ventana sin salirse de la pantalla disponible y la centra."""
    from PySide6.QtGui import QGuiApplication
    scr = QGuiApplication.primaryScreen()
    if scr is None:
        win.resize(w, h)
        return
    av = scr.availableGeometry()
    w, h = min(w, av.width() - margin), min(h, av.height() - margin)
    win.resize(w, h)
    win.move(av.x() + (av.width() - w) // 2, av.y() + (av.height() - h) // 2)
