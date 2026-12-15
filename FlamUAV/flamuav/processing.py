"""Etapas de imagen que se pueden inspeccionar en la GUI (solo visualización, sin los scripts)."""
from __future__ import annotations

import time
from dataclasses import dataclass, replace

import cv2
import numpy as np

STAGES = ["Crudo", "Reescalado", "Gris", "CLAHE", "Bordes", "ORB"]
STAGE_HELP = {
    "Crudo": "Fotograma tal cual sale del vídeo (BGR, resolución original).",
    "Reescalado": "Fotograma reducido al ancho de análisis (INTER_AREA).",
    "Gris": "Escala de grises del fotograma reescalado.",
    "CLAHE": "Ecualización adaptativa de contraste sobre la imagen en gris.",
    "Bordes": "Bordes Canny sobre la imagen CLAHE suavizada.",
    "ORB": "Puntos clave ORB detectados sobre CLAHE (vista previa de rasgos para el emparejamiento).",
}


@dataclass(frozen=True)
class Params:
    target_width: int = 640
    clahe_clip: float = 2.0
    clahe_tile: int = 8
    canny_lo: int = 50
    canny_hi: int = 150
    orb_n: int = 800
    preview_max: int = 1280   # tamaño máximo con el que se manda una imagen a pantalla

    def with_(self, **kw) -> "Params":
        return replace(self, **kw)


@dataclass
class StageOut:
    image: np.ndarray       # imagen para pantalla (puede estar reducida)
    info: str
    ms: float


def _preview(img: np.ndarray, max_w: int) -> np.ndarray:
    h, w = img.shape[:2]
    if w <= max_w:
        return img
    s = max_w / w
    return cv2.resize(img, (max_w, max(1, int(round(h * s)))), interpolation=cv2.INTER_AREA)


def _desc(img: np.ndarray) -> str:
    h, w = img.shape[:2]
    ch = 1 if img.ndim == 2 else img.shape[2]
    kind = {1: "gris", 3: "BGR", 4: "BGRA"}.get(ch, f"{ch} canales")
    return f"{w}×{h} px · {kind} · {img.dtype}"


def compute(raw: np.ndarray, stages: list[str], p: Params) -> dict[str, StageOut]:
    out: dict[str, StageOut] = {}
    cache: dict[str, np.ndarray] = {}
    H, W = raw.shape[:2]

    def resized():
        if "res" not in cache:
            tw = min(p.target_width, W)
            cache["res"] = cv2.resize(raw, (tw, max(1, int(round(H * tw / W)))), interpolation=cv2.INTER_AREA)
        return cache["res"]

    def gray():
        if "gray" not in cache:
            cache["gray"] = cv2.cvtColor(resized(), cv2.COLOR_BGR2GRAY)
        return cache["gray"]

    def clahe():
        if "clahe" not in cache:
            c = cv2.createCLAHE(clipLimit=p.clahe_clip, tileGridSize=(p.clahe_tile, p.clahe_tile))
            cache["clahe"] = c.apply(gray())
        return cache["clahe"]

    for st in stages:
        t0 = time.perf_counter()
        if st == "Crudo":
            img = _preview(raw, p.preview_max)
            info = _desc(raw)
            mean = cv2.mean(raw)[:3]
            info += f" · media BGR ({mean[0]:.0f}, {mean[1]:.0f}, {mean[2]:.0f})"
        elif st == "Reescalado":
            img = resized()
            info = _desc(img) + f" · escala ×{img.shape[1] / W:.3f}"
        elif st == "Gris":
            img = gray()
            m, s = cv2.meanStdDev(img)
            info = _desc(img) + f" · μ={m[0][0]:.1f} σ={s[0][0]:.1f}"
        elif st == "CLAHE":
            img = clahe()
            m, s = cv2.meanStdDev(img)
            info = _desc(img) + f" · clip {p.clahe_clip:g}, rejilla {p.clahe_tile}×{p.clahe_tile} · σ={s[0][0]:.1f}"
        elif st == "Bordes":
            e = cv2.Canny(cv2.GaussianBlur(clahe(), (3, 3), 0), p.canny_lo, p.canny_hi)
            img = e
            info = _desc(e) + f" · umbrales {p.canny_lo}/{p.canny_hi} · densidad {100 * np.count_nonzero(e) / e.size:.1f} %"
        elif st == "ORB":
            orb = cv2.ORB_create(nfeatures=p.orb_n)
            kps = orb.detect(clahe(), None)
            img = resized().copy()
            for kp in kps:
                cv2.circle(img, (int(round(kp.pt[0])), int(round(kp.pt[1]))), 3, (0, 214, 255), 1, cv2.LINE_AA)
            info = f"{len(kps)} puntos clave · máx {p.orb_n} · sobre {resized().shape[1]}×{resized().shape[0]} px"
        else:
            continue
        out[st] = StageOut(_preview(img, p.preview_max), info, (time.perf_counter() - t0) * 1000)
    return out


def full_stage(raw: np.ndarray, stage: str, p: Params) -> np.ndarray:
    """Etapa a su resolución real, para el visor a pantalla completa."""
    if stage == "Crudo":
        return raw
    big = p.with_(preview_max=10**6)
    return compute(raw, [stage], big)[stage].image
