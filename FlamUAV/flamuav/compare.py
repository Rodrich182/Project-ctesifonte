"""Ventana de comparación A/B: dos instantes lado a lado con imágenes, telemetría y diferencias."""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLineEdit, QToolButton, QVBoxLayout, QWidget

from . import icons
from .inspector import TELEMETRY_KEYS, telemetry_strings
from .processing import STAGES, Params
from .telemetry import Telemetry, bearing, compass, fmt_dist, fmt_time, haversine, parse_time
from .theme import ThemeManager, current, set_native_titlebar_dark
from .video import FrameWorker, VideoInfo
from .widgets import ImageView, KeyValueGrid, SegmentedControl, card, hbox, label, vbox, fit_to_screen

DELTA_KEYS = [
    ("dt", "Δ tiempo"), ("dframes", "Δ fotogramas"),
    ("dist", "Distancia A→B"), ("bearing", "Rumbo A→B"),
    ("path", "Recorrido entre A y B"), ("vmean", "Velocidad media"),
    ("dalt", "Δ altura rel."), ("dhead", "Δ rumbo del dron"),
]


class _Side(QWidget):
    edited = Signal(float)
    goto = Signal(float)

    def __init__(self, letter: str, color_attr: str):
        super().__init__()
        self.letter = letter
        self.color_attr = color_attr
        self.t: float | None = None
        self.fps: float | None = None
        self.tag = label(letter, "Title")
        self.time_edit = QLineEdit()
        self.time_edit.setObjectName("TimeEdit")
        self.time_edit.setFixedWidth(118)
        self.time_edit.setToolTip("mm:ss.mmm, segundos o f<fotograma> y Enter")
        self.time_edit.returnPressed.connect(self._typed)
        self.prev = QToolButton()
        self.prev.setObjectName("Plain")
        self.prev.setToolTip("Fotograma anterior")
        self.prev.clicked.connect(lambda: self._step(-1))
        self.next = QToolButton()
        self.next.setObjectName("Plain")
        self.next.setToolTip("Fotograma siguiente")
        self.next.clicked.connect(lambda: self._step(1))
        self.go = QToolButton()
        self.go.setText("Ir aquí")
        self.go.setToolTip("Llevar la reproducción principal a este instante")
        self.go.clicked.connect(lambda: self.t is not None and self.goto.emit(self.t))
        self.frame_lbl = label("", "Secondary")
        self.view = ImageView("Sin fotograma", min_h=260)
        self.info = label("", "Tertiary", wrap=True)
        self.kv = KeyValueGrid(TELEMETRY_KEYS, columns=2)
        c = card()
        cl = QVBoxLayout(c)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.addWidget(self.kv)
        self.setLayout(vbox(hbox(self.tag, self.prev, self.time_edit, self.next, self.frame_lbl, None, self.go),
                            self.view, self.info, c, spacing=8))
        ThemeManager.get().changed.connect(self._theme)
        self._theme(current())

    def _theme(self, pal):
        col = getattr(pal, self.color_attr)
        self.tag.setStyleSheet(f"color: {col}; font-size: 20px; font-weight: 800;")
        self.view.caption_color = col
        self.prev.setIcon(icons.icon("step_back", pal.text, 14))
        self.next.setIcon(icons.icon("step_fwd", pal.text, 14))

    def _typed(self):
        t = parse_time(self.time_edit.text(), self.fps)
        if t is not None:
            self.edited.emit(t)

    def _step(self, d):
        if self.t is None:
            return
        step = 1 / self.fps if self.fps else 0.1
        self.edited.emit(max(0.0, self.t + d * step))


