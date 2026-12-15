"""Lectura de las salidas del pipeline (estimates_*.csv y topk_candidates_*.csv) para la GUI."""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


# ------------------------------------------------------------------ UTM → WGS84 (sin pyproj)
def utm_to_latlon(x: np.ndarray, y: np.ndarray, zone: int, north: bool = True):
    """Inversa de la proyección UTM (fórmulas de Krüger, error < 1 mm en la zona)."""
    a = 6378137.0
    f = 1 / 298.257223563
    k0 = 0.9996
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    x = np.asarray(x, float) - 500000.0
    y = np.asarray(y, float) - (0.0 if north else 10000000.0)
    m = y / k0
    mu = m / (a * (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    p1 = (mu + (3 * e1 / 2 - 27 * e1**3 / 32) * np.sin(2 * mu)
          + (21 * e1**2 / 16 - 55 * e1**4 / 32) * np.sin(4 * mu)
          + (151 * e1**3 / 96) * np.sin(6 * mu) + (1097 * e1**4 / 512) * np.sin(8 * mu))
    s, c, t = np.sin(p1), np.cos(p1), np.tan(p1)
    n1 = a / np.sqrt(1 - e2 * s**2)
    t1 = t**2
    c1 = ep2 * c**2
    r1 = a * (1 - e2) / (1 - e2 * s**2) ** 1.5
    d = x / (n1 * k0)
    lat = p1 - (n1 * t / r1) * (d**2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1**2 - 9 * ep2) * d**4 / 24
                                + (61 + 90 * t1 + 298 * c1 + 45 * t1**2 - 252 * ep2 - 3 * c1**2) * d**6 / 720)
    lon = (d - (1 + 2 * t1 + c1) * d**3 / 6
           + (5 - 2 * c1 + 28 * t1 - 3 * c1**2 + 8 * ep2 + 24 * t1**2) * d**5 / 120) / c
    lon0 = math.radians((zone - 1) * 6 - 180 + 3)
    return np.degrees(lat), np.degrees(lon + lon0)


def epsg_to_zone(epsg: int) -> tuple[int, bool]:
    if 32601 <= epsg <= 32660:
        return epsg - 32600, True
    if 32701 <= epsg <= 32760:
        return epsg - 32700, False
    if 25828 <= epsg <= 25838:           # ETRS89 / UTM (España)
        return epsg - 25800, True
    raise ValueError(f"EPSG {epsg} no es UTM")


def _world(lat, lon):
    s = np.sin(np.radians(lat))
    return (lon + 180.0) / 360.0, 0.5 - np.log((1 + s) / (1 - s)) / (4 * math.pi)


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return math.nan


@dataclass
class Results:
    path: Path
    root: Path
    t: np.ndarray
    frame_id: np.ndarray
    status: list[str]
    err: np.ndarray
    inliers: np.ndarray
    good: np.ndarray
    rank: np.ndarray
    scale: np.ndarray
    time_ms: np.ndarray
    tile_path: list[str]
    frame_path: list[str]
    lat_gt: np.ndarray
    lon_gt: np.ndarray
    lat_est: np.ndarray
    lon_est: np.ndarray
    wx_gt: np.ndarray = field(default=None)
    wy_gt: np.ndarray = field(default=None)
    wx_est: np.ndarray = field(default=None)
    wy_est: np.ndarray = field(default=None)
    topk: dict = field(default_factory=dict)   # frame_id -> [(rank, sim, tile_path)]
    topk_path: Path | None = None

    @property
    def n(self) -> int:
        return len(self.t)

    @property
    def ok(self) -> np.ndarray:
        return np.array([s == "OK" for s in self.status])

    def summary(self) -> dict:
        ok = self.ok
        e = self.err[ok & ~np.isnan(self.err)]
        return {
            "frames": self.n,
            "ok": int(ok.sum()),
            "median": float(np.median(e)) if len(e) else math.nan,
            "mean": float(np.mean(e)) if len(e) else math.nan,
            "p90": float(np.percentile(e, 90)) if len(e) else math.nan,
            "under10": int((e < 10).sum()),
            "under25": int((e < 25).sum()),
            "ms": float(np.nanmean(self.time_ms)) if self.n else math.nan,
        }

    def nearest(self, t: float, max_dt: float = 0.6) -> int | None:
        if not self.n:
            return None
        i = int(np.searchsorted(self.t, t))
        cands = [j for j in (i - 1, i) if 0 <= j < self.n]
        j = min(cands, key=lambda k: abs(self.t[k] - t))
        return j if abs(self.t[j] - t) <= max_dt else None

    def resolve(self, p: str) -> Path:
        q = Path(p)
        return q if q.is_absolute() else self.root / q

    def row(self, i: int) -> dict:
        return {
            "frame_id": int(self.frame_id[i]), "t": float(self.t[i]), "status": self.status[i],
            "err": float(self.err[i]), "inliers": self.inliers[i], "good": self.good[i], "rank": self.rank[i],
            "scale": self.scale[i], "time_ms": float(self.time_ms[i]), "tile_path": self.tile_path[i],
            "frame_path": self.frame_path[i], "lat_est": float(self.lat_est[i]), "lon_est": float(self.lon_est[i]),
            "lat_gt": float(self.lat_gt[i]), "lon_gt": float(self.lon_gt[i]),
        }


def load_results(est_csv: str | Path, root: str | Path, topk_csv: str | Path | None = None) -> Results:
    est_csv, root = Path(est_csv), Path(root)
    with est_csv.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise ValueError("El CSV de estimaciones está vacío")
    rows.sort(key=lambda r: _f(r.get("t_s")))
    col = lambda k: np.array([_f(r.get(k)) for r in rows])   # noqa: E731
    t = col("t_s")
    x_est, y_est = col("x_est"), col("y_est")
    lat_gt, lon_gt = col("lat"), col("lon")
    epsg = next((int(_f(r["utm_epsg"])) for r in rows if r.get("utm_epsg") not in (None, "")), 32630)
    zone, north = epsg_to_zone(epsg)
    lat_est, lon_est = utm_to_latlon(x_est, y_est, zone, north)
    if np.isnan(lat_gt).all():  # dataset sin lat/lon → desde x_utm/y_utm
        lat_gt, lon_gt = utm_to_latlon(col("x_utm"), col("y_utm"), zone, north)
    res = Results(
        path=est_csv, root=root, t=t, frame_id=col("frame_id"),
        status=[r.get("status", "") for r in rows], err=col("err_m"), inliers=col("inliers"),
        good=col("good_matches"), rank=col("picked_rank"), scale=col("picked_tile_scale"), time_ms=col("time_ms"),
        tile_path=[r.get("picked_tile_path", "") or "" for r in rows],
        frame_path=[r.get("frame_path", "") or "" for r in rows],
        lat_gt=lat_gt, lon_gt=lon_gt, lat_est=lat_est, lon_est=lon_est,
    )
    res.wx_gt, res.wy_gt = _world(lat_gt, lon_gt)
    res.wx_est, res.wy_est = _world(lat_est, lon_est)
    if topk_csv and Path(topk_csv).is_file():
        res.topk_path = Path(topk_csv)
        topk: dict = {}
        with Path(topk_csv).open(newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                fid = int(_f(r.get("frame_id")))
                topk.setdefault(fid, []).append((int(_f(r.get("rank"))), _f(r.get("sim")),
                                                 r.get("tile_path", ""), int(_f(r.get("tile_id")))))
        for v in topk.values():
            v.sort()
        res.topk = topk
    return res


def err_color_attr(err: float, status: str) -> str:
    if status != "OK" or math.isnan(err):
        return "text3"
    if err < 10:
        return "green"
    if err < 30:
        return "yellow"
    return "red"
