@echo off
cd /d "%~dp0..\..\.."
set PY="C:\Program Files\Python313\python.exe"
if not exist %PY% set PY=python
%PY% -u scripts\src\map\download_wms_geotiff.py --dataset data/processed/dataset.csv --margin_m 1500 --wms https://www.ign.es/wms-inspire/pnoa-ma --layer OI.OrthoimageCoverage --crs EPSG:25830 --gsd 0.5 --max_size 2048 --format image/jpeg --out data/processed/maps/map_raw_grande_corregido.tif --meta data/processed/maps/map_meta_grande_corregido.json > "scripts\FlamUAV\pruebas\descarga_corregida.log" 2>&1
echo FIN codigo %errorlevel% >> "scripts\FlamUAV\pruebas\descarga_corregida.log"
type "scripts\FlamUAV\pruebas\descarga_corregida.log"
timeout /t 10
