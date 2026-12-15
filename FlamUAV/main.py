"""FlamUAV · interfaz de inspección para la localización absoluta de drones sin GPS.

Ejecutar:  python main.py
"""
import os
import sys

# límite de hilos por defecto antes de importar numpy/OpenCV (luego se ajusta desde la barra lateral)
_default = str(max(1, (os.cpu_count() or 2) // 2))
for _v in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ.setdefault(_v, _default)

from PySide6.QtWidgets import QApplication  # noqa: E402

from flamuav.app import MainWindow  # noqa: E402
from flamuav.theme import ThemeManager, app_icon, ui_font  # noqa: E402


def main():
    if sys.platform == "win32":
        try:  # icono propio en la barra de tareas
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FlamUAV.TFM.App.2")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("FlamUAV")
    app.setOrganizationName("FlamUAV")
    app.setStyle("Fusion")
    app.setFont(ui_font(9.5))
    app.setWindowIcon(app_icon())   # ventana, barra de tareas y Alt+Tab
    win = MainWindow()
    win.setWindowIcon(app_icon())
    win.show()
    ThemeManager.get().apply()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
