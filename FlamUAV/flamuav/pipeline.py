"""Ventana «Pipeline»: lanza los scripts del TFM con formularios, sin tocar su código.

Cada paso se ejecuta como un proceso aparte:
    <python> -u scripts/src/<script> --arg valor ...
con la carpeta del proyecto (TFM) como directorio de trabajo, de modo que las rutas
relativas `data/...` que usan los scripts funcionan igual que desde la terminal.
"""
from __future__ import annotations

import csv
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QGuiApplication, QIcon, QPainter, QPixmap, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QListWidget,
    QListWidgetItem, QPlainTextEdit, QProgressBar, QScrollArea, QSpinBox, QSplitter, QToolButton, QVBoxLayout,
    QWidget,
)

from . import icons
from .pipeline_spec import DEPENDENCIES, GROUPS, STEP_BY_ID, STEPS, Param, Step
from .resources import THREAD_VARS, psutil
from .theme import ThemeManager, current, mono_font, set_native_titlebar_dark
from .widgets import Switch, card, hbox, label, vbox, fit_to_screen

_PCT_RE = re.compile(r"(\d{1,3})%\|")
STATUS_COLORS = {"idle": None, "queued": "text3", "running": "accent", "ok": "green", "error": "red"}


def default_project_root() -> Path:
    """Sube carpetas desde la app hasta encontrar la que contiene scripts/src y data (TFM).
    Funciona tanto con TFM/FlamUAV como con TFM/scripts/FlamUAV."""
    for p in Path(__file__).resolve().parents:
        if (p / "scripts" / "src").is_dir():
            return p
    return Path.cwd()


def _dot_icon(color: str | None) -> QIcon:
    pm = QPixmap(24, 24)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    if color:
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(2, 2, 8, 8)
        p.end()
    return QIcon(pm)


# =========================================================================== ejecución
class Runner(QObject):
    """Cola de procesos: ejecuta un paso tras otro y se detiene en el primer error."""

    stepStarted = Signal(str)
    stepFinished = Signal(str, bool, float)   # id, ok, segundos
    output = Signal(str)
    progress = Signal(int)
    queueFinished = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc: QProcess | None = None
        self.queue: list[tuple[str, list[str]]] = []
        self.current: str | None = None
        self.t0 = 0.0
        self.python = sys.executable
        self.cwd = str(default_project_root())
        self.cores = 1
        self.low_priority = True
        self._stopped = False

    def running(self) -> bool:
        return self.proc is not None

    def start(self, jobs: list[tuple[str, list[str]]]):
        if self.running():
            return
        self.queue = list(jobs)
        self._stopped = False
        self._next()

    def stop(self):
        self._stopped = True
        self.queue.clear()
        if self.proc is not None:
            pid = self.proc.processId()
            if psutil and pid:
                try:
                    for ch in psutil.Process(pid).children(recursive=True):
                        ch.kill()
                except psutil.Error:
                    pass
            self.proc.kill()

    def _env(self) -> QProcessEnvironment:
        env = QProcessEnvironment.systemEnvironment()
        for v in THREAD_VARS:
            env.insert(v, str(self.cores))
        env.insert("PYTHONUNBUFFERED", "1")
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("PYTHONUTF8", "1")
        return env

    def _next(self):
        if not self.queue:
            self.queueFinished.emit(not self._stopped)
            return
        sid, args = self.queue.pop(0)
        self.current = sid
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.MergedChannels)
        p.setWorkingDirectory(self.cwd)
        p.setProcessEnvironment(self._env())
        p.readyReadStandardOutput.connect(self._read)
        p.finished.connect(self._done)
        p.errorOccurred.connect(self._error)
        p.started.connect(self._limit)
        self.proc = p
        self.t0 = time.monotonic()
        self.stepStarted.emit(sid)
        p.start(self.python, args)

    def _limit(self):
        """Aplica al proceso hijo el mismo límite de núcleos y prioridad que la GUI."""
        if not psutil or self.proc is None:
            return
        try:
            pr = psutil.Process(self.proc.processId())
            n = os.cpu_count() or 1
            pr.cpu_affinity(list(range(n))[-max(1, min(n, self.cores)):])
            if self.low_priority:
                pr.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else 10)
        except (psutil.Error, AttributeError, OSError, ValueError):
            pass

    def _read(self):
        if self.proc is None:
            return
        txt = bytes(self.proc.readAllStandardOutput()).decode("utf-8", errors="replace")
        m = None
        for m in _PCT_RE.finditer(txt):
            pass
        if m:
            self.progress.emit(int(m.group(1)))
        self.output.emit(txt)

    def _error(self, err):
        if err == QProcess.FailedToStart and self.proc is not None:
            self.output.emit(f"\nNo se pudo iniciar Python: {self.python}\n")
            self._done(-1, QProcess.CrashExit)

    def _done(self, code, status):
        if self.proc is None:
            return
        self._read()
        ok = code == 0 and status == QProcess.NormalExit and not self._stopped
        sid = self.current
        self.proc.deleteLater()
        self.proc = None
        self.stepFinished.emit(sid, ok, time.monotonic() - self.t0)
        if ok or (sid in STEP_BY_ID and not STEP_BY_ID[sid].blocking and not self._stopped):
            self._next()
        else:
            self.queue.clear()
            self.queueFinished.emit(False)


