"""Ventana principal de FlamUAV."""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QByteArray, QElapsedTimer, QObject, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLineEdit, QMainWindow, QSpinBox, QSplitter, QStatusBar, QToolButton,
    QVBoxLayout, QWidget,
)

from . import icons
from .compare import CompareWindow
from .inspector import ImageViewerWindow, Inspector
from .map_view import PROVIDER_BY_NAME, MapView
from .pipeline import PipelineWindow, default_project_root
from .results import Results, load_results
from .processing import full_stage
from .resources import apply_limits
from .sidebar import SRT_EXT, Sidebar
from .telemetry import Telemetry, fmt_dist, fmt_time, parse_srt, parse_time
from .theme import ThemeManager, current
from .timeline import Timeline
from .video import FrameWorker, VideoInfo, probe
from .widgets import RoundButton, hbox, label, vbox, fit_to_screen

SPEEDS = [0.1, 0.25, 0.5, 1.0, 2.0, 4.0, 8.0, 16.0]


class _Loader(QObject):
    srtLoaded = Signal(object)
    videoLoaded = Signal(object)
    failed = Signal(str)

    def load_srt(self, path):
        threading.Thread(target=self._srt, args=(path,), daemon=True).start()

    def load_video(self, path):
        threading.Thread(target=self._video, args=(path,), daemon=True).start()

    def _srt(self, path):
        try:
            self.srtLoaded.emit(parse_srt(path))
        except Exception as e:
            self.failed.emit(f"SRT: {e}")

    def _video(self, path):
        try:
            self.videoLoaded.emit(probe(path))
        except Exception as e:
            self.failed.emit(f"Vídeo: {e}")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("FlamUAV")
        fit_to_screen(self, 1560, 940, 40)
        self.settings = QSettings("FlamUAV", "FlamUAV")

        self.tel: Telemetry | None = None
        self.video: VideoInfo | None = None
        self.t = 0.0
        self.duration = 0.0
        self.playing = False
        self.speed = 1.0
        self.marker_a: float | None = None
        self.marker_b: float | None = None
        self._req_idx = -1
        self.output_dir: str | None = None

        self.loader = _Loader()
        self.loader.srtLoaded.connect(self._on_srt)
        self.loader.videoLoaded.connect(self._on_video)
        self.loader.failed.connect(self._on_fail)
        self.worker = FrameWorker("main")
        self.worker.frameReady.connect(self._on_frame)
        self.worker.error.connect(lambda m: self.status_msg.setText(m))

        self.compare: CompareWindow | None = None
        self.pipeline: PipelineWindow | None = None
        self.results: Results | None = None
        self.viewer: ImageViewerWindow | None = None

        self._build()
        self._shortcuts()

        self.clock = QTimer(self, interval=16)
        self.clock.setTimerType(Qt.PreciseTimer)
        self.clock.timeout.connect(self._tick)
        self.elapsed = QElapsedTimer()

        ThemeManager.get().changed.connect(self._theme)
        self._restore()

    # ================================================================== UI
    def _build(self):
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        self.sidebar = Sidebar()
        h.addWidget(self.sidebar)
        sb = self.sidebar
        sb.folderChosen.connect(self.open_folder)
        sb.videoChosen.connect(self.open_video)
        sb.srtChosen.connect(self.open_srt)
        sb.outputChosen.connect(self._set_output)
        sb.providerChanged.connect(self._set_provider)
        sb.themeModeChanged.connect(self._set_theme_mode)
        sb.resourcesChanged.connect(self._apply_resources)
        sb.previewChanged.connect(lambda px: self.inspector.set_preview_max(px))
        sb.openPipeline.connect(self.open_pipeline)
        sb.resultsChosen.connect(lambda p: self.load_results_file(p))
        sb.resultsToggled.connect(self._toggle_results)

        self.split = QSplitter(Qt.Horizontal)
        self.split.setChildrenCollapsible(False)
        h.addWidget(self.split, 1)

        center = QWidget()
        cv = QVBoxLayout(center)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)
        cv.addWidget(self._header())
        self.map = MapView()
        self.map.seekRequested.connect(self.seek)
        cv.addWidget(self.map, 1)
        cv.addWidget(self._bottom())
        self.split.addWidget(center)

        self.inspector = Inspector()
        self.inspector.stagesChanged.connect(self._rerequest)
        self.inspector.paramsChanged.connect(self._on_params)
        self.inspector.openViewer.connect(self._open_viewer)
        self.inspector.openTile.connect(self._open_tile)
        self.split.addWidget(self.inspector)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 0)
        self.split.setSizes([1000, 440])

        st = QStatusBar()
        self.setStatusBar(st)
        self.status_msg = label("Listo")
        self.status_video = label("")
        st.addWidget(self.status_msg, 1)
        st.addPermanentWidget(self.status_video)

    def _header(self) -> QWidget:
        w = QWidget()
        w.setObjectName("Header")
        self.btn_sidebar = QToolButton()
        self.btn_sidebar.setObjectName("Plain")
        self.btn_sidebar.setToolTip("Mostrar u ocultar la barra lateral (Ctrl+B)")
        self.btn_sidebar.clicked.connect(lambda: self.sidebar.setVisible(not self.sidebar.isVisible()))
        self.h_title = label("Nueva sesión", "Title")
        self.h_sub = label("Elige una carpeta, un vídeo y su telemetría .SRT", "Subtitle")
        self.btn_compare = QToolButton()
        self.btn_compare.setText(" Comparar A/B")
        self.btn_compare.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_compare.setToolTip("Comparar los instantes A y B (C)")
        self.btn_compare.clicked.connect(self.open_compare)
        self.btn_pipe = QToolButton()
        self.btn_pipe.setText(" Pipeline")
        self.btn_pipe.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_pipe.setToolTip("Ejecutar los scripts del TFM (P)")
        self.btn_pipe.clicked.connect(self.open_pipeline)
        self.btn_theme = QToolButton()
        self.btn_theme.setObjectName("Plain")
        self.btn_theme.setToolTip("Cambiar entre modo día y noche")
        self.btn_theme.clicked.connect(self._toggle_theme)
        w.setLayout(hbox(self.btn_sidebar, 4, vbox(self.h_title, self.h_sub, spacing=0), None, self.btn_pipe, self.btn_compare, self.btn_theme,
                         spacing=8, margins=(18, 10, 14, 10)))
        return w

    def _bottom(self) -> QWidget:
        w = QWidget()
        w.setObjectName("BottomBar")
        self.timeline = Timeline()
        self.timeline.seek.connect(self.seek)

        def tb(name, tip, fn, obj="Plain", size=30):
            b = QToolButton()
            b.setObjectName(obj)
            b.setToolTip(tip)
            b.setFixedSize(size, size)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(fn)
            b.setProperty("icon_name", name)
            return b

        self.b_start = tb("to_start", "Ir al inicio (Inicio)", lambda: self.seek(0))
        self.b_back = tb("step_back", "Fotograma anterior (←) · Mayús+← = −1 s", lambda: self.step_frames(-1))
        self.b_play = RoundButton("play", 36)
        self.b_play.setToolTip("Reproducir / pausa (Espacio)")
        self.b_play.clicked.connect(self.toggle_play)
        self.b_fwd = tb("step_fwd", "Fotograma siguiente (→) · Mayús+→ = +1 s", lambda: self.step_frames(1))
        self.b_end = tb("to_end", "Ir al final (Fin)", lambda: self.seek(self.duration))

        self.time_edit = QLineEdit(fmt_time(0))
        self.time_edit.setObjectName("TimeEdit")
        self.time_edit.setFixedWidth(108)
        self.time_edit.setAlignment(Qt.AlignCenter)
        self.time_edit.setToolTip("Escribe un instante y pulsa Enter:\n  mm:ss.mmm  ·  h:mm:ss  ·  83.5  ·  f1234 (fotograma)")
        self.time_edit.returnPressed.connect(self._typed_time)
        self.dur_lbl = label("/ 00:00.000", "Secondary")

        self.frame_spin = QSpinBox()
        self.frame_spin.setRange(0, 0)
        self.frame_spin.setPrefix("# ")
        self.frame_spin.setFixedWidth(84)
        self.frame_spin.setAlignment(Qt.AlignCenter)
        self.frame_spin.setToolTip("Fotograma exacto (escribe y pulsa Enter)")
        self.frame_spin.setKeyboardTracking(False)
        self.frame_spin.valueChanged.connect(self._typed_frame)

        self.speed_box = QComboBox()
        for s in SPEEDS:
            self.speed_box.addItem(f"{s:g}×")
        self.speed_box.setCurrentIndex(SPEEDS.index(1.0))
        self.speed_box.setToolTip("Velocidad de reproducción")
        self.speed_box.currentIndexChanged.connect(lambda i: setattr(self, "speed", SPEEDS[i]))

        def mk(text, obj, tip, fn, width):
            b = QToolButton()
            b.setObjectName(obj)
            b.setText(text)
            b.setToolTip(tip)
            b.setFixedWidth(width)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(fn)
            return b

        self.b_a = mk("A", "MarkerA", "Fijar el instante A aquí (tecla A)", lambda: self.set_marker("A", self.t), 34)
        self.b_go_a = mk("", "Plain", "Ir a A (tecla 1)",
                         lambda: self.marker_a is not None and self.seek(self.marker_a), 26)
        self.b_b = mk("B", "MarkerB", "Fijar el instante B aquí (tecla B)", lambda: self.set_marker("B", self.t), 34)
        self.b_go_b = mk("", "Plain", "Ir a B (tecla 2)",
                         lambda: self.marker_b is not None and self.seek(self.marker_b), 26)
        self.b_clear = mk("", "Plain", "Quitar las marcas A y B", self.clear_markers, 26)
        marks = label("Marcas", "Key")

        transport = hbox(self.time_edit, self.dur_lbl, 8, self.frame_spin, None,
                         self.b_start, self.b_back, self.b_play, self.b_fwd, self.b_end, None,
                         self.speed_box, 10, marks, self.b_a, self.b_go_a, self.b_b, self.b_go_b, self.b_clear,
                         spacing=4)
        w.setLayout(vbox(self.timeline, transport, spacing=6, margins=(14, 6, 14, 10)))
        self._transport_buttons = [self.b_start, self.b_back, self.b_fwd, self.b_end]
        return w

    def _shortcuts(self):
        def sc(key, fn):
            s = QShortcut(QKeySequence(key), self)
            s.setContext(Qt.WindowShortcut)
            s.activated.connect(fn)

        sc(Qt.Key_Space, self.toggle_play)
        sc(Qt.Key_Left, lambda: self.step_frames(-1))
        sc(Qt.Key_Right, lambda: self.step_frames(1))
        sc("Shift+Left", lambda: self.seek(self.t - 1))
        sc("Shift+Right", lambda: self.seek(self.t + 1))
        sc(Qt.Key_Home, lambda: self.seek(0))
        sc(Qt.Key_End, lambda: self.seek(self.duration))
        sc("A", lambda: self.set_marker("A", self.t))
        sc("B", lambda: self.set_marker("B", self.t))
        sc("1", lambda: self.marker_a is not None and self.seek(self.marker_a))
        sc("2", lambda: self.marker_b is not None and self.seek(self.marker_b))
        sc("C", self.open_compare)
        sc("F", lambda: self.map.set_follow(not self.map.follow))
        sc("Ctrl+O", self.sidebar._pick_video)
        sc("P", self.open_pipeline)
        sc("Ctrl+B", lambda: self.sidebar.setVisible(not self.sidebar.isVisible()))

    def _theme(self, pal):
        for b in self._transport_buttons:
            name = b.property("icon_name")
            b.setIcon(icons.icon(name, pal.text, 16))
        self.b_go_a.setIcon(icons.icon("chevron_right", pal.marker_a, 14))
        self.b_go_b.setIcon(icons.icon("chevron_right", pal.marker_b, 14))
        self.b_clear.setIcon(icons.icon("close", pal.text2, 13))
        self.btn_sidebar.setIcon(icons.icon("sidebar", pal.text2, 18))
        self.btn_compare.setIcon(icons.icon("compare", pal.text, 15))
        self.btn_pipe.setIcon(icons.icon("gear", pal.text, 15))
        self.btn_theme.setIcon(icons.icon("sun" if pal.dark else "moon", pal.text, 18))
        # callejero CARTO: cambia a la variante del modo actual
        prov = self.map.provider
        alt = prov.dark_variant if pal.dark else prov.light_variant
        if alt:
            self.sidebar.provider.setCurrentText(alt)

    # ================================================================== carga
    def open_folder(self, folder: str):
        vids, srts = self.sidebar.show_folder(folder)
        self.settings.setValue("folder", folder)
        self.status_msg.setText(f"Carpeta: {folder}")
        pair = self._pair(vids, srts)
        if pair[0]:
            self.open_video(pair[0], auto_srt=False)
        if pair[1]:
            self.open_srt(pair[1])

    @staticmethod
    def _pair(vids, srts):
        for v in vids:
            for s in srts:
                if Path(v).stem.lower() == Path(s).stem.lower():
                    return v, s
        return (vids[0] if len(vids) == 1 else None), (srts[0] if len(srts) == 1 else None)

    def open_video(self, path: str, auto_srt: bool = True):
        self.status_msg.setText(f"Abriendo vídeo {Path(path).name}…")
        self.sidebar.video_card.set_file(path, "Analizando…")
        self.loader.load_video(path)
        if auto_srt and self.tel is None:
            for ext in SRT_EXT | {e.upper() for e in SRT_EXT}:
                cand = Path(path).with_suffix(ext)
                if cand.exists():
                    self.open_srt(str(cand))
                    break

    def open_srt(self, path: str):
        self.status_msg.setText(f"Leyendo telemetría {Path(path).name}…")
        self.sidebar.srt_card.set_file(path, "Leyendo…")
        self.loader.load_srt(path)

    def _on_video(self, info: VideoInfo):
        self.video = info
        self.settings.setValue("video", str(info.path))
        gb = info.path.stat().st_size / 2**30 if info.path.exists() else 0
        self.sidebar.video_card.set_file(
            str(info.path),
            f"{info.width}×{info.height} · {info.fps:.2f} fps · {fmt_time(info.duration, ms=False)} · "
            f"{info.codec} · {gb:.2f} GB")
        self.status_video.setText(f"{info.width}×{info.height} · {info.fps:.2f} fps · {info.frame_count:,} fotogramas"
                                  .replace(",", "."))
        self.worker.open(info.path)
        self.frame_spin.setRange(0, max(0, info.frame_count - 1))
        if self.compare:
            self.compare.set_sources(self.video, self.tel)
        if self.pipeline:
            self.pipeline.sync_sources(force=True)
        self._sources_changed()
        self.status_msg.setText(f"Vídeo cargado: {info.path.name}")

    def _on_srt(self, tel: Telemetry):
        self.tel = tel
        self.settings.setValue("srt", str(tel.path))
        s = tel.summary()
        self.sidebar.srt_card.set_file(
            str(tel.path),
            f"{s['samples']:,} muestras · {s['rate']:.0f} Hz · {fmt_time(s['duration'], ms=False)} · "
            f"{fmt_dist(s['distance'])} · máx {s['max_alt']:.0f} m".replace(",", "."))
        self.map.set_telemetry(tel)
        self.timeline.set_profile(tel.t, tel.rel_alt)
        if self.compare:
            self.compare.set_sources(self.video, self.tel)
        if self.pipeline:
            self.pipeline.sync_sources(force=True)
        self._sources_changed()
        msg = f"Telemetría cargada: {s['samples']:,} posiciones".replace(",", ".")
        if s["skipped"]:
            msg += f" ({s['skipped']} bloques sin GPS ignorados)"
        self.status_msg.setText(msg)

    def _on_fail(self, msg: str):
        self.status_msg.setText("Error · " + msg)
        if msg.startswith("SRT"):
            self.sidebar.srt_card.set_file(None)
            self.sidebar.srt_card.details.setText(msg)
        else:
            self.sidebar.video_card.set_file(None)
            self.sidebar.video_card.details.setText(msg)

    def _sources_changed(self):
        self.duration = max(self.video.duration if self.video else 0.0, self.tel.duration if self.tel else 0.0)
        self.timeline.set_duration(self.duration)
        self.dur_lbl.setText("/ " + fmt_time(self.duration))
        names = [p.name for p in (self.video.path if self.video else None, self.tel.path if self.tel else None) if p]
        self.h_title.setText(names[0] if names else "Nueva sesión")
        sub = []
        if self.tel:
            s = self.tel.summary()
            if s["start"]:
                sub.append(f"Vuelo del {s['start'][:16]}")
            sub.append(f"{fmt_dist(s['distance'])} recorridos")
        if self.video and self.tel and abs(self.video.duration - self.tel.duration) > 1.0:
            sub.append(f"⚠ el vídeo dura {fmt_time(self.video.duration, False)} y el SRT {fmt_time(self.tel.duration, False)}")
        if not self.video:
            sub.append("sin vídeo")
        if not self.tel:
            sub.append("sin telemetría")
        self.h_sub.setText(" · ".join(sub))
        if not self.video:
            self.inspector.clear_image()
        self._req_idx = -1
        self.seek(min(self.t, self.duration))

    def _set_output(self, d: str):
        self.output_dir = d
        self.sidebar.out_card.set_file(d, d)
        self.settings.setValue("output", d)

    def _set_provider(self, name: str):
        self.map.set_provider(name)
        self.settings.setValue("provider", name)

    def _set_theme_mode(self, mode: str):
        ThemeManager.get().set_mode(mode)
        self.settings.setValue("theme", mode)

    def _toggle_theme(self):
        mode = "light" if current().dark else "dark"
        self.sidebar.mode.setCurrentIndex(Sidebar.MODES.index(mode))
        self._set_theme_mode(mode)

    def _apply_resources(self, cores: int, low: bool):
        msg = apply_limits(cores, low)
        self.sidebar.res_msg.setText(msg)
        self.settings.setValue("cores", cores)
        self.settings.setValue("lowprio", low)

    # ================================================================== tiempo
    def seek(self, t: float):
        self.t = max(0.0, min(self.duration, float(t)))
        self._update_position()

    def step_frames(self, n: int):
        if self.playing:
            self.toggle_play()
        if self.video:
            idx = self.video.frame_at(self.t) + n
            idx = max(0, min(self.video.frame_count - 1, idx))
            self.seek(self.video.time_of(idx) + 1e-4)
        else:
            self.seek(self.t + n * (1 / 30))

    def toggle_play(self):
        if not self.duration:
            return
        self.playing = not self.playing
        if self.playing:
            if self.t >= self.duration - 1e-3:
                self.t = 0.0
            self.elapsed.start()
            self.clock.start()
        else:
            self.clock.stop()
        self.b_play.set_icon_name("pause" if self.playing else "play")

    def _tick(self):
        dt = self.elapsed.restart() / 1000.0
        t = self.t + dt * self.speed
        if t >= self.duration:
            t = self.duration
            self.toggle_play()
        self.t = t
        self._update_position()

    def _update_position(self):
        t = self.t
        self.timeline.set_position(t)
        self.map.set_time(t)
        if not self.time_edit.hasFocus():
            self.time_edit.setText(fmt_time(t))
        frame = self.video.frame_at(t) if self.video else None
        if frame is not None:
            self.frame_spin.blockSignals(True)
            self.frame_spin.setValue(frame)
            self.frame_spin.blockSignals(False)
        samp = self.tel.sample(t) if self.tel else None
        self.inspector.set_telemetry(samp, t, frame, self.video.fps if self.video else None)
        if self.results is not None:
            self.inspector.show_localization(self.results, self.results.nearest(t), t)
        if frame is not None and frame != self._req_idx:
            self._req_idx = frame
            self.worker.request(frame, self.inspector.requested_stages(), self.inspector.params)

    def _rerequest(self):
        if self.video:
            self._req_idx = -1
            self._update_position()

    def _on_params(self, params):
        self._rerequest()
        if self.compare:
            self.compare.set_params(params)

    def _on_frame(self, res):
        self.inspector.show_result(res, self.video.fps if self.video else None)

    def _typed_time(self):
        t = parse_time(self.time_edit.text(), self.video.fps if self.video else None)
        if t is None:
            self.status_msg.setText("Formato de tiempo no válido: usa mm:ss.mmm, segundos o f<fotograma>")
            return
        self.seek(t)
        self.time_edit.clearFocus()

    def _typed_frame(self, idx: int):
        if self.video:
            self.seek(self.video.time_of(idx) + 1e-4)

    # ================================================================== marcas A/B
    def set_marker(self, which: str, t: float):
        t = max(0.0, min(self.duration, t))
        if which == "A":
            self.marker_a = t
        else:
            self.marker_b = t
        self._markers_changed()
        self.status_msg.setText(f"Marca {which} en {fmt_time(t)}")

    def clear_markers(self):
        self.marker_a = self.marker_b = None
        self._markers_changed()

    def _markers_changed(self):
        self.timeline.set_markers(self.marker_a, self.marker_b)
        self.map.set_markers(self.marker_a, self.marker_b)
        self.b_go_a.setEnabled(self.marker_a is not None)
        self.b_go_b.setEnabled(self.marker_b is not None)
        if self.compare:
            self.compare.set_markers(self.marker_a, self.marker_b)

    def _swap_markers(self):
        self.marker_a, self.marker_b = self.marker_b, self.marker_a
        self._markers_changed()

    def open_compare(self):
        if not self.duration:
            self.status_msg.setText("Carga un vídeo o un SRT antes de comparar")
            return
        if self.marker_a is None:
            self.marker_a = self.t
        if self.marker_b is None:
            self.marker_b = min(self.duration, self.marker_a + 10.0)
        if self.compare is None:
            self.compare = CompareWindow()
            self.compare.markerEdited.connect(self.set_marker)
            self.compare.gotoTime.connect(self.seek)
            self.compare.swapRequested.connect(self._swap_markers)
            self.compare.set_params(self.inspector.params)
            self.compare.set_sources(self.video, self.tel)
        self._markers_changed()
        self.compare.show()
        self.compare.raise_()
        self.compare.activateWindow()
        ThemeManager.get().apply()

    def _open_viewer(self, stage: str):
        res = self.inspector._last
        if res is None:
            return
        if self.viewer is None:
            self.viewer = ImageViewerWindow()
        arr = full_stage(res.raw, stage, self.inspector.params)
        t = self.video.time_of(res.index) if self.video else 0
        self.viewer.show_array(arr, f"Fotograma {res.index} · {stage} · {fmt_time(t)}")
        ThemeManager.get().apply()

    # ================================================================== pipeline
    def _context(self) -> dict:
        return {
            "srt": str(self.tel.path) if self.tel else self.sidebar.srt_card.path,
            "video": str(self.video.path) if self.video else self.sidebar.video_card.path,
            "marker_a": self.marker_a, "marker_b": self.marker_b, "t": self.t,
        }

    def _resources(self) -> tuple[int, bool]:
        return self.sidebar.cores.value(), self.sidebar.lowprio.isChecked()

    def _ensure_pipeline(self) -> PipelineWindow:
        if self.pipeline is None:
            self.pipeline = PipelineWindow(self._context, self._resources)
            self.pipeline.resultsReady.connect(self.load_results_file)
        return self.pipeline

    def open_pipeline(self):
        w = self._ensure_pipeline()
        w.sync_sources()
        w.show()
        w.raise_()
        w.activateWindow()
        ThemeManager.get().apply()

    def load_results_file(self, est: str, topk: str | None = None):
        pipe = self._ensure_pipeline()
        if topk is None:
            d_est, d_topk = pipe.default_results_paths()
            topk = d_topk if Path(d_topk).is_file() else None
        root = pipe.project_root()
        try:
            res = load_results(est, root, topk)
        except Exception as e:
            self.status_msg.setText(f"Error al leer {Path(est).name}: {e}")
            return
        self.results = res
        self.settings.setValue("results", est)
        s = res.summary()
        med = "—" if s["median"] != s["median"] else f"{s['median']:.1f} m"
        self.sidebar.res_card.set_file(
            est, f"{s['ok']}/{s['frames']} OK · mediana {med} · {s['ms'] / 1000:.1f} s/fotograma"
                 + (f" · top-K: {Path(topk).name}" if topk else ""))
        self.map.set_results(res if self.sidebar.res_show.isChecked() else None)
        self.timeline.set_results(res)
        self.inspector.set_results_visible(True)
        self._update_position()
        self.status_msg.setText(f"Resultados cargados: {Path(est).name} · {s['ok']} de {s['frames']} fotogramas localizados")

    def _toggle_results(self, on: bool):
        self.map.set_results(self.results if on else None)

    def _open_tile(self, path: str):
        import cv2
        img = cv2.imread(path, cv2.IMREAD_COLOR)
        if img is None:
            self.status_msg.setText(f"No se puede abrir {path}")
            return
        if self.viewer is None:
            self.viewer = ImageViewerWindow()
        self.viewer.show_array(img, f"Tesela {Path(path).parent.name}/{Path(path).name}")
        ThemeManager.get().apply()

    # ================================================================== ajustes
    def _restore(self):
        s = self.settings
        geo = s.value("geometry")
        if isinstance(geo, QByteArray):
            self.restoreGeometry(geo)
        spl = s.value("splitter")
        if isinstance(spl, QByteArray):
            self.split.restoreState(spl)
        mode = s.value("theme", "system")
        self.sidebar.mode.setCurrentIndex(Sidebar.MODES.index(mode) if mode in Sidebar.MODES else 0, animate=False)
        ThemeManager.get().set_mode(mode if mode in Sidebar.MODES else "system")
        prov = s.value("provider", "")
        if prov in PROVIDER_BY_NAME:
            self.sidebar.provider.setCurrentText(prov)
        cores = int(s.value("cores", self.sidebar.cores.value()))
        low = str(s.value("lowprio", "true")).lower() in ("true", "1")
        self.sidebar.cores.setValue(cores)
        self.sidebar.lowprio.setChecked(low)
        self._apply_resources(self.sidebar.cores.value(), low)
        out = s.value("output")
        if out and Path(out).is_dir():
            self._set_output(out)
        folder = s.value("folder")
        if folder and Path(folder).is_dir():
            self.sidebar.show_folder(folder)
        for key, fn in (("video", lambda p: self.open_video(p, auto_srt=False)), ("srt", self.open_srt)):
            p = s.value(key)
            if p and Path(p).is_file():
                fn(p)
        self._markers_changed()
        est = s.value("results")
        if not (est and Path(est).is_file()):
            cand = default_project_root() / "data" / "processed" / "results" / "estimates_opencv.csv"
            est = str(cand) if cand.is_file() else None
        if est:
            self.load_results_file(est)

    def closeEvent(self, e):
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("splitter", self.split.saveState())
        self.clock.stop()
        self.worker.shutdown()
        if self.compare:
            self.compare.shutdown()
            self.compare.close()
        if self.viewer:
            self.viewer.close()
        if self.pipeline:
            self.pipeline.shutdown()
            self.pipeline.close()
        super().closeEvent(e)
