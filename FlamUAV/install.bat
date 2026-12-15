@echo off
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py
echo Usando %PY% > install_log.txt
%PY% --version >> install_log.txt 2>&1
%PY% -m pip install --upgrade pip >> install_log.txt 2>&1
%PY% -m pip install -r requirements.txt >> install_log.txt 2>&1
%PY% -c "import PySide6, cv2, numpy, psutil; print(\"OK PySide6\", PySide6.__version__, \"OpenCV\", cv2.__version__, \"numpy\", numpy.__version__, \"psutil\", psutil.__version__)" >> install_log.txt 2>&1
echo FIN >> install_log.txt
type install_log.txt
pause
