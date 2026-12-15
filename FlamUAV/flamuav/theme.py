"""Tema visual estilo Apple (macOS) con modo Día / Noche / Sistema."""
from __future__ import annotations

import sys
from dataclasses import dataclass

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication


@dataclass(frozen=True)
class Palette:
    name: str
    window: str
    sidebar: str
    card: str
    card_alt: str
    text: str
    text2: str
    text3: str
    separator: str
    accent: str
    accent_soft: str
    marker_a: str
    marker_b: str
    green: str
    red: str
    yellow: str
    track: str
    control: str
    control_hover: str
    control_pressed: str
    segment_bg: str
    segment_sel: str
    map_bg: str
    map_grid: str
    shadow: str
    hud: str

    @property
    def dark(self) -> bool:
        return self.name == "dark"

    def q(self, attr: str, alpha: float | None = None) -> QColor:
        c = QColor(getattr(self, attr))
        if alpha is not None:
            c.setAlphaF(alpha)
        return c


LIGHT = Palette(
    name="light",
    window="#F5F5F7",
    sidebar="#ECECEE",
    card="#FFFFFF",
    card_alt="#F2F2F4",
    text="#1D1D1F",
    text2="#6E6E73",
    text3="#AEAEB2",
    separator="#D9D9DE",
    accent="#007AFF",
    accent_soft="#E5F0FF",
    marker_a="#FF9500",
    marker_b="#AF52DE",
    green="#34C759",
    red="#FF3B30",
    yellow="#FFCC00",
    track="#8E8E93",
    control="#FFFFFF",
    control_hover="#F2F2F4",
    control_pressed="#E5E5EA",
    segment_bg="#E3E3E8",
    segment_sel="#FFFFFF",
    map_bg="#E8E8ED",
    map_grid="#D1D1D6",
    shadow="#000000",
    hud="#FFFFFF",
)

DARK = Palette(
    name="dark",
    window="#1C1C1E",
    sidebar="#232325",
    card="#2C2C2E",
    card_alt="#242426",
    text="#F5F5F7",
    text2="#98989D",
    text3="#636366",
    separator="#3A3A3C",
    accent="#0A84FF",
    accent_soft="#0F2A4A",
    marker_a="#FF9F0A",
    marker_b="#BF5AF2",
    green="#30D158",
    red="#FF453A",
    yellow="#FFD60A",
    track="#8E8E93",
    control="#3A3A3C",
    control_hover="#444446",
    control_pressed="#505052",
    segment_bg="#323234",
    segment_sel="#636366",
    map_bg="#151517",
    map_grid="#2C2C2E",
    shadow="#000000",
    hud="#2C2C2E",
)

FONT_FAMILIES = [
    "SF Pro Text",
    "SF Pro Display",
    "Segoe UI Variable Text",
    "Segoe UI",
    "Helvetica Neue",
    "Inter",
    "Arial",
]
MONO_FAMILIES = ["SF Mono", "Cascadia Mono", "Consolas", "Menlo", "DejaVu Sans Mono", "monospace"]


def ui_font(size: float = 10, weight: QFont.Weight = QFont.Normal) -> QFont:
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    f.setPointSizeF(size)
    f.setWeight(weight)
    try:  # cifras tabulares (como SF Pro) si la fuente lo soporta
        f.setFeature(QFont.Tag("tnum"), 1)
    except Exception:
        pass
    return f


def mono_font(size: float = 9.5) -> QFont:
    f = QFont()
    f.setFamilies(MONO_FAMILIES)
    f.setPointSizeF(size)
    f.setStyleHint(QFont.Monospace)
    return f


def _ff() -> str:
    return ", ".join(f'"{f}"' for f in FONT_FAMILIES)