# =========================================================================== formulario
class ParamField(QWidget):
    changed = Signal()

    def __init__(self, param: Param, root_fn, fill_fn):
        super().__init__()
        self.p = param
        self.root_fn = root_fn
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        k = param.kind
        if k in ("file_in", "file_out", "dir", "text", "list"):
            self.w = QLineEdit()
            self.w.textChanged.connect(lambda *_: self.changed.emit())
            lay.addWidget(self.w, 1)
            if k in ("file_in", "file_out", "dir"):
                b = QToolButton()
                b.setText("…")
                b.setToolTip("Elegir")
                b.clicked.connect(self._browse)
                lay.addWidget(b)
        elif k == "int":
            self.w = QSpinBox()
            self.w.setRange(int(max(-2**31, param.minimum)), int(min(2**31 - 1, param.maximum)))
            self.w.setSingleStep(int(param.step))
            self.w.setAlignment(Qt.AlignRight)
            self.w.valueChanged.connect(lambda *_: self.changed.emit())
            lay.addWidget(self.w)
            lay.addStretch(1)
        elif k == "float":
            self.w = QDoubleSpinBox()
            self.w.setDecimals(param.decimals)
            self.w.setRange(param.minimum, param.maximum)
            self.w.setSingleStep(param.step)
            self.w.setAlignment(Qt.AlignRight)
            self.w.valueChanged.connect(lambda *_: self.changed.emit())
            lay.addWidget(self.w)
            lay.addStretch(1)
        elif k == "opt_float":
            self.w = QLineEdit()
            self.w.setPlaceholderText("vacío = no se pasa")
            self.w.textChanged.connect(lambda *_: self.changed.emit())
            lay.addWidget(self.w, 1)
        elif k == "bool":
            self.w = Switch()
            self.w.toggled.connect(lambda *_: self.changed.emit())
            lay.addWidget(self.w)
            lay.addStretch(1)
        elif k == "choice":
            self.w = QComboBox()
            self.w.addItems(list(param.choices))
            self.w.currentTextChanged.connect(lambda *_: self.changed.emit())
            lay.addWidget(self.w)
            lay.addStretch(1)
        if param.source:
            text = {"srt": "Usar SRT", "video": "Usar vídeo", "marker_a": "Marca A", "marker_b": "Marca B",
                    "frame_id": "Actual", "dataset_x": "GT actual", "dataset_y": "GT actual"}[param.source]
            sb = QToolButton()
            sb.setText(text)
            sb.setToolTip("Rellenar con el valor de la ventana principal")
            sb.clicked.connect(lambda: fill_fn(self))
            lay.addWidget(sb)
        if param.help:
            self.setToolTip(param.help)
        self.set_value(param.default)

    # ---------------------------------------------------------------- valor
    def value(self):
        k = self.p.kind
        if k in ("file_in", "file_out", "dir", "text", "list"):
            return self.w.text().strip()
        if k in ("int", "float"):
            return self.w.value()
        if k == "opt_float":
            t = self.w.text().strip().replace(",", ".")
            try:
                return float(t) if t else None
            except ValueError:
                return None
        if k == "bool":
            return self.w.isChecked()
        if k == "choice":
            return self.w.currentText()

    def set_value(self, v):
        k = self.p.kind
        if k in ("file_in", "file_out", "dir", "text", "list", "opt_float"):
            self.w.setText("" if v is None else str(v))
        elif k == "int":
            self.w.setValue(int(v))
        elif k == "float":
            self.w.setValue(float(v))
        elif k == "bool":
            self.w.setChecked(bool(v) if not isinstance(v, str) else v.lower() in ("true", "1"))
        elif k == "choice":
            self.w.setCurrentText(str(v))

    def args(self) -> list[str]:
        v = self.value()
        k = self.p.kind
        if k == "bool":
            return [self.p.flag] if v else []
        if k == "list":
            return [self.p.flag, *v.split()] if v else []
        if v is None or v == "":
            return []
        if k == "float":
            return [self.p.flag, f"{v:g}"]
        return [self.p.flag, str(v)]

    def _browse(self):
        root = Path(self.root_fn())
        cur = self.w.text().strip()
        start = str((root / cur) if cur and not Path(cur).is_absolute() else (cur or root))
        if self.p.kind == "dir":
            path = QFileDialog.getExistingDirectory(self, self.p.label, start)
        elif self.p.kind == "file_out":
            path, _ = QFileDialog.getSaveFileName(self, self.p.label, start)
        else:
            path, _ = QFileDialog.getOpenFileName(self, self.p.label, start)
        if path:
            self.w.setText(relativize(path, root))


