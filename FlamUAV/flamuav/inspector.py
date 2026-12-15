"""Panel derecho: etapas de imagen del fotograma actual, parámetros y telemetría."""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QDoubleSpinBox, QFormLayout, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QGridLayout,
    QScrollArea, QSpinBox, QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

from . import icons
from .processing import STAGE_HELP, STAGES, Params
from .telemetry import compass, fmt_dist, fmt_time
from .theme import ThemeManager, current, set_native_titlebar_dark
from .widgets import ImageView, KeyValueGrid, SegmentedControl, card, hbox, label, ndarray_to_qimage, vbox, fit_to_screen

TELEMETRY_KEYS = [
    ("time", "Tiempo vídeo"), ("frame", "Fotograma"),
    ("datetime", "Fecha y hora"), ("frame_cnt", "FrameCnt SRT"),
    ("lat", "Latitud"), ("lon", "Longitud"),
    ("rel_alt", "Altura rel."), ("abs_alt", "Altura abs."),
    ("speed", "Velocidad"), ("vspeed", "Vel. vertical"),
    ("heading", "Rumbo"), ("dist", "Recorrido"),
    ("iso", "ISO"), ("shutter", "Obturador"),
    ("fnum", "Apertura"), ("ev", "EV"),
    ("focal_len", "Focal"), ("ct", "Temp. color"),
]


def telemetry_strings(s: dict | None, t: float, frame: int | None, fps: float | None) -> dict:
    d = {"time": fmt_time(t), "frame": "—" if frame is None else f"{frame:,}".replace(",", ".")}
    if not s:
        return d
    def f(v, fmt):
        return "—" if v is None or (isinstance(v, float) and math.isnan(v)) else fmt.format(v)
    d.update({
        "datetime": (s.get("datetime") or "—")[5:] if s.get("datetime") else "—",
        "frame_cnt": f(s.get("frame_cnt"), "{:d}"),
        "lat": f(s["lat"], "{:.6f}°"),
        "lon": f(s["lon"], "{:.6f}°"),
        "rel_alt": f(s["rel_alt"], "{:.1f} m"),
        "abs_alt": f(s["abs_alt"], "{:.1f} m"),
        "speed": f(s["speed"], "{:.1f} m/s") + (f"  ({s['speed'] * 3.6:.0f} km/h)" if not math.isnan(s["speed"]) else ""),
        "vspeed": f(s["vspeed"], "{:+.1f} m/s"),
        "heading": compass(s["heading"]),
        "dist": fmt_dist(s["dist"]),
        "iso": s.get("iso") or "—",
        "shutter": s.get("shutter") or "—",
        "fnum": ("f/" + s["fnum"]) if s.get("fnum") else "—",
        "ev": s.get("ev") or "—",
        "focal_len": (s["focal_len"] + " mm") if s.get("focal_len") else "—",
        "ct": (s["ct"] + " K") if s.get("ct") else "—",
    })
    return d


# --------------------------------------------------------------------------- visor ampliado
class _ZoomView(QGraphicsView):
    hovered = Signal(int, int)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.item = QGraphicsPixmapItem()
        self.item.setTransformationMode(Qt.FastTransformation)
        self.scene().addItem(self.item)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setRenderHint(QPainter.SmoothPixmapTransform, False)
        self.setMouseTracking(True)
        self.setFrameShape(QGraphicsView.NoFrame)

    def wheelEvent(self, e: QWheelEvent):
        f = 1.25 if e.angleDelta().y() > 0 else 0.8
        self.scale(f, f)

    def mouseMoveEvent(self, e):
        pt = self.mapToScene(e.position().toPoint())
        self.hovered.emit(int(pt.x()), int(pt.y()))
        super().mouseMoveEvent(e)