def stylesheet(p: Palette) -> str:
    return f"""
* {{ font-family: {_ff()}; color: {p.text}; }}
QMainWindow, QWidget#Root {{ background: {p.window}; }}
QWidget#Sidebar {{ background: {p.sidebar}; border-right: 1px solid {p.separator}; }}
QWidget#Sidebar QWidget#SidebarContent {{ background: transparent; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QWidget#Header {{ background: {p.window}; border-bottom: 1px solid {p.separator}; }}
QWidget#BottomBar {{ background: {p.window}; border-top: 1px solid {p.separator}; }}
QWidget#Inspector {{ background: {p.window}; border-left: 1px solid {p.separator}; }}
QFrame#Card {{ background: {p.card}; border: 1px solid {p.separator}; border-radius: 12px; }}
QFrame#CardFlat {{ background: {p.card}; border-radius: 10px; border: none; }}
QLabel {{ background: transparent; }}
QLabel#Title {{ font-size: 17px; font-weight: 700; }}
QLabel#Subtitle {{ color: {p.text2}; font-size: 12px; }}
QLabel#Section {{ color: {p.text2}; font-size: 11px; font-weight: 600; padding: 10px 4px 2px 4px; }}
QLabel#Secondary {{ color: {p.text2}; font-size: 12px; }}
QLabel#Tertiary {{ color: {p.text3}; font-size: 11px; }}
QLabel#Key {{ color: {p.text2}; font-size: 12px; }}
QLabel#Value {{ font-size: 12px; font-weight: 500; }}
QLabel#BigTime {{ font-size: 15px; font-weight: 600; }}
QLabel#Badge {{ background: {p.accent_soft}; color: {p.accent}; border-radius: 8px; padding: 1px 7px; font-size: 11px; font-weight: 600; }}

QPushButton, QToolButton {{
    background: {p.control}; border: 1px solid {p.separator}; border-radius: 7px;
    padding: 4px 11px; font-size: 12px; min-height: 18px;
}}
QPushButton:hover, QToolButton:hover {{ background: {p.control_hover}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {p.control_pressed}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {p.text3}; }}
QPushButton#Primary {{ background: {p.accent}; color: white; border: 1px solid {p.accent}; font-weight: 600; }}
QPushButton#Primary:hover {{ background: {QColor(p.accent).lighter(110).name()}; }}
QPushButton#Primary:disabled {{ background: {p.control}; color: {p.text3}; border: 1px solid {p.separator}; }}
QToolButton#Plain, QPushButton#Plain {{ background: transparent; border: none; border-radius: 7px; padding: 4px; }}
QToolButton#Plain:hover, QPushButton#Plain:hover {{ background: {p.control_hover}; }}
QToolButton#Plain:checked {{ background: {p.accent_soft}; }}
QToolButton#Play {{ background: {p.accent}; border: none; border-radius: 17px; }}
QToolButton#Play:hover {{ background: {QColor(p.accent).lighter(112).name()}; }}
QToolButton#MarkerA {{ color: {p.marker_a}; font-weight: 700; }}
QToolButton#MarkerB {{ color: {p.marker_b}; font-weight: 700; }}
QToolButton#Hud {{ background: {p.hud}; border: 1px solid {p.separator}; border-radius: 9px; padding: 5px; }}
QToolButton#Hud:hover {{ background: {p.control_hover}; }}
QToolButton#Hud:checked {{ background: {p.accent}; border: 1px solid {p.accent}; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {p.control}; border: 1px solid {p.separator}; border-radius: 7px;
    padding: 3px 8px; font-size: 12px; selection-background-color: {p.accent}; selection-color: white;
    min-height: 18px;
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border: 2px solid {p.accent}; padding: 2px 7px; }}
QLineEdit#TimeEdit {{ font-size: 14px; font-weight: 600; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0px; border: none; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{
    background: {p.card}; border: 1px solid {p.separator}; border-radius: 8px; padding: 4px;
    selection-background-color: {p.accent}; selection-color: white; outline: none;
}}
QListWidget {{ background: {p.card}; border: 1px solid {p.separator}; border-radius: 10px; padding: 3px; font-size: 12px; outline: none; }}
QListWidget::item {{ padding: 4px 6px; border-radius: 6px; }}
QListWidget::item:selected {{ background: {p.accent}; color: white; }}
QListWidget::item:hover:!selected {{ background: {p.control_hover}; }}

QSlider::groove:horizontal {{ height: 4px; background: {p.separator}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {p.accent}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: white; border: 1px solid {p.separator}; width: 18px; height: 18px; margin: -8px 0; border-radius: 9px;
}}
QSplitter::handle {{ background: {p.separator}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {p.text3}; border-radius: 3px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {p.text3}; border-radius: 3px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QToolTip {{ background: {p.card}; color: {p.text}; border: 1px solid {p.separator}; border-radius: 6px; padding: 4px 6px; }}
QMenu {{ background: {p.card}; border: 1px solid {p.separator}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 5px 18px; border-radius: 5px; }}
QMenu::item:selected {{ background: {p.accent}; color: white; }}
QStatusBar {{ background: {p.window}; color: {p.text2}; border-top: 1px solid {p.separator}; }}
QStatusBar QLabel {{ color: {p.text2}; font-size: 11px; }}
"""


