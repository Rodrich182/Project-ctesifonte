"""Descripción declarativa de los scripts del TFM (scripts/src) y sus argumentos.

La GUI NO modifica los scripts: solo construye la línea de comandos con estos datos
y la ejecuta con la carpeta del proyecto (TFM) como directorio de trabajo, igual que
si se lanzaran a mano desde la terminal.
"""
from __future__ import annotations

from dataclasses import dataclass

P = "data/processed"


@dataclass(frozen=True)
class Param:
    flag: str                 # "--video"
    label: str
    kind: str                 # file_in | file_out | dir | text | int | float | bool | choice | list | opt_float
    default: object = ""
    help: str = ""
    choices: tuple = ()
    source: str | None = None  # srt | video | marker_a | marker_b | frame_id | dataset_x | dataset_y
    minimum: float = -1e9
    maximum: float = 1e9
    step: float = 1.0
    decimals: int = 2


@dataclass(frozen=True)
class Step:
    id: str
    group: str
    title: str
    script: str               # relativo a scripts/src
    summary: str
    params: tuple = ()
    enabled_default: bool = True
    warning: str = ""
    produces: tuple = ()      # flags cuyo valor es la salida principal (para "abrir")
    loads_results: bool = False
    blocking: bool = True     # False: si falla, la cola sigue con el siguiente paso


GROUPS = [
    ("ingest", "1 · Ingesta"),
    ("map", "2 · Mapa de referencia"),
    ("retrieval", "3 · Recuperación"),
    ("localize", "4 · Emparejamiento fino"),
]

