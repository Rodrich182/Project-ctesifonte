@echo off
cd /d "%~dp0..\..\.."
set PY="C:\Program Files\Python313\python.exe"
if not exist %PY% set PY=python
echo Descargando ortofoto grande (margen 1500 m)... > "scripts\FlamUAV\pruebas\descarga_grande.log"
start "" /low /b /wait %PY% -u scripts\src\map\download_wms_geotiff.py --dataset data/processed/dataset.csv --margin_m 1500 --wms https://www.ign.es/wms-inspire/pnoa-ma --layer OI.OrthoimageCoverage --crs EPSG:25830 --gsd 0.5 --max_size 4096 --format image/jpeg --out data/processed/maps/map_raw_grande.tif --meta data/processed/maps/map_meta_grande.json >> "scripts\FlamUAV\pruebas\descarga_grande.log" 2>&1
echo FIN codigo %errorlevel% >> "scripts\FlamUAV\pruebas\descarga_grande.log"
type "scripts\FlamUAV\pruebas\descarga_grande.log"
timeout /t 15
