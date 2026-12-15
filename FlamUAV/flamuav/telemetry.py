"""Lectura de la telemetría .SRT de DJI y magnitudes derivadas (velocidad, rumbo, distancia).

Independiente de los scripts del TFM: la GUI lleva su propio lector.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

_TIME_RE = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->")
_DT_RE = re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?")
_TAG_RE = re.compile(r"<[^>]+>")
_KV_RE = re.compile(r"([A-Za-z_]+)\s*:\s*([^\s\],<]+)")
_GPS_RE = re.compile(r"GPS\s*\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*(?:,\s*(-?\d+(?:\.\d+)?))?")
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")

_LAT_KEYS = ("latitude", "lat")
_LON_KEYS = ("longitude", "longtitude", "lon", "lng")
_REL_KEYS = ("rel_alt", "altitude", "alt", "height", "h")
_ABS_KEYS = ("abs_alt",)

R_EARTH = 6_371_008.8


def _num(s: str | None) -> float:
    if s is None:
        return math.nan
    m = _NUM_RE.search(s)
    return float(m.group()) if m else math.nan


@dataclass
class Telemetry:
    path: Path
    t: np.ndarray                 # s desde el inicio del vídeo
    lat: np.ndarray
    lon: np.ndarray
    rel_alt: np.ndarray
    abs_alt: np.ndarray
    frame_cnt: np.ndarray
    datetime: list[str]
    extra: dict[str, list[str]]   # iso, shutter, fnum, ev, focal_len, ct, color_md…
    skipped: int = 0
    # derivadas
    x: np.ndarray = field(default=None)          # m (ENU local)
    y: np.ndarray = field(default=None)
    dist: np.ndarray = field(default=None)       # m acumulados
    speed: np.ndarray = field(default=None)      # m/s horizontal
    vspeed: np.ndarray = field(default=None)     # m/s vertical
    heading: np.ndarray = field(default=None)    # grados 0=N
    wx: np.ndarray = field(default=None)         # Web Mercator normalizado [0,1]
    wy: np.ndarray = field(default=None)

    # ------------------------------------------------------------------ info
    @property
    def n(self) -> int:
        return len(self.t)

    @property
    def duration(self) -> float:
        return float(self.t[-1]) if self.n else 0.0

    @property
    def rate_hz(self) -> float:
        if self.n < 2:
            return 0.0
        return float((self.n - 1) / max(1e-9, self.t[-1] - self.t[0]))

    def index_at(self, t: float) -> int:
        i = int(np.searchsorted(self.t, t, side="right") - 1)
        return max(0, min(self.n - 1, i))

    def position_at(self, t: float) -> tuple[float, float, float, float]:
        """(wx, wy, lat, lon) interpolados para un movimiento suave del marcador."""
        wx = float(np.interp(t, self.t, self.wx))
        wy = float(np.interp(t, self.t, self.wy))
        lat = float(np.interp(t, self.t, self.lat))
        lon = float(np.interp(t, self.t, self.lon))
        return wx, wy, lat, lon

    def sample(self, t: float) -> dict:
        i = self.index_at(t)
        d = {
            "i": i,
            "t": float(self.t[i]),
            "frame_cnt": int(self.frame_cnt[i]) if not math.isnan(self.frame_cnt[i]) else None,
            "datetime": self.datetime[i],
            "lat": float(self.lat[i]),
            "lon": float(self.lon[i]),
            "rel_alt": float(self.rel_alt[i]),
            "abs_alt": float(self.abs_alt[i]),
            "speed": float(self.speed[i]),
            "vspeed": float(self.vspeed[i]),
            "heading": float(self.heading[i]),
            "dist": float(self.dist[i]),
        }
        for k, col in self.extra.items():
            d[k] = col[i]
        return d

    def summary(self) -> dict:
        return {
            "samples": self.n,
            "duration": self.duration,
            "rate": self.rate_hz,
            "distance": float(self.dist[-1]) if self.n else 0.0,
            "max_alt": float(np.nanmax(self.rel_alt)) if self.n else math.nan,
            "start": self.datetime[0] if self.n else "",
            "skipped": self.skipped,
        }

    def bounds_world(self):
        return float(self.wx.min()), float(self.wy.min()), float(self.wx.max()), float(self.wy.max())


# ---------------------------------------------------------------------- parser
def parse_srt(path: str | Path) -> Telemetry:
    path = Path(path)
    raw = path.read_text(encoding="utf-8", errors="ignore").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", raw)

    t_l, lat_l, lon_l, rel_l, abs_l, fc_l, dt_l = [], [], [], [], [], [], []
    extra: dict[str, list[str]] = {}
    skipped = 0
    skip_keys = set(_LAT_KEYS + _LON_KEYS + _REL_KEYS + _ABS_KEYS + ("framecnt",))

    for b in blocks:
        m = _TIME_RE.search(b)
        if not m:
            continue
        h, mi, s, ms = m.groups()
        t = int(h) * 3600 + int(mi) * 60 + int(s) + int(ms) / (10 ** len(ms))
        body = _TAG_RE.sub(" ", b[m.end():])
        body = body.split("\n", 1)[1] if "\n" in body else ""   # resto de la línea de tiempo
        dtm = _DT_RE.search(body)
        dts = dtm.group() if dtm else ""
        if dtm:
            body = body[: dtm.start()] + " " + body[dtm.end():]
        kv = {k.lower(): v for k, v in _KV_RE.findall(body)}

        lat = next((_num(kv[k]) for k in _LAT_KEYS if k in kv), math.nan)
        lon = next((_num(kv[k]) for k in _LON_KEYS if k in kv), math.nan)
        rel = next((_num(kv[k]) for k in _REL_KEYS if k in kv), math.nan)
        ab = next((_num(kv[k]) for k in _ABS_KEYS if k in kv), math.nan)
        if math.isnan(lat) or math.isnan(lon):
            g = _GPS_RE.search(body)   # formato antiguo: GPS (lon, lat, alt)
            if g:
                lon, lat = float(g.group(1)), float(g.group(2))
                if g.group(3) and math.isnan(rel):
                    rel = float(g.group(3))
        if math.isnan(lat) or math.isnan(lon) or (abs(lat) < 1e-7 and abs(lon) < 1e-7):
            skipped += 1
            continue

        t_l.append(t)
        lat_l.append(lat)
        lon_l.append(lon)
        rel_l.append(rel)
        abs_l.append(ab)
        fc_l.append(_num(kv.get("framecnt")))
        dt_l.append(dts)
        n = len(t_l)
        for k, v in kv.items():
            if k in skip_keys:
                continue
            col = extra.get(k)
            if col is None:
                col = extra[k] = [""] * (n - 1)
            col.append(v)
        for col in extra.values():
            if len(col) < n:
                col.append("")

    if not t_l:
        raise ValueError("No se ha encontrado ninguna posición GPS en el archivo SRT.")

    tel = Telemetry(
        path=path,
        t=np.asarray(t_l, float),
        lat=np.asarray(lat_l, float),
        lon=np.asarray(lon_l, float),
        rel_alt=np.asarray(rel_l, float),
        abs_alt=np.asarray(abs_l, float),
        frame_cnt=np.asarray(fc_l, float),
        datetime=dt_l,
        extra=extra,
        skipped=skipped,
    )
    order = np.argsort(tel.t, kind="stable")
    if np.any(order != np.arange(tel.n)):
        for name in ("t", "lat", "lon", "rel_alt", "abs_alt", "frame_cnt"):
            setattr(tel, name, getattr(tel, name)[order])
        tel.datetime = [tel.datetime[i] for i in order]
        tel.extra = {k: [v[i] for i in order] for k, v in tel.extra.items()}
    _derive(tel)
    return tel


def _derive(tel: Telemetry):
    lat0 = math.radians(float(np.mean(tel.lat)))
    lon0 = float(np.mean(tel.lon))
    latm = float(np.mean(tel.lat))
    tel.x = np.radians(tel.lon - lon0) * R_EARTH * math.cos(lat0)
    tel.y = np.radians(tel.lat - latm) * R_EARTH
    step = np.hypot(np.diff(tel.x), np.diff(tel.y))
    tel.dist = np.concatenate([[0.0], np.cumsum(step)])

    t = tel.t
    i0 = np.clip(np.searchsorted(t, t - 0.5, side="left"), 0, tel.n - 1)
    i1 = np.clip(np.searchsorted(t, t + 0.5, side="right") - 1, 0, tel.n - 1)
    dt = t[i1] - t[i0]
    ok = dt > 1e-6
    tel.speed = np.zeros(tel.n)
    tel.speed[ok] = (tel.dist[i1][ok] - tel.dist[i0][ok]) / dt[ok]
    rel = np.nan_to_num(tel.rel_alt, nan=0.0)
    tel.vspeed = np.zeros(tel.n)
    tel.vspeed[ok] = (rel[i1][ok] - rel[i0][ok]) / dt[ok]

    dx = tel.x[i1] - tel.x[i0]
    dy = tel.y[i1] - tel.y[i0]
    moving = np.hypot(dx, dy) > 0.3
    hd = (np.degrees(np.arctan2(dx, dy)) + 360.0) % 360.0
    if moving.any():
        idx = np.where(moving, np.arange(tel.n), 0)
        np.maximum.accumulate(idx, out=idx)
        first = int(np.argmax(moving))
        idx[:first] = first
        tel.heading = hd[idx]
    else:
        tel.heading = np.full(tel.n, math.nan)

    tel.wx = (tel.lon + 180.0) / 360.0
    s = np.sin(np.radians(tel.lat))
    tel.wy = 0.5 - np.log((1 + s) / (1 - s)) / (4 * math.pi)


def haversine(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R_EARTH * math.asin(math.sqrt(a))


def bearing(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


# ---------------------------------------------------------------------- formato
def fmt_time(t: float, ms: bool = True) -> str:
    if t is None or math.isnan(t):
        return "—"
    neg = t < 0
    t = abs(t)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    body = f"{m:02d}:{s:06.3f}" if ms else f"{m:02d}:{int(s):02d}"
    if h:
        body = f"{h}:{body}"
    return ("-" if neg else "") + body


def parse_time(text: str, fps: float | None = None) -> float | None:
    """Acepta 'mm:ss.mmm', 'h:mm:ss.mmm', segundos '83.5' o fotograma 'f1234' / '#1234'."""
    s = text.strip().lower().replace(",", ".")
    if not s:
        return None
    try:
        if s[0] in "f#":
            if not fps:
                return None
            return int(s[1:]) / fps
        if s.endswith("s"):
            s = s[:-1]
        parts = s.split(":")
        val = 0.0
        for part in parts:
            val = val * 60 + float(part)
        return val
    except ValueError:
        return None


def fmt_latlon(lat: float, lon: float) -> str:
    return f"{lat:.6f}°, {lon:.6f}°"


def fmt_dist(m: float) -> str:
    if m is None or math.isnan(m):
        return "—"
    return f"{m:.1f} m" if m < 1000 else f"{m / 1000:.2f} km"


def compass(deg: float) -> str:
    if deg is None or math.isnan(deg):
        return "—"
    names = ["N", "NE", "E", "SE", "S", "SO", "O", "NO"]
    return f"{deg:05.1f}° {names[int((deg + 22.5) // 45) % 8]}"