STEPS: list[Step] = [
    # ------------------------------------------------------------------ ingesta
    Step("parse_srt", "ingest", "Leer telemetría SRT", "ingest/parse_dji_srt.py",
         "Extrae t, lat, lon y altura del .SRT de DJI a un CSV (ground truth GPS).",
         (
             Param("--srt", "Archivo SRT", "file_in", "", "Se rellena con el SRT elegido en la barra lateral", source="srt"),
             Param("--out", "CSV de salida", "file_out", f"{P}/gps_raw.csv"),
             Param("--unmatched", "Bloques sin GPS", "file_out", f"{P}/srt_unmatched.txt"),
         ), produces=("--out",)),
    Step("extract_frames", "ingest", "Extraer fotogramas", "ingest/extract_frames.py",
         "Guarda fotogramas JPG del vídeo entre t0 y t1 a la frecuencia indicada.",
         (
             Param("--video", "Vídeo", "file_in", "", "Se rellena con el vídeo de la barra lateral", source="video"),
             Param("--out_dir", "Carpeta de fotogramas", "dir", "data/frames"),
             Param("--out_csv", "CSV de fotogramas", "file_out", f"{P}/frames.csv"),
             Param("--t0", "Inicio t0 (s)", "float", 50.0, "Tramo útil del vuelo. Botón A = marca A", source="marker_a",
                   minimum=0, maximum=1e6, step=1, decimals=3),
             Param("--t1", "Fin t1 (s)", "float", 497.0, "Botón B = marca B", source="marker_b",
                   minimum=0, maximum=1e6, step=1, decimals=3),
             Param("--fps", "Fotogramas por segundo", "float", 2.0, minimum=0.01, maximum=120, step=0.5),
             Param("--jpeg_q", "Calidad JPEG", "int", 95, minimum=10, maximum=100),
         ), produces=("--out_csv",)),
    Step("build_dataset", "ingest", "Construir dataset", "ingest/build_dataset.py",
         "Une cada fotograma con su posición GPS (por tiempo) y la pasa a UTM.",
         (
             Param("--frames_csv", "CSV de fotogramas", "file_in", f"{P}/frames.csv"),
             Param("--gps_csv", "CSV GPS", "file_in", f"{P}/gps_raw.csv"),
             Param("--out", "Dataset de salida", "file_out", f"{P}/dataset.csv"),
             Param("--max_dt", "Desfase máx. (s)", "float", 1.0, minimum=0, maximum=60, step=0.1),
         ), produces=("--out",)),
    # ------------------------------------------------------------------ mapa
    Step("wms_caps", "map", "Capas del servicio WMS", "map/wms_capabilities.py",
         "Descarga el GetCapabilities del WMS y lista las capas disponibles.",
         (
             Param("--url", "URL del WMS", "text", "https://www.ign.es/wms-inspire/pnoa-ma"),
             Param("--out", "Lista de capas", "file_out", f"{P}/maps/layers.txt"),
             Param("--dump", "XML descargado", "file_out", f"{P}/maps/_capabilities.xml"),
             Param("--timeout", "Timeout (s)", "int", 300, minimum=5, maximum=3600),
             Param("--retries", "Reintentos", "int", 6, minimum=0, maximum=50),
         ), enabled_default=False, produces=("--out",)),
    Step("download_map", "map", "Descargar ortofoto", "map/download_wms_geotiff.py",
         "Pide al WMS la ortofoto que cubre el vuelo (+ margen) y la guarda como GeoTIFF.",
         (
             Param("--dataset", "Dataset", "file_in", f"{P}/dataset.csv"),
             Param("--margin_m", "Margen (m)", "float", 300.0, minimum=0, maximum=10000, step=50),
             Param("--wms", "URL del WMS", "text", "https://www.ign.es/wms-inspire/pnoa-ma"),
             Param("--layer", "Capa", "text", "OI.OrthoimageCoverage"),
             Param("--crs", "CRS de la petición", "text", "EPSG:25830"),
             Param("--gsd", "GSD (m/píxel)", "float", 0.5, minimum=0.05, maximum=50, step=0.05),
             Param("--max_size", "Máx. píxeles por petición", "int", 4096, minimum=256, maximum=16384, step=256),
             Param("--format", "Formato", "choice", "image/jpeg", choices=("image/jpeg", "image/png")),
             Param("--time", "TIME (opcional)", "text", ""),
             Param("--out", "GeoTIFF", "file_out", f"{P}/maps/map_raw.tif"),
             Param("--meta", "Metadatos", "file_out", f"{P}/maps/map_meta.json"),
         ), produces=("--out",)),
    Step("reproject", "map", "Reproyectar a UTM", "map/reproject_raster.py",
         "Reproyecta el GeoTIFF al CRS del dataset (UTM 30N).",
         (
             Param("--src", "GeoTIFF origen", "file_in", f"{P}/maps/map_raw.tif"),
             Param("--dst", "GeoTIFF destino", "file_out", f"{P}/maps/map_32630.tif"),
             Param("--dst_crs", "CRS destino", "text", "EPSG:32630"),
             Param("--resampling", "Remuestreo", "choice", "bilinear", choices=("nearest", "bilinear", "cubic")),
         ), produces=("--dst",)),
    Step("tile", "map", "Teselar el mapa", "map/tile_raster.py",
         "Corta el GeoTIFF en teselas JPG (varios niveles de reducción) con su índice.",
         (
             Param("--src", "GeoTIFF", "file_in", f"{P}/maps/map_32630.tif"),
             Param("--out_dir", "Carpeta de teselas", "dir", f"{P}/maps/tiles"),
             Param("--index_csv", "Índice de teselas", "file_out", f"{P}/maps/tiles.csv"),
             Param("--tile", "Tamaño tesela (px)", "int", 1024, minimum=64, maximum=8192, step=64),
             Param("--overlap", "Solape (px)", "int", 0, minimum=0, maximum=8000, step=32),
             Param("--levels", "Niveles (factores)", "list", "1 2 4", "Separados por espacios"),
             Param("--keep_partial", "Guardar teselas parciales del borde", "bool", False),
             Param("--jpg_q", "Calidad JPEG", "int", 95, minimum=10, maximum=100),
         ), produces=("--index_csv",)),
    # ------------------------------------------------------------------ recuperación
    Step("tile_desc", "retrieval", "Descriptores de teselas", "retrieval/build_tile_descriptors.py",
         "Calcula el descriptor global baseline (gris 32×32 normalizado) de cada tesela.",
         (
             Param("--tiles_csv", "Índice de teselas", "file_in", f"{P}/maps/tiles.csv"),
             Param("--out_dir", "Carpeta de salida", "dir", f"{P}/maps"),
             Param("--out_hw", "Lado del descriptor", "int", 32, minimum=4, maximum=512),
         ), enabled_default=False),
    Step("retrieve_global", "retrieval", "Top-K global", "retrieval/retrieve_topk.py",
         "Busca las K teselas más parecidas a cada fotograma en todo el mapa.",
         (
             Param("--dataset", "Dataset", "file_in", f"{P}/dataset.csv"),
             Param("--tiles_meta", "Meta descriptores", "file_in", f"{P}/maps/tile_desc_meta.csv"),
             Param("--tiles_desc", "Descriptores (.npy)", "file_in", f"{P}/maps/tile_desc_32x32.npy"),
             Param("--k", "K candidatos", "int", 10, minimum=1, maximum=500),
             Param("--limit", "Límite de fotogramas (0 = todos)", "int", 0, minimum=0, maximum=10**7),
             Param("--out_hw", "Lado del descriptor", "int", 32, minimum=4, maximum=512),
             Param("--scales", "Escalas (recorte central)", "text", "1.0,0.85"),
             Param("--crop_bottom", "Recorte inferior", "float", 0.12, minimum=0, maximum=0.9, step=0.01),
             Param("--only_level", "Solo nivel (0 = todos)", "int", 0, minimum=0, maximum=64),
             Param("--use_rotations", "Probar rotaciones 0/90/180/270", "bool", False),
             Param("--use_clahe", "CLAHE", "bool", False),
             Param("--dedup_tile_id", "Sin duplicados por tile_id", "bool", False),
             Param("--out", "CSV top-K", "file_out", f"{P}/retrieval/topk_candidates_global.csv"),
         ), enabled_default=False, produces=("--out",)),
    Step("retrieve_local", "retrieval", "Top-K local (radio)", "retrieval/retrieve_topk_local.py",
         "Busca las K teselas más parecidas (descriptor de bordes) dentro de un radio alrededor de una semilla.",
         (
             Param("--dataset", "Dataset", "file_in", f"{P}/dataset.csv"),
             Param("--tiles_csv", "Índice de teselas", "file_in", f"{P}/maps/tiles.csv"),
             Param("--k", "K candidatos", "int", 10, minimum=1, maximum=500),
             Param("--radius_m", "Radio de búsqueda (m)", "float", 300.0, minimum=1, maximum=100000, step=25),
             Param("--out_hw", "Lado del descriptor", "int", 64, minimum=4, maximum=512),
             Param("--only_level", "Solo nivel (0 = todos)", "int", 4, minimum=0, maximum=64),
             Param("--crop_bottom", "Recorte inferior", "float", 0.12, minimum=0, maximum=0.9, step=0.01),
             Param("--limit", "Límite de fotogramas (0 = todos)", "int", 0, minimum=0, maximum=10**7),
             Param("--use_clahe", "CLAHE", "bool", False),
             Param("--dedup_tile_id", "Sin duplicados por tile_id", "bool", False),
             Param("--seed_from_gt", "Semilla = GT del primer fotograma", "bool", True,
                   "Solo para pruebas: usa el GPS real como punto de partida"),
             Param("--seed_x", "Semilla X UTM (opcional)", "opt_float", None, source="dataset_x",
                   minimum=-1e8, maximum=1e8, step=10, decimals=2),
             Param("--seed_y", "Semilla Y UTM (opcional)", "opt_float", None, source="dataset_y",
                   minimum=-1e8, maximum=1e8, step=10, decimals=2),
             Param("--out", "CSV top-K", "file_out", f"{P}/retrieval/topk_candidates_local.csv"),
         ), produces=("--out",),
         warning="Con «Semilla = GT» el radio de búsqueda se centra en el GPS real: sirve para probar, no como resultado final."),
    Step("eval_recall", "retrieval", "Evaluar Recall@10", "retrieval/eval_recall.py",
         "Mide si la tesela correcta está entre los 10 candidatos (primeros 20 fotogramas).",
         (), enabled_default=False, blocking=False,
         warning="Si falla, el pipeline continúa con el paso siguiente. Este script no admite argumentos y lee rutas fijas: data/processed/maps/icv2022/tiles.csv "
                 "y retrieval/topk_candidates_local.csv. Si esas rutas no existen fallará."),
    # ------------------------------------------------------------------ localización
    Step("localize", "localize", "Localizar (SIFT/ORB + RANSAC)", "localize/localize_opencv_from_topk.py",
         "Empareja cada fotograma con sus K teselas candidatas, estima la homografía y calcula la posición y el error.",
         (
             Param("--dataset", "Dataset", "file_in", f"{P}/dataset.csv"),
             Param("--topk", "CSV top-K", "file_in", f"{P}/retrieval/topk_candidates_local.csv"),
             Param("--out", "CSV de estimaciones", "file_out", f"{P}/results/estimates_opencv.csv"),
             Param("--detector", "Detector", "choice", "sift", choices=("sift", "orb")),
             Param("--k", "K candidatos a probar", "int", 10, minimum=1, maximum=500),
             Param("--limit", "Límite de fotogramas (0 = todos)", "int", 0, minimum=0, maximum=10**7),
             Param("--frame_width", "Ancho del fotograma (px)", "int", 1024, minimum=128, maximum=8192, step=64),
             Param("--crop_bottom", "Recorte inferior", "float", 0.12, minimum=0, maximum=0.9, step=0.01),
             Param("--ratio", "Ratio de Lowe", "float", 0.90, minimum=0.1, maximum=1.0, step=0.01),
             Param("--ransac", "Umbral RANSAC (px)", "float", 10.0, minimum=0.5, maximum=100, step=0.5),
             Param("--min_good", "Mín. buenas correspondencias", "int", 15, minimum=1, maximum=10000),
             Param("--min_inliers", "Mín. inliers", "int", 10, minimum=1, maximum=10000),
             Param("--min_inlier_ratio", "Mín. ratio de inliers", "float", 0.08, minimum=0, maximum=1, step=0.01),
             Param("--tile_scales", "Escalas de tesela", "text", "0.5,0.65,0.8,1.0,1.25,1.5"),
             Param("--use_clahe", "CLAHE", "bool", False),
             Param("--dedup_tile_id", "Sin duplicados por tile_id", "bool", False),
             Param("--debug_frame_id", "Fotograma de depuración (-1 = no)", "int", -1, source="frame_id",
                   minimum=-1, maximum=10**7),
             Param("--debug_out", "Carpeta de depuración", "dir", f"{P}/debug"),
         ), produces=("--out",), loads_results=True),
]

STEP_BY_ID = {s.id: s for s in STEPS}

# módulos que importan los scripts → paquete pip
DEPENDENCIES = {
    "numpy": "numpy",
    "cv2": "opencv-python",
    "pandas": "pandas",
    "pyproj": "pyproj",
    "rasterio": "rasterio",
    "tqdm": "tqdm",
    "srt": "srt",
    "requests": "requests",
    "urllib3": "urllib3",
}
