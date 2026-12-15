"""Límite de recursos: núcleos de CPU, prioridad del proceso y medición de uso."""
from __future__ import annotations

import os
import sys

import cv2

try:
    import psutil
except ImportError:  # psutil es opcional
    psutil = None

THREAD_VARS = ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS")


def cpu_total() -> int:
    return os.cpu_count() or 1


def apply_limits(cores: int, low_priority: bool) -> str:
    """Aplica el límite al proceso de la GUI y deja las variables listas para procesos hijos
    (cuando la GUI lance los scripts del TFM heredarán estos límites)."""
    cores = max(1, min(cpu_total(), int(cores)))
    msgs = []
    cv2.setNumThreads(cores)
    for v in THREAD_VARS:
        os.environ[v] = str(cores)
    msgs.append(f"OpenCV: {cores} hilos")

    if psutil is not None:
        proc = psutil.Process()
        try:
            avail = list(range(cpu_total()))
            proc.cpu_affinity(avail[-cores:])  # los últimos núcleos: el sistema suele usar el 0
            msgs.append(f"afinidad: {cores} de {cpu_total()} núcleos")
        except (AttributeError, psutil.Error, OSError):
            pass
        try:
            if sys.platform == "win32":
                proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if low_priority else psutil.NORMAL_PRIORITY_CLASS)
            else:
                cur = proc.nice()
                if low_priority and cur < 10:
                    proc.nice(10)
            msgs.append("prioridad baja" if low_priority else "prioridad normal")
        except (psutil.Error, OSError):
            pass
    else:
        msgs.append("instala psutil para fijar afinidad y prioridad")
    return " · ".join(msgs)


def child_env(cores: int) -> dict:
    """Entorno para lanzar los scripts del pipeline con el mismo límite."""
    env = dict(os.environ)
    for v in THREAD_VARS:
        env[v] = str(cores)
    return env


class UsageMeter:
    def __init__(self):
        self.proc = psutil.Process() if psutil else None
        if self.proc:
            self.proc.cpu_percent(None)

    def read(self) -> str:
        if not self.proc:
            return "Uso no disponible (falta psutil)"
        cpu = self.proc.cpu_percent(None) / cpu_total()
        rss = self.proc.memory_info().rss / 2**20
        return f"CPU {cpu:4.1f} % del equipo · RAM {rss:,.0f} MB".replace(",", ".")
