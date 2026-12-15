"""Lienzo de mapa con teselas (PNOA del IGN, satélite, callejeros) y la trayectoria del dron."""
from __future__ import annotations

import math
import time
from collections import OrderedDict
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QObject, QPointF, QRectF, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkDiskCache, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QToolButton

from . import icons
from .results import Results, err_color_attr
from .telemetry import Telemetry, fmt_dist, fmt_time
from .theme import current, ui_font
from .widgets import ThemedWidget

TILE = 256


@dataclass(frozen=True)
class TileProvider:
    name: str
    url: str | None
    max_zoom: int
    attribution: str
    dark_variant: str | None = None
    light_variant: str | None = None


_IGN = ("https://www.ign.es/wmts/{svc}?request=GetTile&service=WMTS&VERSION=1.0.0&Layer={layer}"
        "&Style=default&Format={fmt}&TileMatrixSet=GoogleMapsCompatible&TileMatrix={{z}}&TileRow={{y}}&TileCol={{x}}")

PROVIDERS: list[TileProvider] = [
    TileProvider("Ortofoto PNOA (IGN)", _IGN.format(svc="pnoa-ma", layer="OI.OrthoimageCoverage", fmt="image/jpeg"),
                 20, "PNOA cedido por © Instituto Geográfico Nacional"),
    TileProvider("Satélite (Esri World Imagery)",
                 "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                 19, "Imágenes © Esri, Maxar, Earthstar Geographics"),
    TileProvider("Mapa base IGN", _IGN.format(svc="ign-base", layer="IGNBaseTodo", fmt="image/jpeg"),
                 19, "© Instituto Geográfico Nacional"),
    TileProvider("Callejero claro (CARTO)", "https://basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png",
                 20, "© OpenStreetMap · © CARTO", dark_variant="Callejero oscuro (CARTO)"),
    TileProvider("Callejero oscuro (CARTO)", "https://basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png",
                 20, "© OpenStreetMap · © CARTO", light_variant="Callejero claro (CARTO)"),
    TileProvider("OpenStreetMap", "https://tile.openstreetmap.org/{z}/{x}/{y}.png", 19, "© colaboradores de OpenStreetMap"),
    TileProvider("Sin mapa (cuadrícula)", None, 22, ""),
]
PROVIDER_BY_NAME = {p.name: p for p in PROVIDERS}


def lonlat_to_world(lon: float, lat: float) -> tuple[float, float]:
    s = math.sin(math.radians(max(-85.05, min(85.05, lat))))
    return (lon + 180) / 360, 0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)


def world_to_lonlat(x: float, y: float) -> tuple[float, float]:
    lon = x * 360 - 180
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y))))
    return lon, lat


