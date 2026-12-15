"""Lectura de vídeo con OpenCV en un hilo aparte (la interfaz nunca se bloquea).

La petición más reciente siempre gana: si se pide el fotograma 900 mientras se decodifica
el 300, el 300 se descarta en cuanto termina. Así la reproducción salta fotogramas en vez
de acumular retraso cuando el equipo no da abasto.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QObject, Signal

from .processing import Params, compute


@dataclass
class VideoInfo:
    path: Path
    fps: float
    frame_count: int
    width: int
    height: int
    codec: str

    @property
    def duration(self) -> float:
        return self.frame_count / self.fps if self.fps else 0.0

    def frame_at(self, t: float) -> int:
        return max(0, min(self.frame_count - 1, int(t * self.fps + 1e-6)))

    def time_of(self, idx: int) -> float:
        return idx / self.fps if self.fps else 0.0


@dataclass
class FrameResult:
    index: int
    raw: np.ndarray
    stages: dict
    decode_ms: float
    tag: str = ""


def probe(path: str | Path) -> VideoInfo:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise IOError(f"OpenCV no puede abrir el vídeo: {path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cc = int(cap.get(cv2.CAP_PROP_FOURCC))
    codec = "".join(chr((cc >> (8 * i)) & 0xFF) for i in range(4)).strip("\x00 ") or "?"
    cap.release()
    return VideoInfo(Path(path), float(fps), n, w, h, codec)


class FrameWorker(QObject):
    """Hilo de decodificación + procesado. Emite FrameResult."""

    frameReady = Signal(object)
    error = Signal(str)

    SEQ_GAP = 45  # hasta este salto hacia delante se usa grab() en vez de buscar

    def __init__(self, tag: str = ""):
        super().__init__()
        self.tag = tag
        self._cap: cv2.VideoCapture | None = None
        self._path: str | None = None
        self._pos = -1                       # índice del último fotograma leído
        self._cond = threading.Condition()
        self._pending: tuple | None = None
        self._stop = False
        self._thread = threading.Thread(target=self._loop, name=f"FrameWorker{tag}", daemon=True)
        self._thread.start()

    # ---------------------------------------------------------------- API
    def open(self, path: str | Path):
        with self._cond:
            self._pending = ("open", str(path))
            self._cond.notify()

    def request(self, index: int, stages: list[str], params: Params):
        with self._cond:
            if self._pending and self._pending[0] == "open":
                self._pending = ("open+frame", self._pending[1], index, list(stages), params)
            elif self._pending and self._pending[0] == "open+frame":
                self._pending = ("open+frame", self._pending[1], index, list(stages), params)
            else:
                self._pending = ("frame", index, list(stages), params)
            self._cond.notify()

    def shutdown(self):
        with self._cond:
            self._stop = True
            self._cond.notify()
        self._thread.join(timeout=2)
        if self._cap is not None:
            self._cap.release()

    # ---------------------------------------------------------------- hilo
    def _loop(self):
        while True:
            with self._cond:
                while self._pending is None and not self._stop:
                    self._cond.wait()
                if self._stop:
                    return
                job, self._pending = self._pending, None
            try:
                if job[0] in ("open", "open+frame"):
                    self._open(job[1])
                    if job[0] == "open+frame":
                        self._do_frame(*job[2:])
                else:
                    self._do_frame(*job[1:])
            except Exception as exc:  # nunca matar el hilo
                self.error.emit(f"{type(exc).__name__}: {exc}")

    def _open(self, path: str):
        if self._cap is not None:
            self._cap.release()
        self._cap = cv2.VideoCapture(path)
        self._path = path
        self._pos = -1
        if not self._cap.isOpened():
            self._cap = None
            raise IOError(f"No se puede abrir {path}")

    def _read(self, index: int) -> np.ndarray | None:
        cap = self._cap
        if cap is None:
            return None
        gap = index - self._pos
        if gap == 0 and getattr(self, "_last", None) is not None:
            return self._last
        if 0 < gap <= self.SEQ_GAP:
            for _ in range(gap - 1):
                if not cap.grab():
                    break
        else:
            cap.set(cv2.CAP_PROP_POS_FRAMES, index)
        ok, frame = cap.read()
        if not ok:
            self._pos = -1
            return None
        self._pos = index
        self._last = frame
        return frame

    def _do_frame(self, index: int, stages: list[str], params: Params):
        t0 = time.perf_counter()
        frame = self._read(index)
        dec = (time.perf_counter() - t0) * 1000
        if frame is None:
            self.error.emit(f"No se pudo leer el fotograma {index}")
            return
        res = compute(frame, stages, params)
        self.frameReady.emit(FrameResult(index, frame, res, dec, self.tag))