class CompareWindow(QWidget):
    markerEdited = Signal(str, float)   # "A"/"B", t
    gotoTime = Signal(float)
    swapRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Window)
        self.setObjectName("Root")
        self.setWindowTitle("FlamUAV · Comparar A / B")
        fit_to_screen(self, 1280, 860)
        self.video: VideoInfo | None = None
        self.tel: Telemetry | None = None
        self.params = Params(preview_max=1280)
        self.a: float | None = None
        self.b: float | None = None
        self.workers = {"A": FrameWorker("A"), "B": FrameWorker("B")}
        for k, w in self.workers.items():
            w.frameReady.connect(self._on_frame)
        self._results = {}

        self.seg = SegmentedControl(STAGES)
        self.seg.setMinimumWidth(520)
        self.seg.setMaximumWidth(640)
        self.seg.currentChanged.connect(lambda *_: self.refresh_images())
        swap = QToolButton()
        swap.setText(" Intercambiar")
        swap.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        swap.clicked.connect(self.swapRequested.emit)
        self.swap_btn = swap
        title = label("Comparar instantes", "Title")
        sub = label("Ajusta cada instante al fotograma exacto con ◀ ▶ o escribiendo el tiempo", "Subtitle")

        self.side = {"A": _Side("A", "marker_a"), "B": _Side("B", "marker_b")}
        for k, s in self.side.items():
            s.edited.connect(lambda t, k=k: self.markerEdited.emit(k, t))
            s.goto.connect(self.gotoTime.emit)

        dcard = card()
        dl = QVBoxLayout(dcard)
        dl.setContentsMargins(14, 10, 14, 12)
        dl.addWidget(label("Diferencias", "Value"))
        self.delta = KeyValueGrid(DELTA_KEYS, columns=4)
        dl.addWidget(self.delta)

        lay = vbox(hbox(vbox(title, sub, spacing=2), None, self.seg, swap),
                   hbox(self.side["A"], self.side["B"], spacing=16),
                   dcard, spacing=12, margins=(18, 14, 18, 16))
        self.setLayout(lay)
        ThemeManager.get().changed.connect(self._theme)
        self._theme(current())

    def _theme(self, pal):
        self.swap_btn.setIcon(icons.icon("swap", pal.text, 14))
        set_native_titlebar_dark(self, pal.dark)

    # ---------------------------------------------------------------- datos
    def set_sources(self, video: VideoInfo | None, tel: Telemetry | None):
        self.video, self.tel = video, tel
        self._results.clear()
        for k, w in self.workers.items():
            if video is not None:
                w.open(video.path)
            self.side[k].fps = video.fps if video else None
        self.refresh()

    def set_params(self, params: Params):
        self.params = params.with_(preview_max=1280)
        self.refresh_images()

    def set_markers(self, a, b):
        self.a, self.b = a, b
        self.refresh()

    def stage(self) -> str:
        return STAGES[self.seg.currentIndex()]

    def refresh(self):
        for k, t in (("A", self.a), ("B", self.b)):
            s = self.side[k]
            s.t = t
            frame = self.video.frame_at(t) if (self.video and t is not None) else None
            s.time_edit.setText(fmt_time(t) if t is not None else "")
            s.frame_lbl.setText("" if frame is None else f"fotograma {frame:,}".replace(",", "."))
            samp = self.tel.sample(t) if (self.tel and t is not None) else None
            s.kv.set_values(telemetry_strings(samp, t or 0.0, frame, self.video.fps if self.video else None)
                            if t is not None else {})
        self._deltas()
        self.refresh_images()

    def refresh_images(self):
        st = self.stage()
        for k, t in (("A", self.a), ("B", self.b)):
            s = self.side[k]
            s.view.caption = f"{k} · {st}"
            if self.video is None or t is None:
                s.view.placeholder = "Sin vídeo" if self.video is None else f"Marca {k} sin fijar"
                s.view.set_array(None)
                s.info.setText("")
                continue
            self.workers[k].request(self.video.frame_at(t), [st], self.params)

    def _on_frame(self, res):
        s = self.side.get(res.tag)
        if s is None:
            return
        out = res.stages.get(self.stage())
        if out is not None:
            s.view.set_array(out.image)
            s.info.setText(out.info)

    def _deltas(self):
        d = {}
        if self.a is not None and self.b is not None:
            dt = self.b - self.a
            d["dt"] = f"{dt:+.3f} s"
            if self.video:
                d["dframes"] = f"{self.video.frame_at(self.b) - self.video.frame_at(self.a):+,d}".replace(",", ".")
            if self.tel:
                sa, sb = self.tel.sample(self.a), self.tel.sample(self.b)
                dist = haversine(sa["lat"], sa["lon"], sb["lat"], sb["lon"])
                d["dist"] = fmt_dist(dist)
                d["bearing"] = compass(bearing(sa["lat"], sa["lon"], sb["lat"], sb["lon"])) if dist > 0.2 else "—"
                path = abs(sb["dist"] - sa["dist"])
                d["path"] = fmt_dist(path)
                d["vmean"] = f"{path / abs(dt):.1f} m/s" if abs(dt) > 1e-6 else "—"
                if not (math.isnan(sa["rel_alt"]) or math.isnan(sb["rel_alt"])):
                    d["dalt"] = f"{sb['rel_alt'] - sa['rel_alt']:+.1f} m"
                if not (math.isnan(sa["heading"]) or math.isnan(sb["heading"])):
                    dh = (sb["heading"] - sa["heading"] + 180) % 360 - 180
                    d["dhead"] = f"{dh:+.1f}°"
        self.delta.set_values(d)

    def closeEvent(self, e):
        super().closeEvent(e)

    def shutdown(self):
        for w in self.workers.values():
            w.shutdown()