class ImageViewerWindow(QWidget):
    """Ventana a resolución real con zoom (rueda) y lectura del valor de píxel."""

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Window)
        self.setObjectName("Root")
        fit_to_screen(self, 1100, 720)
        self.arr: np.ndarray | None = None
        self.view = _ZoomView()
        self.view.hovered.connect(self._on_hover)
        self.title = label("", "Title")
        self.status = label("Rueda: zoom · arrastrar: mover · doble clic en el inspector para abrir", "Secondary")
        fit = QToolButton()
        fit.setText("Ajustar")
        fit.clicked.connect(self.fit)
        one = QToolButton()
        one.setText("100 %")
        one.clicked.connect(lambda: (self.view.resetTransform()))
        lay = vbox(hbox(self.title, None, one, fit), self.view, self.status, spacing=8, margins=(14, 12, 14, 10))
        self.setLayout(lay)
        ThemeManager.get().changed.connect(self._theme)
        self._theme(current())

    def _theme(self, pal):
        self.view.setBackgroundBrush(QColor("#111113" if pal.dark else "#E9E9EE"))
        set_native_titlebar_dark(self, pal.dark)

    def show_array(self, arr: np.ndarray, title: str):
        first = self.arr is None or self.arr.shape[:2] != arr.shape[:2]
        self.arr = arr
        self.view.item.setPixmap(QPixmap.fromImage(ndarray_to_qimage(arr)))
        self.view.scene().setSceneRect(QRectF(0, 0, arr.shape[1], arr.shape[0]))
        self.title.setText(title)
        self.setWindowTitle(f"FlamUAV · {title}")
        self.show()
        self.raise_()
        if first:
            QTimer.singleShot(0, self.fit)

    def fit(self):
        self.view.fitInView(self.view.item, Qt.KeepAspectRatio)

    def _on_hover(self, x, y):
        a = self.arr
        if a is None or not (0 <= x < a.shape[1] and 0 <= y < a.shape[0]):
            return
        v = a[y, x]
        val = f"gris {int(v)}" if a.ndim == 2 else f"B {v[0]}  G {v[1]}  R {v[2]}"
        self.status.setText(f"x {x}  y {y}   ·   {val}   ·   {a.shape[1]}×{a.shape[0]} px")