# --------------------------------------------------------------------------- descarga
class TileLoader(QObject):
    updated = Signal()
    MAX_INFLIGHT = 8
    MEM_TILES = 900

    def __init__(self, parent=None):
        super().__init__(parent)
        self.nam = QNetworkAccessManager(self)
        cache = QNetworkDiskCache(self)
        base = QStandardPaths.writableLocation(QStandardPaths.CacheLocation) or "."
        cache.setCacheDirectory(base + "/tiles")
        cache.setMaximumCacheSize(600 * 2**20)
        self.nam.setCache(cache)
        self.mem: OrderedDict = OrderedDict()
        self.queue: list = []
        self.inflight: dict = {}
        self.failed: dict = {}
        self.wanted: set = set()
        self.errors = 0
        self._emit_timer = QTimer(self, singleShot=True, interval=30)
        self._emit_timer.timeout.connect(self.updated.emit)

    def cached(self, key) -> QPixmap | None:
        pm = self.mem.get(key)
        if pm is not None:
            self.mem.move_to_end(key)
        return pm

    def want(self, provider: TileProvider, z: int, x: int, y: int) -> QPixmap | None:
        key = (provider.name, z, x, y)
        pm = self.cached(key)
        if pm is not None:
            return pm
        self.wanted.add(key)
        if key in self.inflight or key in self.queue:
            return None
        if key in self.failed and time.monotonic() - self.failed[key] < 30:
            return None
        self.queue.append((key, provider.url.format(z=z, x=x, y=y)))
        return None

    def begin_frame(self):
        self.wanted = set()

    def end_frame(self):
        # descartar lo que ya no se ve y lanzar descargas
        self.queue = [q for q in self.queue if q[0] in self.wanted]
        # lo último que se pidió (centro de pantalla) primero
        self._pump()

    def _pump(self):
        while self.queue and len(self.inflight) < self.MAX_INFLIGHT:
            key, url = self.queue.pop(0)
            req = QNetworkRequest(QUrl(url))
            req.setRawHeader(b"User-Agent", b"FlamUAV/0.1 (TFM geolocalizacion de drones; Qt)")
            req.setAttribute(QNetworkRequest.CacheLoadControlAttribute, QNetworkRequest.PreferCache)
            reply = self.nam.get(req)
            self.inflight[key] = reply
            reply.finished.connect(lambda k=key, r=reply: self._done(k, r))

    def _done(self, key, reply: QNetworkReply):
        self.inflight.pop(key, None)
        ok = False
        if reply.error() == QNetworkReply.NoError:
            pm = QPixmap()
            if pm.loadFromData(bytes(reply.readAll())):
                self.mem[key] = pm
                if len(self.mem) > self.MEM_TILES:
                    self.mem.popitem(last=False)
                ok = True
        if not ok:
            self.failed[key] = time.monotonic()
            self.errors += 1
        reply.deleteLater()
        self._pump()
        if not self._emit_timer.isActive():
            self._emit_timer.start()

    def clear_failures(self):
        self.failed.clear()