def qt_palette(p: Palette) -> QPalette:
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(p.window))
    pal.setColor(QPalette.WindowText, QColor(p.text))
    pal.setColor(QPalette.Base, QColor(p.card))
    pal.setColor(QPalette.AlternateBase, QColor(p.card_alt))
    pal.setColor(QPalette.Text, QColor(p.text))
    pal.setColor(QPalette.Button, QColor(p.control))
    pal.setColor(QPalette.ButtonText, QColor(p.text))
    pal.setColor(QPalette.Highlight, QColor(p.accent))
    pal.setColor(QPalette.HighlightedText, QColor("white"))
    pal.setColor(QPalette.ToolTipBase, QColor(p.card))
    pal.setColor(QPalette.ToolTipText, QColor(p.text))
    pal.setColor(QPalette.PlaceholderText, QColor(p.text3))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(p.text3))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(p.text3))
    return pal


class ThemeManager(QObject):
    """Mantiene el modo (system/light/dark) y avisa a los widgets que se pintan a mano."""

    changed = Signal(object)  # Palette
    _instance: "ThemeManager | None" = None

    def __init__(self):
        super().__init__()
        self.mode = "system"
        self.palette: Palette = LIGHT
        hints = QGuiApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(lambda *_: self.mode == "system" and self.apply())

    @classmethod
    def get(cls) -> "ThemeManager":
        if cls._instance is None:
            cls._instance = ThemeManager()
        return cls._instance

    def system_is_dark(self) -> bool:
        hints = QGuiApplication.styleHints()
        try:
            return hints.colorScheme() == Qt.ColorScheme.Dark
        except Exception:
            return False

    def set_mode(self, mode: str):
        self.mode = mode
        self.apply()

    def apply(self):
        dark = self.mode == "dark" or (self.mode == "system" and self.system_is_dark())
        self.palette = DARK if dark else LIGHT
        app = QApplication.instance()
        app.setPalette(qt_palette(self.palette))
        app.setStyleSheet(stylesheet(self.palette))
        for w in app.topLevelWidgets():
            set_native_titlebar_dark(w, dark)
            set_native_icon(w)
        self.changed.emit(self.palette)


def current() -> Palette:
    return ThemeManager.get().palette


def set_native_titlebar_dark(widget, dark: bool):
    """En Windows 10/11 pone la barra de título nativa en oscuro/claro."""
    if sys.platform != "win32" or not widget.isWindow():
        return
    try:
        import ctypes

        hwnd = int(widget.winId())
        value = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (nuevo / antiguo)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
    except Exception:
        pass


_ASSETS = __import__("pathlib").Path(__file__).resolve().parent / "assets"


def app_icon():
    """QIcon de la app con todos los tamaños (desde el PNG, sin depender del lector de .ico)."""
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QIcon, QPixmap

    icon = QIcon()
    src = QPixmap(str(_ASSETS / "flamuav.png"))
    if src.isNull():
        return QIcon(str(_ASSETS / "flamuav.ico"))
    for s in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256):
        icon.addPixmap(src.scaled(QSize(s, s), Qt.KeepAspectRatio, Qt.SmoothTransformation))
    return icon


_hicons: dict = {}


def set_native_icon(widget):
    """Windows: asigna el .ico a la ventana con WM_SETICON (lo que usa la barra de tareas y Alt+Tab)."""
    if sys.platform != "win32" or not widget.isWindow():
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                      ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.SendMessageW.restype = ctypes.c_ssize_t
        ico = str(_ASSETS / "flamuav.ico")
        IMAGE_ICON, LR_LOADFROMFILE, WM_SETICON = 1, 0x10, 0x80
        if not _hicons:
            cx_big = user32.GetSystemMetrics(11) or 32     # SM_CXICON
            cx_small = user32.GetSystemMetrics(49) or 16   # SM_CXSMICON
            _hicons["big"] = user32.LoadImageW(None, ico, IMAGE_ICON, cx_big * 2, cx_big * 2, LR_LOADFROMFILE)
            _hicons["small"] = user32.LoadImageW(None, ico, IMAGE_ICON, cx_small, cx_small, LR_LOADFROMFILE)
        hwnd = int(widget.winId())
        if _hicons.get("big"):
            user32.SendMessageW(hwnd, WM_SETICON, 1, _hicons["big"])    # ICON_BIG
        if _hicons.get("small"):
            user32.SendMessageW(hwnd, WM_SETICON, 0, _hicons["small"])  # ICON_SMALL
    except Exception:
        pass