# --------------------------------------------------------------------------- inspector
class Inspector(QWidget):
    stagesChanged = Signal()
    paramsChanged = Signal(object)
    openViewer = Signal(str)

    ALL = "Todas"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Inspector")
        self.setMinimumWidth(340)
        self.params = Params()
        self._last = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(10)

        # cabecera
        self.title = label("Fotograma", "Title")
        self.badge = label("—", "Badge")
        self.expand = QToolButton()
        self.expand.setObjectName("Plain")
        self.expand.setToolTip("Abrir a resolución real (doble clic en la imagen)")
        self.expand.clicked.connect(lambda: self.openViewer.emit(self.current_stage()))
        lay.addLayout(hbox(self.title, self.badge, None, self.expand))

        # etapas
        self.seg = SegmentedControl([("Escala" if st == "Reescalado" else st) for st in STAGES] + [self.ALL], compact=True)
        self.seg.currentChanged.connect(self._on_stage)
        lay.addWidget(self.seg)

        self.stack = QStackedWidget()
        self.single = ImageView("Sin vídeo cargado", min_h=240)
        self.single.doubleClicked.connect(lambda: self.openViewer.emit(self.current_stage()))
        self.stack.addWidget(self.single)
        grid_w = QWidget()
        grid = QGridLayout(grid_w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        self.thumbs: dict[str, ImageView] = {}
        for i, st in enumerate(STAGES):
            v = ImageView("—", min_h=110)
            v.caption = st
            v.doubleClicked.connect(lambda s=st: self.openViewer.emit(s))
            grid.addWidget(v, i // 2, i % 2)
            self.thumbs[st] = v
        self.stack.addWidget(grid_w)
        self.stack.setMinimumHeight(250)
        lay.addWidget(self.stack, 1)

        self.info = label("", "Secondary", wrap=True)
        self.help = label(STAGE_HELP[STAGES[0]], "Tertiary", wrap=True)
        self.timing = label("", "Tertiary")
        lay.addWidget(self.info)
        lay.addWidget(self.help)
        lay.addWidget(self.timing)

        # resultado del pipeline
        lay.addWidget(self._loc_card())

        # parámetros
        lay.addWidget(self._params_card())

        # telemetría
        tcard = card()
        tl = QVBoxLayout(tcard)
        tl.setContentsMargins(14, 10, 14, 12)
        tl.setSpacing(8)
        self.tel_title = label("Telemetría", "Value")
        tl.addLayout(hbox(self.tel_title, None))
        self.kv = KeyValueGrid(TELEMETRY_KEYS, columns=2)
        tl.addWidget(self.kv)
        lay.addWidget(tcard)

        ThemeManager.get().changed.connect(self._theme)
        self._theme(current())

    def _theme(self, pal):
        self.expand.setIcon(icons.icon("expand", pal.text2, 16))
        self.p_toggle.setIcon(icons.icon("chevron_down" if self.p_body.isVisible() else "chevron_right", pal.text2, 14))

    # ---------------------------------------------------------------- localización
    LOC_KEYS = [("status", "Estado"), ("err", "Error"), ("inliers", "Inliers"), ("good", "Buenas corresp."),
                ("rank", "Candidato elegido"), ("scale", "Escala tesela"), ("time_ms", "Tiempo"),
                ("frame_id", "Fotograma dataset")]

    def _loc_card(self):
        c = card()
        self.loc_card = c
        v = QVBoxLayout(c)
        v.setContentsMargins(14, 10, 14, 12)
        v.setSpacing(8)
        self.loc_title = label("Localización (pipeline)", "Value")
        self.loc_badge = label("", "Badge")
        v.addLayout(hbox(self.loc_title, None, self.loc_badge))
        self.loc_note = label("", "Tertiary", wrap=True)
        v.addWidget(self.loc_note)
        self.loc_kv = KeyValueGrid(self.LOC_KEYS, columns=2)
        v.addWidget(self.loc_kv)
        self.loc_tile = ImageView("Sin tesela elegida", min_h=170)
        self.loc_tile.caption = "Tesela elegida"
        self.loc_tile.doubleClicked.connect(lambda: self._open_tile(self._tile_paths[0] if self._tile_paths else None))
        v.addWidget(self.loc_tile)
        v.addWidget(label("Candidatos top-K (recuperación)", "Key"))
        row = QGridLayout()
        row.setSpacing(5)
        self.loc_thumbs = []
        for i in range(5):
            tv = ImageView("—", min_h=62)
            tv.setMaximumHeight(80)
            tv.doubleClicked.connect(lambda i=i: self._open_tile(self._topk_paths[i] if i < len(self._topk_paths) else None))
            row.addWidget(tv, 0, i)
            self.loc_thumbs.append(tv)
        v.addLayout(row)
        self._tile_paths: list = []
        self._topk_paths: list = []
        self._img_cache: dict = {}
        self._loc_key = None
        c.setVisible(False)
        return c

    openTile = Signal(str)

    def _open_tile(self, path):
        if path:
            self.openTile.emit(str(path))

    def _thumb(self, path, max_w=520):
        import cv2
        key = (str(path), max_w)
        if key in self._img_cache:
            return self._img_cache[key]
        img = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if img is not None and img.shape[1] > max_w:
            s = max_w / img.shape[1]
            img = cv2.resize(img, (max_w, int(img.shape[0] * s)), interpolation=cv2.INTER_AREA)
        if len(self._img_cache) > 120:
            self._img_cache.pop(next(iter(self._img_cache)))
        self._img_cache[key] = img
        return img

    def set_results_visible(self, on: bool):
        self.loc_card.setVisible(on)
        self._loc_key = None

    def show_localization(self, res, i, t):
        """res: Results; i: índice del fotograma procesado más cercano (o None)."""
        if res is None:
            return
        if i is None:
            if self._loc_key == ("none",):
                return
            self._loc_key = ("none",)
            nxt = res.t[res.t > t]
            self.loc_badge.setText("—")
            self.loc_note.setText("El pipeline no procesó este instante."
                                  + (f" Siguiente fotograma procesado en {fmt_time(float(nxt[0]))}." if len(nxt) else ""))
            self.loc_kv.set_values({})
            self.loc_tile.set_array(None)
            for tv in self.loc_thumbs:
                tv.set_array(None)
                tv.caption = ""
            return
        key = (id(res), i)
        if key == self._loc_key:
            return
        self._loc_key = key
        r = res.row(i)
        ok = r["status"] == "OK"
        self.loc_badge.setText(r["status"])
        pal = current()
        col = pal.green if ok else pal.red
        self.loc_badge.setStyleSheet(f"background: {col}; color: white; border-radius: 8px; padding: 1px 7px;"
                                     f" font-size: 11px; font-weight: 700;")
        self.loc_note.setText(f"Fotograma del dataset #{r['frame_id']} en {fmt_time(r['t'])}"
                              f" (Δ {abs(r['t'] - t) * 1000:.0f} ms respecto al cursor)")
        def num(v, fmt):
            return "—" if v is None or (isinstance(v, float) and math.isnan(v)) else fmt.format(v)
        self.loc_kv.set_values({
            "status": r["status"], "err": fmt_dist(r["err"]) if ok else "—",
            "inliers": num(r["inliers"], "{:.0f}"), "good": num(r["good"], "{:.0f}"),
            "rank": num(r["rank"], "#{:.0f}"), "scale": num(r["scale"], "×{:g}"),
            "time_ms": num(r["time_ms"] / 1000, "{:.1f} s"), "frame_id": str(r["frame_id"]),
        })
        self._tile_paths = [res.resolve(r["tile_path"])] if r["tile_path"] else []
        if self._tile_paths:
            img = self._thumb(self._tile_paths[0])
            self.loc_tile.set_array(img)
            self.loc_tile.placeholder = "No se encuentra la tesela"
        else:
            self.loc_tile.placeholder = "Sin tesela: el emparejamiento falló" if not ok else "Sin tesela"
            self.loc_tile.set_array(None)
        cands = res.topk.get(r["frame_id"], [])[:5]
        self._topk_paths = [res.resolve(c[2]) for c in cands]
        for j, tv in enumerate(self.loc_thumbs):
            if j < len(cands):
                rank, sim, _, tid = cands[j]
                tv.caption = f"#{rank} · {sim:.2f}"
                tv.set_array(self._thumb(self._topk_paths[j], 200))
            else:
                tv.caption = ""
                tv.placeholder = "—" if res.topk else "sin top-K"
                tv.set_array(None)

    # ---------------------------------------------------------------- parámetros
    def _params_card(self):
        c = card()
        v = QVBoxLayout(c)
        v.setContentsMargins(14, 8, 14, 10)
        self.p_toggle = QToolButton()
        self.p_toggle.setObjectName("Plain")
        self.p_toggle.setText("  Parámetros de preprocesado")
        self.p_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.p_toggle.setCursor(Qt.PointingHandCursor)
        v.addWidget(self.p_toggle, 0, Qt.AlignLeft)
        self.p_body = QWidget()
        form = QFormLayout(self.p_body)
        form.setContentsMargins(4, 6, 0, 0)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(6)
        form.setLabelAlignment(Qt.AlignLeft)

        def spin(lo, hi, val, step=1, suffix=""):
            s = QSpinBox()
            s.setRange(lo, hi)
            s.setValue(val)
            s.setSingleStep(step)
            s.setSuffix(suffix)
            s.setAlignment(Qt.AlignRight)
            s.valueChanged.connect(self._params_edited)
            return s

        p = self.params
        self.w_width = spin(64, 4096, p.target_width, 32, " px")
        self.w_clip = QDoubleSpinBox()
        self.w_clip.setRange(0.5, 20)
        self.w_clip.setSingleStep(0.5)
        self.w_clip.setValue(p.clahe_clip)
        self.w_clip.setAlignment(Qt.AlignRight)
        self.w_clip.valueChanged.connect(self._params_edited)
        self.w_tile = spin(2, 32, p.clahe_tile)
        self.w_lo = spin(0, 500, p.canny_lo, 5)
        self.w_hi = spin(0, 800, p.canny_hi, 5)
        self.w_orb = spin(50, 10000, p.orb_n, 50)
        for text, w in (("Ancho reescalado", self.w_width), ("CLAHE · límite", self.w_clip),
                        ("CLAHE · rejilla", self.w_tile), ("Canny · umbral bajo", self.w_lo),
                        ("Canny · umbral alto", self.w_hi), ("ORB · máx. puntos", self.w_orb)):
            form.addRow(label(text, "Key"), w)
        v.addWidget(self.p_body)
        self.p_body.setVisible(False)
        self.p_toggle.clicked.connect(self._toggle_params)
        self._debounce = QTimer(self, singleShot=True, interval=180)
        self._debounce.timeout.connect(lambda: self.paramsChanged.emit(self.params))
        return c

    def _toggle_params(self):
        self.p_body.setVisible(not self.p_body.isVisible())
        self._theme(current())

    def _params_edited(self, *_):
        self.params = self.params.with_(
            target_width=self.w_width.value(), clahe_clip=self.w_clip.value(), clahe_tile=self.w_tile.value(),
            canny_lo=self.w_lo.value(), canny_hi=self.w_hi.value(), orb_n=self.w_orb.value(),
        )
        self._debounce.start()

    def set_preview_max(self, px: int):
        self.params = self.params.with_(preview_max=px)
        self.paramsChanged.emit(self.params)

    # ---------------------------------------------------------------- etapas
    def current_stage(self) -> str:
        i = self.seg.currentIndex()
        return STAGES[0] if i >= len(STAGES) else STAGES[i]

    def requested_stages(self) -> list[str]:
        i = self.seg.currentIndex()
        return list(STAGES) if i >= len(STAGES) else [STAGES[i]]

    def _on_stage(self, i):
        self.stack.setCurrentIndex(1 if i >= len(STAGES) else 0)
        self.help.setText("Doble clic en cualquier miniatura para verla a resolución real."
                          if i >= len(STAGES) else STAGE_HELP[STAGES[i]])
        if self._last is not None:
            self.show_result(self._last)  # lo que ya esté calculado
        self.stagesChanged.emit()

    def show_result(self, res, fps: float | None = None):
        self._last = res
        if fps:
            self._fps = fps
        fps = getattr(self, "_fps", None)
        t = res.index / fps if fps else 0
        self.badge.setText(f"#{res.index:,}".replace(",", ".") + f" · {fmt_time(t)}")
        i = self.seg.currentIndex()
        if i >= len(STAGES):
            for st, view in self.thumbs.items():
                out = res.stages.get(st)
                view.set_array(None if out is None else out.image)
            infos = [f"{k}: {v.ms:.0f} ms" for k, v in res.stages.items()]
            self.info.setText(" · ".join(infos))
        else:
            st = STAGES[i]
            out = res.stages.get(st)
            if out is not None:
                self.single.set_array(out.image)
                self.info.setText(out.info)
        proc = sum(v.ms for v in res.stages.values())
        self.timing.setText(f"Decodificación {res.decode_ms:.0f} ms · procesado {proc:.0f} ms")

    def clear_image(self, msg: str = "Sin vídeo cargado"):
        self._last = None
        self.single.placeholder = msg
        self.single.set_array(None)
        for v in self.thumbs.values():
            v.set_array(None)
        self.info.setText("")
        self.timing.setText("")
        self.badge.setText("—")

    def set_telemetry(self, s: dict | None, t: float, frame: int | None, fps: float | None):
        self.kv.set_values(telemetry_strings(s, t, frame, fps))
        if s is None and frame is None:
            self.badge.setText(fmt_time(t))