# --------------------------------------------------------------------------- vista
class MapView(ThemedWidget):
    seekRequested = Signal(float)
    followChanged = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(320, 240)
        self.loader = TileLoader(self)
        self.loader.updated.connect(self.update)
        self.provider: TileProvider = PROVIDERS[0]
        self.zoom = 6.0
        self.cx, self.cy = lonlat_to_world(-3.7, 40.2)  # España
        self.tel: Telemetry | None = None
        self.t = 0.0
        self.follow = True
        self.marker_a: float | None = None
        self.marker_b: float | None = None
        self._drag = None
        self._moved = False
        self._hover = None  # (sx, sy, t)
        self._track = None  # (t, wx, wy) diezmado
        self._cursor_ll = None
        self.results: Results | None = None
        self.show_results = True
        self._build_hud()

    # ---------------------------------------------------------------- HUD
    def _build_hud(self):
        self.hud_buttons = {}
        specs = [
            ("plus", "Acercar (rueda del ratón)", lambda: self.zoom_by(1)),
            ("minus", "Alejar", lambda: self.zoom_by(-1)),
            ("fit", "Encuadrar trayectoria completa", self.fit_track),
            ("locate", "Centrar en el dron", self.center_on_drone),
            ("follow", "Seguir al dron durante la reproducción (F)", None),
        ]
        for name, tip, fn in specs:
            b = QToolButton(self)
            b.setObjectName("Hud")
            b.setToolTip(tip)
            b.setFixedSize(34, 34)
            b.setCursor(Qt.PointingHandCursor)
            if fn:
                b.clicked.connect(fn)
            self.hud_buttons[name] = b
        fb = self.hud_buttons["follow"]
        fb.setCheckable(True)
        fb.setChecked(True)
        fb.toggled.connect(self.set_follow)
        self.on_theme()

    def on_theme(self):
        pal = current()
        for name, b in self.hud_buttons.items():
            col = "white" if (name == "follow" and b.isChecked()) else pal.text
            b.setIcon(icons.icon(name, col, 18))
        self.update()

    def resizeEvent(self, e):
        x = self.width() - 46
        y = 12
        for i, name in enumerate(["plus", "minus", "fit", "locate", "follow"]):
            gap = 10 if i in (2,) else 2
            if i == 4:
                gap = 10
            if i:
                y += gap
            self.hud_buttons[name].move(x, y)
            y += 34
        super().resizeEvent(e)

    # ---------------------------------------------------------------- API
    def set_provider(self, name: str):
        self.provider = PROVIDER_BY_NAME.get(name, PROVIDERS[0])
        self.loader.clear_failures()
        self.zoom = min(self.zoom, self.provider.max_zoom + 3)
        self.update()

    def set_telemetry(self, tel: Telemetry | None):
        self.tel = tel
        self._track = None
        if tel is not None and tel.n:
            step = 0.2
            ts = np.arange(tel.t[0], tel.t[-1], step)
            idx = np.unique(np.clip(np.searchsorted(tel.t, ts), 0, tel.n - 1))
            idx = np.unique(np.concatenate([idx, [tel.n - 1]]))
            self._track = (tel.t[idx], tel.wx[idx], tel.wy[idx])
            self.fit_track()
        self.update()

    def set_time(self, t: float):
        self.t = t
        if self.follow and self.tel is not None:
            wx, wy, *_ = self.tel.position_at(t)
            self.cx, self.cy = wx, wy
        self.update()

    def set_markers(self, a: float | None, b: float | None):
        self.marker_a, self.marker_b = a, b
        self.update()

    def set_results(self, res: Results | None):
        self.results = res
        self.update()

    def set_follow(self, on: bool):
        if self.follow == on:
            return
        self.follow = on
        fb = self.hud_buttons["follow"]
        if fb.isChecked() != on:
            fb.blockSignals(True)
            fb.setChecked(on)
            fb.blockSignals(False)
        self.on_theme()
        if on:
            self.center_on_drone()
        self.followChanged.emit(on)

    def fit_track(self):
        if self._track is None:
            return
        _, wx, wy = self._track
        x0, x1, y0, y1 = wx.min(), wx.max(), wy.min(), wy.max()
        self.cx, self.cy = (x0 + x1) / 2, (y0 + y1) / 2
        span = max(x1 - x0, (y1 - y0) * self.width() / max(1, self.height()), 1e-9)
        z = math.log2(max(1, self.width() - 140) / (TILE * span))
        self.zoom = max(3.0, min(self.provider.max_zoom + 1.0, z))
        if self.follow:
            self.set_follow(False)
        self.update()

    def center_on_drone(self):
        if self.tel is None:
            return
        self.cx, self.cy, *_ = self.tel.position_at(self.t)
        self.zoom = max(self.zoom, 16.5)
        self.update()

    def zoom_by(self, dz: float, anchor: QPointF | None = None):
        old = self.zoom
        new = max(2.0, min(self.provider.max_zoom + 3.0, old + dz))
        if anchor is not None and not self.follow:
            wx, wy = self.screen_to_world(anchor)
            W = TILE * 2 ** new
            self.cx = wx - (anchor.x() - self.width() / 2) / W
            self.cy = wy - (anchor.y() - self.height() / 2) / W
        self.zoom = new
        self.update()

    # ---------------------------------------------------------------- geometría
    def world_size(self) -> float:
        return TILE * 2 ** self.zoom

    def world_to_screen(self, wx, wy):
        W = self.world_size()
        return (wx - self.cx) * W + self.width() / 2, (wy - self.cy) * W + self.height() / 2

    def screen_to_world(self, pos: QPointF):
        W = self.world_size()
        return self.cx + (pos.x() - self.width() / 2) / W, self.cy + (pos.y() - self.height() / 2) / W

    def meters_per_pixel(self) -> float:
        _, lat = world_to_lonlat(self.cx, self.cy)
        return 40075016.686 * math.cos(math.radians(lat)) / self.world_size()

    # ---------------------------------------------------------------- ratón
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = (e.position(), self.cx, self.cy)
            self._moved = False
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        pos = e.position()
        self._cursor_ll = world_to_lonlat(*self.screen_to_world(pos))
        if self._drag is not None:
            p0, cx0, cy0 = self._drag
            d = pos - p0
            if abs(d.x()) + abs(d.y()) > 3:
                if not self._moved and self.follow:
                    self.set_follow(False)
                self._moved = True
            if self._moved:
                W = self.world_size()
                self.cx = cx0 - d.x() / W
                self.cy = cy0 - d.y() / W
        else:
            self._hover = self._nearest_track_point(pos)
            self.setCursor(Qt.PointingHandCursor if self._hover else Qt.OpenHandCursor)
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._drag is not None:
            if not self._moved:
                hit = self._nearest_track_point(e.position())
                if hit:
                    self.seekRequested.emit(hit[2])
            self._drag = None
            self.setCursor(Qt.OpenHandCursor)

    def mouseDoubleClickEvent(self, e):
        self.zoom_by(1, e.position())

    def wheelEvent(self, e):
        dz = e.angleDelta().y() / 120 * 0.5
        self.zoom_by(dz, e.position())

    def leaveEvent(self, _):
        self._hover = None
        self._cursor_ll = None
        self.update()

    def _nearest_track_point(self, pos: QPointF, radius: float = 12):
        if self._track is None:
            return None
        ts, wx, wy = self._track
        sx, sy = self.world_to_screen(wx, wy)
        d2 = (sx - pos.x()) ** 2 + (sy - pos.y()) ** 2
        i = int(np.argmin(d2))
        if d2[i] <= radius ** 2:
            return float(sx[i]), float(sy[i]), float(ts[i])
        return None

    # ---------------------------------------------------------------- pintura
    def paintEvent(self, _):
        pal = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor(pal.map_bg))
        self._paint_tiles(p, pal)
        if self._track is not None:
            self._paint_track(p, pal)
        else:
            self._paint_empty(p, pal)
        self._paint_scale(p, pal)
        self._paint_attribution(p, pal)

    def _paint_tiles(self, p: QPainter, pal):
        prov = self.provider
        zi = int(max(0, min(prov.max_zoom, math.floor(self.zoom + 0.35))))
        n = 2 ** zi
        ts = TILE * 2 ** (self.zoom - zi)
        W = self.world_size()
        left = self.cx * W - self.width() / 2
        top = self.cy * W - self.height() / 2
        x0, x1 = int(math.floor(left / ts)), int(math.floor((left + self.width()) / ts))
        y0, y1 = max(0, int(math.floor(top / ts))), min(n - 1, int(math.floor((top + self.height()) / ts)))
        if prov.url is None:
            self._paint_grid(p, pal, ts, left, top, x0, x1, y0, y1)
            return
        self.loader.begin_frame()
        cxi, cyi = (x0 + x1) / 2, (y0 + y1) / 2
        cells = sorted(((tx, ty) for tx in range(x0, x1 + 1) for ty in range(y0, y1 + 1)),
                       key=lambda c: (c[0] - cxi) ** 2 + (c[1] - cyi) ** 2)
        for tx, ty in cells:
            target = QRectF(tx * ts - left, ty * ts - top, ts + 0.5, ts + 0.5)
            wx = tx % n
            pm = self.loader.want(prov, zi, wx, ty)
            if pm is not None:
                p.drawPixmap(target, pm, QRectF(pm.rect()))
                continue
            for d in range(1, 7):  # ancestro ya cargado, ampliado
                pz = zi - d
                if pz < 0:
                    break
                anc = self.loader.cached((prov.name, pz, wx >> d, ty >> d))
                if anc is not None:
                    sub = anc.width() / (2 ** d)
                    src = QRectF((wx - ((wx >> d) << d)) * sub, (ty - ((ty >> d) << d)) * sub, sub, sub)
                    p.drawPixmap(target, anc, src)
                    break
            else:
                p.fillRect(target, QColor(pal.map_bg))
                p.setPen(QPen(QColor(pal.map_grid), 1))
                p.drawRect(target)
        self.loader.end_frame()

    def _paint_grid(self, p, pal, ts, left, top, x0, x1, y0, y1):
        p.setPen(QPen(QColor(pal.map_grid), 1))
        for tx in range(x0, x1 + 2):
            x = tx * ts - left
            p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
        for ty in range(y0, y1 + 2):
            y = ty * ts - top
            p.drawLine(QPointF(0, y), QPointF(self.width(), y))

    def _poly(self, sx, sy) -> QPolygonF:
        return QPolygonF([QPointF(a, b) for a, b in zip(sx.tolist(), sy.tolist())])

    def _paint_track(self, p: QPainter, pal):
        ts, wx, wy = self._track
        sx, sy = self.world_to_screen(wx, wy)
        full = self._poly(sx, sy)
        accent = QColor(pal.accent)

        def stroke(poly, color, width):
            p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPolyline(poly)

        stroke(full, QColor(255, 255, 255, 150), 6)
        c = QColor(pal.track)
        c.setAlpha(230)
        stroke(full, c, 3)

        k = int(np.searchsorted(ts, self.t, side="right"))
        cur = None
        if self.tel is not None:
            cwx, cwy, *_ = self.tel.position_at(self.t)
            cur = self.world_to_screen(cwx, cwy)
        if k > 0 and cur is not None:
            done = self._poly(sx[:k], sy[:k])
            done.append(QPointF(*cur))
            stroke(done, QColor(255, 255, 255, 220), 7.5)
            stroke(done, accent, 4)

        if self.results is not None and self.show_results:
            self._paint_results(p, pal)

        # inicio / fin
        self._dot(p, sx[0], sy[0], QColor(pal.green), 6)
        self._dot(p, sx[-1], sy[-1], QColor(pal.red), 6)

        # marcadores A / B
        for t_m, col, letter in ((self.marker_a, pal.marker_a, "A"), (self.marker_b, pal.marker_b, "B")):
            if t_m is None or self.tel is None:
                continue
            mx, my, *_ = self.tel.position_at(t_m)
            self._pin(p, *self.world_to_screen(mx, my), QColor(col), letter)

        # hover
        if self._hover and self._drag is None:
            hx, hy, ht = self._hover
            self._dot(p, hx, hy, accent, 5)
            self._chip(p, QPointF(hx + 10, hy - 26), f"{fmt_time(ht)}  ·  clic para ir", pal)

        # dron
        if cur is not None:
            hd = float(self.tel.heading[self.tel.index_at(self.t)])
            self._drone(p, cur[0], cur[1], hd, accent)

    def _paint_results(self, p: QPainter, pal):
        r = self.results
        ex, ey = self.world_to_screen(r.wx_est, r.wy_est)
        gx, gy = self.world_to_screen(r.wx_gt, r.wy_gt)
        W, H = self.width(), self.height()
        fail = QColor(pal.text3)
        for i in range(r.n):
            if r.status[i] == "OK" and not math.isnan(ex[i]):
                if -20 < ex[i] < W + 20 and -20 < ey[i] < H + 20:
                    c = QColor(getattr(pal, err_color_attr(r.err[i], "OK")))
                    p.setPen(QPen(QColor("white"), 1.5))
                    p.setBrush(c)
                    p.drawRect(QRectF(ex[i] - 4, ey[i] - 4, 8, 8))
            elif -10 < gx[i] < W + 10 and -10 < gy[i] < H + 10:
                p.setPen(QPen(fail, 1.6))
                p.drawLine(QPointF(gx[i] - 3, gy[i] - 3), QPointF(gx[i] + 3, gy[i] + 3))
                p.drawLine(QPointF(gx[i] - 3, gy[i] + 3), QPointF(gx[i] + 3, gy[i] - 3))
        i = r.nearest(self.t)
        if i is not None and r.status[i] == "OK" and not math.isnan(ex[i]):
            c = QColor(getattr(pal, err_color_attr(r.err[i], "OK")))
            p.setPen(QPen(c, 2, Qt.DashLine))
            p.drawLine(QPointF(gx[i], gy[i]), QPointF(ex[i], ey[i]))
            p.setPen(QPen(QColor("white"), 2.5))
            p.setBrush(c)
            p.drawRect(QRectF(ex[i] - 7, ey[i] - 7, 14, 14))
            self._chip(p, QPointF(ex[i] + 12, ey[i] - 11), f"estimado · error {fmt_dist(r.err[i])}", pal)
        # leyenda
        s = r.summary()
        med = "—" if math.isnan(s["median"]) else fmt_dist(s["median"])
        title = f"Estimaciones  {s['ok']}/{s['frames']} OK  ·  mediana {med}"
        p.setFont(ui_font(8.5, QFont.DemiBold))
        fm = p.fontMetrics()
        items = [("green", "< 10 m"), ("yellow", "< 30 m"), ("red", "≥ 30 m"), ("text3", "fallo")]
        w = max(fm.horizontalAdvance(title) + 20, 250)
        box = QRectF(12, 12, w, 46)
        bg = QColor(pal.hud)
        bg.setAlpha(232)
        p.setPen(QPen(QColor(pal.separator), 1))
        p.setBrush(bg)
        p.drawRoundedRect(box, 10, 10)
        p.setPen(QColor(pal.text))
        p.drawText(QRectF(box.left() + 10, box.top() + 5, w - 20, 16), Qt.AlignLeft | Qt.AlignVCenter, title)
        p.setFont(ui_font(8))
        x = box.left() + 10
        for attr, txt in items:
            p.setPen(QPen(QColor("white"), 1))
            p.setBrush(QColor(getattr(pal, attr)))
            p.drawRect(QRectF(x, box.top() + 29, 8, 8))
            p.setPen(QColor(pal.text2))
            tw = p.fontMetrics().horizontalAdvance(txt)
            p.drawText(QPointF(x + 12, box.top() + 37), txt)
            x += tw + 26

    def _dot(self, p, x, y, color, r):
        p.setPen(QPen(QColor("white"), 2))
        p.setBrush(color)
        p.drawEllipse(QPointF(x, y), r, r)

    def _drone(self, p: QPainter, x, y, heading, accent: QColor):
        halo = QColor(accent)
        halo.setAlpha(55)
        p.setPen(Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(x, y), 22, 22)
        if not math.isnan(heading):
            p.save()
            p.translate(x, y)
            p.rotate(heading)
            cone = QPainterPath()
            cone.moveTo(0, 0)
            cone.arcTo(QRectF(-30, -30, 60, 60), 90 - 28, 56)
            cone.closeSubpath()
            g = QColor(accent)
            g.setAlpha(80)
            p.setBrush(g)
            p.drawPath(cone)
            p.restore()
        p.setBrush(QColor(0, 0, 0, 60))
        p.drawEllipse(QPointF(x, y + 1), 10.5, 10.5)
        p.setBrush(QColor("white"))
        p.drawEllipse(QPointF(x, y), 10, 10)
        p.setBrush(accent)
        p.drawEllipse(QPointF(x, y), 7, 7)
        if not math.isnan(heading):
            p.save()
            p.translate(x, y)
            p.rotate(heading)
            p.setBrush(QColor("white"))
            p.drawPolygon(QPolygonF([QPointF(0, -5), QPointF(3.6, 3.5), QPointF(0, 1.6), QPointF(-3.6, 3.5)]))
            p.restore()

    def _pin(self, p: QPainter, x, y, color: QColor, letter: str):
        path = QPainterPath()
        path.moveTo(x, y)
        path.cubicTo(x - 4, y - 8, x - 12, y - 14, x - 12, y - 22)
        path.arcTo(QRectF(x - 12, y - 34, 24, 24), 180, -180)
        path.cubicTo(x + 12, y - 14, x + 4, y - 8, x, y)
        p.setPen(QPen(QColor("white"), 2))
        p.setBrush(color)
        p.drawPath(path)
        p.setPen(QColor("white"))
        p.setFont(ui_font(10, QFont.Bold))
        p.drawText(QRectF(x - 12, y - 34, 24, 24), Qt.AlignCenter, letter)

    def _chip(self, p: QPainter, pos: QPointF, text: str, pal):
        p.setFont(ui_font(8.5, QFont.Medium))
        fm = p.fontMetrics()
        r = QRectF(pos.x(), pos.y(), fm.horizontalAdvance(text) + 16, 22)
        if r.right() > self.width() - 52:
            r.moveRight(pos.x() - 20)
        p.setPen(QPen(QColor(pal.separator), 1))
        p.setBrush(QColor(pal.hud))
        p.drawRoundedRect(r, 11, 11)
        p.setPen(QColor(pal.text))
        p.drawText(r, Qt.AlignCenter, text)

    def _paint_empty(self, p: QPainter, pal):
        r = QRectF(self.width() / 2 - 190, self.height() / 2 - 52, 380, 104)
        p.setPen(QPen(QColor(pal.separator), 1))
        bg = QColor(pal.hud)
        bg.setAlpha(235)
        p.setBrush(bg)
        p.drawRoundedRect(r, 14, 14)
        p.drawPixmap(QRectF(r.center().x() - 13, r.top() + 14, 26, 26), icons.pixmap("map", pal.text2, 26), QRectF())
        p.setPen(QColor(pal.text))
        p.setFont(ui_font(11, QFont.DemiBold))
        p.drawText(r.adjusted(10, 46, -10, -30), Qt.AlignCenter, "Sin trayectoria")
        p.setPen(QColor(pal.text2))
        p.setFont(ui_font(9.5))
        p.drawText(r.adjusted(10, 70, -10, -8), Qt.AlignCenter, "Elige un archivo .SRT en la barra lateral")

    def _paint_scale(self, p: QPainter, pal):
        mpp = self.meters_per_pixel()
        target = 110 * mpp
        mag = 10 ** math.floor(math.log10(target))
        nice = max(v * mag for v in (1, 2, 5) if v * mag <= target)
        px = nice / mpp
        label = f"{nice:g} m" if nice < 1000 else f"{nice / 1000:g} km"
        x, y = 14, self.height() - 16
        p.setFont(ui_font(8.5, QFont.DemiBold))
        info = label
        if self._cursor_ll:
            lon, lat = self._cursor_ll
            info = f"{label}     {lat:.6f}°, {lon:.6f}°"
        fm = p.fontMetrics()
        box = QRectF(x - 6, y - 26, max(px + 12, fm.horizontalAdvance(info) + 14), 34)
        bg = QColor(pal.hud)
        bg.setAlpha(215)
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(box, 8, 8)
        p.setPen(QPen(QColor(pal.text), 2, Qt.SolidLine, Qt.FlatCap))
        p.drawLine(QPointF(x, y), QPointF(x + px, y))
        p.drawLine(QPointF(x, y - 4), QPointF(x, y))
        p.drawLine(QPointF(x + px, y - 4), QPointF(x + px, y))
        p.drawText(QPointF(x, y - 9), info)

    def _paint_attribution(self, p: QPainter, pal):
        text = self.provider.attribution
        if self.provider.url and self.loader.errors and not self.loader.mem:
            text = (text + "  ·  " if text else "") + "sin conexión con el servidor de teselas"
        if not text:
            return
        p.setFont(ui_font(7.5))
        fm = p.fontMetrics()
        r = QRectF(self.width() - fm.horizontalAdvance(text) - 18, self.height() - 22, fm.horizontalAdvance(text) + 12, 17)
        bg = QColor(pal.hud)
        bg.setAlpha(200)
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(r, 5, 5)
        p.setPen(QColor(pal.text2))
        p.drawText(r, Qt.AlignCenter, text)
