"""Barra lateral: fuentes (carpeta, vídeo, SRT, salida), mapa base, apariencia y recursos."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QSizePolicy, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QScrollArea, QSlider,
    QToolButton, QVBoxLayout, QWidget,
)

from . import icons
from .map_view import PROVIDERS
from .resources import UsageMeter, cpu_total
from .theme import ThemeManager, current
from .widgets import SegmentedControl, Switch, card, hbox, label, vbox

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".avi", ".mkv"}
SRT_EXT = {".srt"}


def _elide(text: str, lb: QLabel, width: int):
    fm = lb.fontMetrics()
    lb.setText(fm.elidedText(text, Qt.ElideMiddle, width))
    lb.setToolTip(text)


class FileCard(QWidget):
    browse = Signal()

    def __init__(self, icon_name: str, title: str, empty: str):
        super().__init__()
        self.icon_name = icon_name
        self.empty = empty
        self.frame = card()
        self.ic = QLabel()
        self.ic.setFixedSize(30, 30)
        self.ic.setAlignment(Qt.AlignCenter)
        self.title = label(title, "Key")
        self.name = label(empty, "Value")
        self.details = label("", "Tertiary", wrap=True)
        self.btn = QToolButton()
        self.btn.setText("Elegir…")
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.clicked.connect(self.browse.emit)
        inner = QHBoxLayout(self.frame)
        inner.setContentsMargins(10, 8, 10, 9)
        inner.setSpacing(9)
        inner.addWidget(self.ic, 0, Qt.AlignTop)
        inner.addLayout(vbox(hbox(self.title, None, self.btn), self.name, self.details, spacing=1), 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.frame)
        ThemeManager.get().changed.connect(self._theme)
        self._theme(current())
        self.path: str | None = None

    def _theme(self, pal):
        self.ic.setPixmap(icons.pixmap(self.icon_name, pal.accent, 22))
        self.ic.setStyleSheet(f"background: {pal.accent_soft}; border-radius: 8px;")

    def set_file(self, path: str | None, details: str = ""):
        self.path = path
        if path:
            _elide(Path(path).name, self.name, 170)
            self.name.setToolTip(path)
        else:
            self.name.setText(self.empty)
        self.details.setText(details)


class Sidebar(QWidget):
    folderChosen = Signal(str)
    videoChosen = Signal(str)
    srtChosen = Signal(str)
    outputChosen = Signal(str)
    providerChanged = Signal(str)
    themeModeChanged = Signal(str)
    resourcesChanged = Signal(int, bool)
    previewChanged = Signal(int)
    openPipeline = Signal()
    resultsChosen = Signal(str)
    resultsToggled = Signal(bool)

    MODES = ["system", "light", "dark"]
    PREVIEWS = [("640 px", 640), ("960 px", 960), ("1280 px", 1280), ("1920 px", 1920), ("Original", 100000)]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(290)
        self.folder: str | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        content = QWidget()
        content.setObjectName("SidebarContent")
        scroll.setWidget(content)
        lay = QVBoxLayout(content)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(6)

        # cabecera de la app
        self.logo = QLabel()
        self.logo.setFixedSize(40, 40)
        self.logo.setAlignment(Qt.AlignCenter)
        name = label("FlamUAV", "Title")
        tag = label("Localización absoluta sin GPS", "Subtitle")
        lay.addLayout(hbox(self.logo, vbox(name, tag, spacing=0), None, spacing=10))
        lay.addSpacing(6)

        # ---------- fuentes
        lay.addWidget(label("FUENTES", "Section"))
        self.folder_card = FileCard("folder", "Carpeta de trabajo", "Ninguna carpeta")
        self.folder_card.browse.connect(self._pick_folder)
        lay.addWidget(self.folder_card)
        self.found = QListWidget()
        self.found.setIconSize(QSize(16, 16))
        self.found.setVisible(False)
        self.found.setToolTip("Doble clic para cargar")
        self.found.itemDoubleClicked.connect(self._load_found)
        lay.addWidget(self.found)
        self.video_card = FileCard("film", "Vídeo", "Ningún vídeo")
        self.video_card.browse.connect(self._pick_video)
        lay.addWidget(self.video_card)
        self.srt_card = FileCard("doc", "Telemetría SRT", "Ningún archivo .SRT")
        self.srt_card.browse.connect(self._pick_srt)
        lay.addWidget(self.srt_card)
        self.out_card = FileCard("folder", "Carpeta de salida", "Sin definir")
        self.out_card.details.setText("Aquí guardará resultados el pipeline cuando se conecte")
        self.out_card.browse.connect(self._pick_output)
        lay.addWidget(self.out_card)

        # ---------- pipeline
        lay.addWidget(label("PIPELINE Y RESULTADOS", "Section"))
        self.pipe_btn = QToolButton()
        self.pipe_btn.setText("  Abrir pipeline de scripts")
        self.pipe_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.pipe_btn.setCursor(Qt.PointingHandCursor)
        self.pipe_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.pipe_btn.clicked.connect(self.openPipeline.emit)
        lay.addWidget(self.pipe_btn)
        self.res_card = FileCard("pin", "Estimaciones", "Sin cargar")
        self.res_card.browse.connect(self._pick_results)
        lay.addWidget(self.res_card)
        self.res_show = Switch(checked=True)
        self.res_show.toggled.connect(self.resultsToggled.emit)
        lay.addLayout(hbox(label("Mostrar estimaciones en el mapa", "Key"), None, self.res_show, margins=(4, 2, 4, 0)))

        # ---------- mapa
        lay.addWidget(label("MAPA BASE", "Section"))
        self.provider = QComboBox()
        for p in PROVIDERS:
            self.provider.addItem(p.name)
        self.provider.currentTextChanged.connect(self.providerChanged.emit)
        lay.addWidget(self.provider)
        lay.addWidget(label("La ortofoto PNOA es la misma fuente oficial que usa el pipeline de emparejamiento.",
                            "Tertiary", wrap=True))

        # ---------- apariencia
        lay.addWidget(label("APARIENCIA", "Section"))
        self.mode = SegmentedControl(["Sistema", "Día", "Noche"], icons_=["auto", "sun", "moon"])
        self.mode.currentChanged.connect(lambda i: self.themeModeChanged.emit(self.MODES[i]))
        lay.addWidget(self.mode)

        # ---------- recursos
        lay.addWidget(label("RECURSOS", "Section"))
        rc = card()
        rl = QVBoxLayout(rc)
        rl.setContentsMargins(12, 10, 12, 12)
        rl.setSpacing(8)
        n = cpu_total()
        self.cores = QSlider(Qt.Horizontal)
        self.cores.setRange(1, n)
        self.cores.setValue(max(1, n // 2))
        self.cores_lbl = label("", "Value")
        self.cores.valueChanged.connect(self._cores_text)
        self.cores.sliderReleased.connect(self._emit_resources)
        self.cores.valueChanged.connect(lambda *_: not self.cores.isSliderDown() and self._res_timer.start())
        self._res_timer = QTimer(self, singleShot=True, interval=300)
        self._res_timer.timeout.connect(self._emit_resources)
        self.lowprio = Switch(checked=True)
        self.lowprio.toggled.connect(lambda *_: self._emit_resources())
        self.preview = QComboBox()
        for text, _ in self.PREVIEWS:
            self.preview.addItem(text)
        self.preview.setCurrentIndex(2)
        self.preview.currentIndexChanged.connect(lambda i: self.previewChanged.emit(self.PREVIEWS[i][1]))
        self.usage = label("", "Tertiary", wrap=True)
        self.res_msg = label("", "Tertiary", wrap=True)
        self.cpu_ic = QLabel()
        rl.addLayout(hbox(self.cpu_ic, label("Núcleos de CPU", "Key"), None, self.cores_lbl))
        rl.addWidget(self.cores)
        rl.addLayout(hbox(label("Prioridad baja", "Key"), None, self.lowprio))
        rl.addLayout(hbox(label("Vista previa máx.", "Key"), None, self.preview))
        rl.addWidget(self.usage)
        rl.addWidget(self.res_msg)
        lay.addWidget(rc)
        lay.addStretch(1)
        self._cores_text()

        self.meter = UsageMeter()
        self._usage_timer = QTimer(self, interval=2000)
        self._usage_timer.timeout.connect(lambda: self.usage.setText(self.meter.read()))
        self._usage_timer.start()

        ThemeManager.get().changed.connect(self._theme)
        self._theme(current())

    def _theme(self, pal):
        if not getattr(self, "_logo_set", False):
            png = Path(__file__).resolve().parent / "assets" / "flamuav.png"
            pm = QPixmap(str(png))
            if not pm.isNull():
                dpr = self.devicePixelRatioF() or 1.0
                pm = pm.scaled(int(40 * dpr), int(40 * dpr), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                pm.setDevicePixelRatio(dpr)
                self.logo.setPixmap(pm)
                self._logo_set = True
            else:
                self.logo.setPixmap(icons.pixmap("drone", pal.accent, 26, 1.6))
        self.cpu_ic.setPixmap(icons.pixmap("cpu", pal.text2, 16))
        self.pipe_btn.setIcon(icons.icon("gear", "white", 15))
        self.pipe_btn.setStyleSheet(
            f"QToolButton {{ background: {pal.accent}; color: white; border: 1px solid {pal.accent};"
            f" font-weight: 600; padding: 6px 10px; border-radius: 8px; }}"
            f"QToolButton:hover {{ background: {QColor(pal.accent).lighter(110).name()}; }}")

    # ---------------------------------------------------------------- recursos
    def _cores_text(self):
        self.cores_lbl.setText(f"{self.cores.value()} / {cpu_total()}")

    def _emit_resources(self):
        self.resourcesChanged.emit(self.cores.value(), self.lowprio.isChecked())

    # ---------------------------------------------------------------- diálogos
    def _start_dir(self) -> str:
        return self.folder or str(Path.home())

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta de trabajo", self._start_dir())
        if d:
            self.folderChosen.emit(d)

    def _pick_video(self):
        f, _ = QFileDialog.getOpenFileName(self, "Elegir vídeo", self._start_dir(),
                                           "Vídeo (*.mp4 *.MP4 *.mov *.MOV *.m4v *.avi *.mkv);;Todos (*)")
        if f:
            self.videoChosen.emit(f)

    def _pick_srt(self):
        f, _ = QFileDialog.getOpenFileName(self, "Elegir telemetría SRT", self._start_dir(),
                                           "Subtítulos DJI (*.srt *.SRT);;Todos (*)")
        if f:
            self.srtChosen.emit(f)

    def _pick_results(self):
        f, _ = QFileDialog.getOpenFileName(self, "CSV de estimaciones", self.folder or str(Path.home()),
                                           "CSV (*.csv);;Todos (*)")
        if f:
            self.resultsChosen.emit(f)

    def _pick_output(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta de salida", self.out_card.path or self._start_dir())
        if d:
            self.outputChosen.emit(d)

    # ---------------------------------------------------------------- carpeta
    def show_folder(self, folder: str) -> tuple[list[str], list[str]]:
        """Busca vídeos y SRT (hasta 2 niveles) y los lista. Devuelve (vídeos, srts)."""
        self.folder = folder
        vids, srts = [], []
        base = Path(folder)
        for root, dirs, files in os.walk(folder):
            depth = len(Path(root).relative_to(base).parts)
            dirs[:] = [d for d in dirs if not d.startswith(".")] if depth < 2 else []
            for fn in files:
                ext = Path(fn).suffix.lower()
                if ext in VIDEO_EXT:
                    vids.append(os.path.join(root, fn))
                elif ext in SRT_EXT:
                    srts.append(os.path.join(root, fn))
        vids.sort()
        srts.sort()
        self.folder_card.set_file(folder, f"{len(vids)} vídeo(s) · {len(srts)} SRT encontrados")
        self.folder_card.name.setText(Path(folder).name or folder)
        self.found.clear()
        pal = current()
        for path in vids + srts:
            is_v = Path(path).suffix.lower() in VIDEO_EXT
            it = QListWidgetItem(icons.icon("film" if is_v else "doc", pal.text2, 16), os.path.relpath(path, folder))
            it.setData(Qt.UserRole, path)
            it.setToolTip(path)
            self.found.addItem(it)
        self.found.setVisible(bool(vids or srts))
        rows = min(6, max(1, self.found.count()))
        self.found.setFixedHeight(rows * 26 + 10)
        return vids, srts

    def _load_found(self, item):
        path = item.data(Qt.UserRole)
        if Path(path).suffix.lower() in VIDEO_EXT:
            self.videoChosen.emit(path)
        else:
            self.srtChosen.emit(path)