def relativize(path: str, root: Path) -> str:
    try:
        return Path(path).resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(Path(path))


class StepForm(QWidget):
    changed = Signal()

    def __init__(self, step: Step, root_fn, fill_fn):
        super().__init__()
        self.step = step
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(7)
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.fields: dict[str, ParamField] = {}
        for prm in step.params:
            f = ParamField(prm, root_fn, fill_fn)
            f.changed.connect(self.changed.emit)
            lb = label(prm.label, "Key")
            if prm.help:
                lb.setToolTip(prm.help)
            form.addRow(lb, f)
            self.fields[prm.flag] = f
        if not step.params:
            form.addRow(label("Este script no tiene argumentos.", "Secondary"))

    def args(self) -> list[str]:
        out = []
        for f in self.fields.values():
            out += f.args()
        return out


# =========================================================================== ventana
class PipelineWindow(QWidget):
    resultsReady = Signal(str, str)   # estimaciones.csv, topk.csv (rutas absolutas)

    def __init__(self, context_fn, resources_fn, parent=None):
        super().__init__(parent, Qt.Window)
        self.setObjectName("Root")
        self.setWindowTitle("FlamUAV · Pipeline")
        fit_to_screen(self, 1320, 900)
        self.context_fn = context_fn          # () -> dict con srt, video, marker_a, marker_b, t
        self.resources_fn = resources_fn      # () -> (cores, low_priority)
        self.settings = QSettings("FlamUAV", "FlamUAV")
        self.status: dict[str, str] = {s.id: "idle" for s in STEPS}
        self.runner = Runner(self)
        self.runner.stepStarted.connect(self._on_started)
        self.runner.stepFinished.connect(self._on_finished)
        self.runner.output.connect(self._append_raw)
        self.runner.progress.connect(lambda v: self.bar.setValue(v))
        self.runner.queueFinished.connect(self._on_queue_done)
        self._cr = False
        self._dataset_cache = (None, None, None)
        self._build()
        self._load_settings()
        self._select(1)
        self._tick = QTimer(self, interval=500)
        self._tick.timeout.connect(self._update_elapsed)
        ThemeManager.get().changed.connect(self._theme)
        self._theme(current())

    # ---------------------------------------------------------------- construcción
    def _build(self):
        title = label("Pipeline del TFM", "Title")
        sub = label("Ejecuta los scripts de scripts/src con formularios. Los scripts no se modifican.", "Subtitle")

        self.root_edit = QLineEdit(str(default_project_root()))
        self.root_edit.setToolTip("Carpeta TFM: contiene scripts/src y data/")
        self.root_edit.textChanged.connect(self._root_changed)
        root_btn = QToolButton()
        root_btn.setText("…")
        root_btn.clicked.connect(self._pick_root)
        self.py_edit = QLineEdit(sys.executable)
        self.py_edit.setToolTip("Intérprete de Python con el que se ejecutan los scripts")
        py_btn = QToolButton()
        py_btn.setText("…")
        py_btn.clicked.connect(self._pick_python)
        self.deps_btn = QToolButton()
        self.deps_btn.setText("Comprobar dependencias")
        self.deps_btn.clicked.connect(self.check_deps)
        self.deps_lbl = label("", "Secondary")
        self.install_btn = QToolButton()
        self.install_btn.setText("Instalar las que faltan")
        self.install_btn.setVisible(False)
        self.install_btn.clicked.connect(self._install_missing)
        self.root_ok = label("", "Tertiary")

        top = card()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(14, 10, 14, 10)
        tl.setSpacing(6)
        tl.addLayout(hbox(label("Proyecto", "Key"), self.root_edit, root_btn, spacing=6))
        tl.addLayout(hbox(label("Python", "Key"), self.py_edit, py_btn, spacing=6))
        tl.addLayout(hbox(self.root_ok, None, self.deps_lbl, self.install_btn, self.deps_btn, spacing=8))

        # lista de pasos
        self.list = QListWidget()
        self.list.setFixedWidth(250)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(self._select)
        self.list.itemChanged.connect(self._item_checked)
        self.rows: list[str | None] = []
        for gid, gtitle in GROUPS:
            it = QListWidgetItem(gtitle.upper())
            it.setFlags(Qt.NoItemFlags)
            f = it.font()
            f.setBold(True)
            f.setPointSizeF(8.5)
            it.setFont(f)
            self.list.addItem(it)
            self.rows.append(None)
            for s in STEPS:
                if s.group != gid:
                    continue
                si = QListWidgetItem(s.title)
                si.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                si.setCheckState(Qt.Checked if s.enabled_default else Qt.Unchecked)
                si.setToolTip(s.script)
                self.list.addItem(si)
                self.rows.append(s.id)

        # detalle
        self.d_title = label("", "Title")
        self.d_script = label("", "Tertiary")
        self.d_summary = label("", "Secondary", wrap=True)
        self.d_warn = label("", wrap=True)
        self.forms: dict[str, StepForm] = {}
        self.form_holder = QVBoxLayout()
        for s in STEPS:
            f = StepForm(s, self.project_root, self._fill)
            f.changed.connect(self._update_cmd)
            f.changed.connect(lambda s=s: self._save_step(s.id))
            f.setVisible(False)
            self.forms[s.id] = f
            self.form_holder.addWidget(f)
        fw = QWidget()
        fw.setLayout(vbox(self.form_holder, None))
        fscroll = QScrollArea()
        fscroll.setWidgetResizable(True)
        fscroll.setWidget(fw)
        fcard = card()
        fl = QVBoxLayout(fcard)
        fl.setContentsMargins(14, 12, 14, 12)
        fl.addWidget(fscroll)

        self.cmd = QPlainTextEdit()
        self.cmd.setReadOnly(True)
        self.cmd.setFont(mono_font(9))
        self.cmd.setFixedHeight(64)
        reset = QToolButton()
        reset.setText("Valores por defecto")
        reset.clicked.connect(self._reset_step)
        copy = QToolButton()
        copy.setText("Copiar comando")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self._cmd_text(self.cur)))
        self.open_out = QToolButton()
        self.open_out.setText("Abrir salida")
        self.open_out.clicked.connect(self._open_output)
        self.run_one = QToolButton()
        self.run_one.setObjectName("Primary")
        self.run_one.setText("  Ejecutar este paso")
        self.run_one.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.run_one.clicked.connect(lambda: self.run([self.cur]))
        self.run_one.setStyleSheet("")  # el estilo Primary viene del QSS (QPushButton) → lo replicamos abajo

        detail = QWidget()
        detail.setLayout(vbox(hbox(self.d_title, None, self.d_script), self.d_summary, self.d_warn, fcard,
                              label("Comando", "Key"), self.cmd,
                              hbox(reset, copy, self.open_out, None, self.run_one), spacing=8))

        # consola
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setFont(mono_font(9))
        self.console.setMaximumBlockCount(5000)
        self.console.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.run_lbl = label("Inactivo", "Secondary")
        self.stop_btn = QToolButton()
        self.stop_btn.setText("Detener")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.runner.stop)
        clear = QToolButton()
        clear.setText("Limpiar")
        clear.clicked.connect(self.console.clear)
        self.run_all = QToolButton()
        self.run_all.setText("Ejecutar marcados")
        self.run_all.clicked.connect(self.run_checked)
        ccard = card()
        cl = QVBoxLayout(ccard)
        cl.setContentsMargins(14, 10, 14, 12)
        cl.setSpacing(6)
        cl.addLayout(hbox(label("Consola", "Value"), self.run_lbl, None, clear, self.stop_btn, self.run_all))
        cl.addWidget(self.bar)
        cl.addWidget(self.console, 1)

        upper = QWidget()
        upper.setLayout(hbox(self.list, detail, spacing=16))
        split = QSplitter(Qt.Vertical)
        split.addWidget(upper)
        split.addWidget(ccard)
        split.setChildrenCollapsible(False)
        split.setSizes([560, 300])

        self.setLayout(vbox(hbox(vbox(title, sub, spacing=2), None), top, split, spacing=10, margins=(18, 14, 18, 16)))

    def _theme(self, pal):
        set_native_titlebar_dark(self, pal.dark)
        self.run_one.setIcon(icons.icon("play", "white", 12))
        self.run_one.setStyleSheet(
            f"QToolButton {{ background: {pal.accent}; color: white; border: 1px solid {pal.accent}; font-weight: 600; }}"
            f"QToolButton:disabled {{ background: {pal.control}; color: {pal.text3}; border: 1px solid {pal.separator}; }}")
        self.bar.setStyleSheet(
            f"QProgressBar {{ background: {pal.separator}; border: none; border-radius: 3px; }}"
            f"QProgressBar::chunk {{ background: {pal.accent}; border-radius: 3px; }}")
        self.console.setStyleSheet(
            f"QPlainTextEdit {{ background: {'#151517' if pal.dark else '#FBFBFD'}; border: 1px solid {pal.separator};"
            f" border-radius: 8px; padding: 6px; }}")
        self.cmd.setStyleSheet(self.console.styleSheet())
        self.d_warn.setStyleSheet(
            f"background: {'#3A2E00' if pal.dark else '#FFF6D6'}; color: {pal.text}; border-radius: 8px; padding: 7px 10px;")
        self._refresh_icons()

    # ---------------------------------------------------------------- utilidades
    def project_root(self) -> Path:
        return Path(self.root_edit.text().strip() or ".")

    def scripts_dir(self) -> Path:
        return self.project_root() / "scripts" / "src"

    def _root_changed(self):
        ok = self.scripts_dir().is_dir()
        self.root_ok.setText(f"✓ {self.scripts_dir()}" if ok else "✗ No encuentro scripts/src en esta carpeta")
        self.settings.setValue("pipeline/root", self.root_edit.text())
        self._update_cmd()

    def _pick_root(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta del proyecto (TFM)", self.root_edit.text())
        if d:
            self.root_edit.setText(d)

    def _pick_python(self):
        f, _ = QFileDialog.getOpenFileName(self, "Intérprete de Python", str(Path(self.py_edit.text()).parent),
                                           "Python (python*.exe python*);;Todos (*)")
        if f:
            self.py_edit.setText(f)
            self.settings.setValue("pipeline/python", f)

    def _args(self, sid: str) -> list[str]:
        step = STEP_BY_ID[sid]
        return ["-u", str(Path("scripts") / "src" / step.script), *self.forms[sid].args()]

    def _cmd_text(self, sid: str) -> str:
        py = self.py_edit.text().strip() or "python"
        parts = [py] + self._args(sid)
        if sys.platform == "win32":
            return subprocess.list2cmdline(parts)
        return " ".join(shlex.quote(p) for p in parts)

    def _update_cmd(self):
        if getattr(self, "cur", None):
            self.cmd.setPlainText(f"cd {self.project_root()}\n{self._cmd_text(self.cur)}")

    def _select(self, row: int):
        if row < 0 or row >= len(self.rows) or self.rows[row] is None:
            return
        sid = self.rows[row]
        self.cur = sid
        s = STEP_BY_ID[sid]
        for k, f in self.forms.items():
            f.setVisible(k == sid)
        self.d_title.setText(s.title)
        self.d_script.setText(f"scripts/src/{s.script}")
        self.d_summary.setText(s.summary)
        self.d_warn.setText("⚠ " + s.warning if s.warning else "")
        self.d_warn.setVisible(bool(s.warning))
        self.open_out.setEnabled(bool(s.produces))
        if self.list.currentRow() != row:
            self.list.setCurrentRow(row)
        self._update_cmd()

    def select_step(self, sid: str):
        self._select(self.rows.index(sid))

    def _refresh_icons(self):
        pal = current()
        for row, sid in enumerate(self.rows):
            if sid is None:
                continue
            attr = STATUS_COLORS[self.status[sid]]
            self.list.item(row).setIcon(_dot_icon(getattr(pal, attr) if attr else None))

    def _item_checked(self, item):
        row = self.list.row(item)
        if 0 <= row < len(self.rows) and self.rows[row]:
            self.settings.setValue(f"pipeline/{self.rows[row]}/enabled", item.checkState() == Qt.Checked)

    # ---------------------------------------------------------------- relleno desde la GUI
    def _fill(self, field: ParamField):
        ctx = self.context_fn()
        src = field.p.source
        if src in ("srt", "video"):
            path = ctx.get(src)
            if path:
                field.set_value(relativize(path, self.project_root()))
        elif src in ("marker_a", "marker_b"):
            t = ctx.get(src)
            if t is None:
                t = ctx.get("t")
            field.set_value(round(float(t), 3))
        elif src in ("frame_id", "dataset_x", "dataset_y"):
            row = self._dataset_row_at(ctx.get("t", 0.0))
            if row is None:
                self._append_line("No encuentro dataset.csv para saber qué fotograma corresponde al instante actual.",
                                  "red")
                return
            key = {"frame_id": "frame_id", "dataset_x": "x_utm", "dataset_y": "y_utm"}[src]
            field.set_value(row[key] if src != "frame_id" else int(float(row[key])))

    def _dataset_row_at(self, t: float):
        path = self.project_root() / "data" / "processed" / "dataset.csv"
        if not path.is_file():
            return None
        mtime = path.stat().st_mtime
        if self._dataset_cache[0] != (path, mtime):
            with path.open(newline="", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self._dataset_cache = ((path, mtime), rows, None)
        rows = self._dataset_cache[1]
        if not rows:
            return None
        return min(rows, key=lambda r: abs(float(r["t_s"]) - t))

    def sync_sources(self, force: bool = False):
        """Pone el vídeo y el SRT de la ventana principal en los pasos que los usan
        (solo si el campo está vacío, o siempre con force=True)."""
        ctx = self.context_fn()
        for s in STEPS:
            for flag, f in self.forms[s.id].fields.items():
                if f.p.source in ("srt", "video") and ctx.get(f.p.source) and (force or not f.value()):
                    f.set_value(relativize(ctx[f.p.source], self.project_root()))

    # ---------------------------------------------------------------- ajustes
    def _load_settings(self):
        s = self.settings
        root = s.value("pipeline/root")
        if root and Path(root).is_dir():
            self.root_edit.setText(root)
        self._root_changed()
        py = s.value("pipeline/python")
        if py and Path(py).exists():
            self.py_edit.setText(py)
        for step in STEPS:
            for flag, f in self.forms[step.id].fields.items():
                v = s.value(f"pipeline/{step.id}/{flag}")
                if v is not None:
                    try:
                        f.set_value(v)
                    except (ValueError, TypeError):
                        pass
            en = s.value(f"pipeline/{step.id}/enabled")
            if en is not None:
                row = self.rows.index(step.id)
                self.list.item(row).setCheckState(Qt.Checked if str(en).lower() in ("true", "1") else Qt.Unchecked)
        self.sync_sources()

    def _save_step(self, sid: str):
        for flag, f in self.forms[sid].fields.items():
            v = f.value()
            self.settings.setValue(f"pipeline/{sid}/{flag}", "" if v is None else v)

    def _reset_step(self):
        for f in self.forms[self.cur].fields.values():
            f.set_value(f.p.default)
        self.sync_sources()

    def _open_output(self):
        s = STEP_BY_ID[self.cur]
        if not s.produces:
            return
        v = self.forms[self.cur].fields[s.produces[0]].value()
        p = Path(v)
        if not p.is_absolute():
            p = self.project_root() / p
        target = p if p.is_dir() else p.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    # ---------------------------------------------------------------- ejecución
    def _abs(self, v: str) -> Path:
        p = Path(v)
        return p if p.is_absolute() else self.project_root() / p

    def _validate(self, sid: str, upcoming: set | None = None) -> str | None:
        """upcoming: rutas que generarán los pasos anteriores de la misma cola."""
        s = STEP_BY_ID[sid]
        if not (self.scripts_dir() / s.script).is_file():
            return f"No existe {self.scripts_dir() / s.script}"
        for flag, f in self.forms[sid].fields.items():
            if f.p.kind == "file_in":
                v = f.value()
                if not v:
                    return f"«{f.p.label}» está vacío"
                pa = self._abs(v).resolve()
                if not pa.exists() and pa not in (upcoming or set()):
                    return f"no existe {v} (¿falta ejecutar un paso anterior?)"
        if sid == "retrieve_local":
            fs = self.forms[sid].fields
            if not fs["--seed_from_gt"].value() and (fs["--seed_x"].value() is None or fs["--seed_y"].value() is None):
                return "Necesitas «Semilla = GT» o bien Semilla X e Y"
        return None

    def run(self, ids: list[str]):
        if self.runner.running():
            return
        self.sync_sources()
        jobs = []
        upcoming: set = set()
        for sid in ids:
            err = self._validate(sid, upcoming)
            if err:
                self._append_line(f"✗ {STEP_BY_ID[sid].title}: {err}", "red")
                self.status[sid] = "error"
                self._refresh_icons()
                return
            jobs.append((sid, self._args(sid)))
            self.status[sid] = "queued"
            for f in self.forms[sid].fields.values():
                if f.p.kind in ("file_out", "dir") and f.value():
                    upcoming.add(self._abs(f.value()).resolve())
            if sid == "tile_desc":   # escribe en out_dir/tile_desc_*.npy y tile_desc_meta.csv
                od = self._abs(self.forms[sid].fields["--out_dir"].value())
                hw = self.forms[sid].fields["--out_hw"].value()
                upcoming |= {(od / f"tile_desc_{hw}x{hw}.npy").resolve(), (od / "tile_desc_meta.csv").resolve()}
        self._refresh_icons()
        cores, low = self.resources_fn()
        self.runner.python = self.py_edit.text().strip() or sys.executable
        self.runner.cwd = str(self.project_root())
        self.runner.cores, self.runner.low_priority = cores, low
        self._append_line(f"Usando {cores} núcleo(s){' · prioridad baja' if low else ''} · {self.runner.cwd}", "text2")
        self._set_running(True)
        self.runner.start(jobs)

    def run_checked(self):
        ids = [sid for row, sid in enumerate(self.rows) if sid and self.list.item(row).checkState() == Qt.Checked]
        if not ids:
            self._append_line("No hay pasos marcados.", "red")
            return
        self.run(ids)

    def _set_running(self, on: bool):
        self.stop_btn.setEnabled(on)
        self.run_all.setEnabled(not on)
        self.run_one.setEnabled(not on)
        self.deps_btn.setEnabled(not on)
        self.install_btn.setEnabled(not on)
        if on:
            self._tick.start()
        else:
            self._tick.stop()

    def _update_elapsed(self):
        if self.runner.running() and self.runner.current in STEP_BY_ID:
            el = time.monotonic() - self.runner.t0
            self.run_lbl.setText(f"{STEP_BY_ID[self.runner.current].title} · {el:.0f} s")

    def _on_started(self, sid):
        self.bar.setValue(0)
        if sid in STEP_BY_ID:
            self.status[sid] = "running"
            self._refresh_icons()
            self._append_line(f"\n▶ {STEP_BY_ID[sid].title}", "accent", bold=True)
            self._append_line(self._cmd_text(sid), "text3")
        else:
            self._append_line(f"\n▶ {sid}", "accent", bold=True)

    def _on_finished(self, sid, ok, secs):
        if sid in STEP_BY_ID:
            self.status[sid] = "ok" if ok else "error"
            self._refresh_icons()
        self.bar.setValue(100 if ok else self.bar.value())
        self._append_line(("✓ Terminado" if ok else "✗ Error") + f" en {secs:.1f} s", "green" if ok else "red",
                          bold=True)
        if not ok and sid in STEP_BY_ID and not STEP_BY_ID[sid].blocking and self.runner.queue:
            self._append_line("Este paso no es imprescindible: continúo con el siguiente.", "text2")
        if sid == "__deps__":
            self._parse_deps()
        if ok and sid in STEP_BY_ID and STEP_BY_ID[sid].loads_results:
            self.emit_results(sid)

    def _on_queue_done(self, ok):
        self._set_running(False)
        for k, v in self.status.items():
            if v == "queued":
                self.status[k] = "idle"
        self._refresh_icons()
        self.run_lbl.setText("Completado" if ok else "Detenido")

    def emit_results(self, sid: str = "localize"):
        f = self.forms[sid].fields
        root = self.project_root()
        est = Path(f["--out"].value())
        topk = Path(f["--topk"].value())
        est = est if est.is_absolute() else root / est
        topk = topk if topk.is_absolute() else root / topk
        self.resultsReady.emit(str(est), str(topk))
        self._append_line(f"Resultados cargados en la ventana principal: {est.name}", "accent")

    def default_results_paths(self) -> tuple[str, str]:
        f = self.forms["localize"].fields
        root = self.project_root()
        est, topk = Path(f["--out"].value()), Path(f["--topk"].value())
        return (str(est if est.is_absolute() else root / est), str(topk if topk.is_absolute() else root / topk))

    # ---------------------------------------------------------------- dependencias
    def check_deps(self):
        if self.runner.running():
            return
        mods = list(DEPENDENCIES)
        code = ("import importlib.util as u, json, sys; "
                f"print('@@DEPS@@' + json.dumps({{m: bool(u.find_spec(m)) for m in {mods!r}}}) + '@@'); "
                "print(sys.version)")
        self._deps_buf = ""
        self.runner.python = self.py_edit.text().strip() or sys.executable
        self.runner.cwd = str(self.project_root())
        self.runner.output.connect(self._collect_deps)
        self._set_running(True)
        self.runner.start([("__deps__", ["-c", code])])

    def _collect_deps(self, txt):
        self._deps_buf += txt

    def _parse_deps(self):
        try:
            self.runner.output.disconnect(self._collect_deps)
        except (RuntimeError, TypeError):
            pass
        m = re.search(r"@@DEPS@@(.*?)@@", self._deps_buf, re.S)
        if not m:
            self.deps_lbl.setText("No se pudo comprobar")
            return
        res = json.loads(m.group(1))
        self.missing = [DEPENDENCIES[k] for k, ok in res.items() if not ok]
        if self.missing:
            self.deps_lbl.setText("Faltan: " + ", ".join(self.missing))
            self.deps_lbl.setStyleSheet(f"color: {current().red};")
        else:
            self.deps_lbl.setText("✓ Todas las dependencias de los scripts están instaladas")
            self.deps_lbl.setStyleSheet(f"color: {current().green};")
        self.install_btn.setVisible(bool(self.missing))

    def _install_missing(self):
        if not getattr(self, "missing", None) or self.runner.running():
            return
        self.runner.python = self.py_edit.text().strip() or sys.executable
        self._set_running(True)
        self.runner.start([("pip install " + " ".join(self.missing), ["-m", "pip", "install", *self.missing])])
        self.runner.queueFinished.connect(self._after_install)

    def _after_install(self, ok):
        try:
            self.runner.queueFinished.disconnect(self._after_install)
        except (RuntimeError, TypeError):
            pass
        QTimer.singleShot(100, self.check_deps)

    # ---------------------------------------------------------------- consola
    def _append_line(self, text: str, color_attr: str | None = None, bold: bool = False):
        cur = self.console.textCursor()
        cur.movePosition(QTextCursor.End)
        if self.console.document().characterCount() > 1 and not self.console.toPlainText().endswith("\n"):
            cur.insertText("\n")
        fmt = QTextCharFormat()
        if color_attr:
            fmt.setForeground(QColor(getattr(current(), color_attr)))
        if bold:
            fmt.setFontWeight(QFont.Bold)
        cur.insertText(text + "\n", fmt)
        self._cr = False
        self.console.setTextCursor(cur)
        self.console.ensureCursorVisible()

    def _append_raw(self, text: str):
        cur = self.console.textCursor()
        cur.movePosition(QTextCursor.End)
        fmt = QTextCharFormat()
        for tok in re.split(r"(\r\n|\n|\r)", text):
            if not tok:
                continue
            if tok in ("\n", "\r\n"):
                cur.insertText("\n", fmt)
                self._cr = False
            elif tok == "\r":
                self._cr = True
            else:
                if self._cr:  # barra de progreso de tqdm: reescribe la línea
                    cur.movePosition(QTextCursor.StartOfBlock, QTextCursor.KeepAnchor)
                    cur.removeSelectedText()
                    self._cr = False
                col = None
                low = tok.lower()
                if "traceback" in low or "error" in low:
                    col = current().red
                elif tok.startswith("OK"):
                    col = current().green
                f = QTextCharFormat()
                if col:
                    f.setForeground(QColor(col))
                cur.insertText(tok, f)
        self.console.setTextCursor(cur)
        self.console.ensureCursorVisible()

    def closeEvent(self, e):
        if self.runner.running():
            self._append_line("El proceso sigue en marcha en segundo plano (pulsa Detener para cancelarlo).", "text2")
        super().closeEvent(e)

    def shutdown(self):
        if self.runner.running():
            self.runner.stop()
