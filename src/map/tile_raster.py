from __future__ import annotations
import argparse
import csv
from pathlib import Path

import cv2
import numpy as np
import rasterio
from rasterio.windows import Window
from rasterio.windows import bounds as window_bounds
from pyproj import Transformer

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=Path, required=True, help="GeoTIFF ya en EPSG:32630 (recomendado)")
    ap.add_argument("--out_dir", type=Path, default=Path("data/processed/maps/tiles"))
    ap.add_argument("--index_csv", type=Path, default=Path("data/processed/maps/tiles.csv"))

    ap.add_argument("--tile", type=int, default=1024, help="tile size en px")
    ap.add_argument("--overlap", type=int, default=0, help="overlap en px")
    ap.add_argument("--levels", nargs="+", type=int, default=[1, 2, 4], help="factores de downsample")
    ap.add_argument("--keep_partial", action="store_true", help="guardar tiles parciales del borde")
    ap.add_argument("--jpg_q", type=int, default=95)
    args = ap.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    args.index_csv.parent.mkdir(parents=True, exist_ok=True)

    stride = args.tile - args.overlap
    if stride <= 0:
        raise ValueError("tile - overlap debe ser > 0")

    with rasterio.open(args.src) as ds:
        crs = ds.crs.to_string()
        # resolución (m/px) aprox
        base_res_x = abs(ds.transform.a)
        base_res_y = abs(ds.transform.e)

        # para index extra: lat/lon del centro
        to_ll = Transformer.from_crs(ds.crs, "EPSG:4326", always_xy=True)

        rows = []

        for factor in args.levels:
            level_dir = args.out_dir / f"level_{factor}"
            level_dir.mkdir(parents=True, exist_ok=True)

            tile_id = 0
            for row_off in range(0, ds.height, stride):
                for col_off in range(0, ds.width, stride):
                    w = min(args.tile, ds.width - col_off)
                    h = min(args.tile, ds.height - row_off)

                    if (w < args.tile or h < args.tile) and not args.keep_partial:
                        continue

                    win = Window(col_off, row_off, w, h)

                    # Leer (bands, h, w)
                    data = ds.read(window=win, out_shape=(ds.count, int(h / factor), int(w / factor)))

                    # Pasar a HWC RGB
                    if data.shape[0] >= 3:
                        rgb = np.transpose(data[:3, :, :], (1, 2, 0))
                    else:
                        gray = data[0, :, :]
                        rgb = np.stack([gray, gray, gray], axis=-1)

                    # Asegurar uint8
                    if rgb.dtype != np.uint8:
                        rgb = np.clip(rgb, 0, 255).astype(np.uint8)

                    # Guardar JPG
                    out_path = level_dir / f"tile_{tile_id:06d}.jpg"
                    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                    cv2.imwrite(str(out_path), bgr, [cv2.IMWRITE_JPEG_QUALITY, args.jpg_q])

                    # Bounds UTM del tile en el CRS del raster
                    bxmin, bymin, bxmax, bymax = window_bounds(win, ds.transform)
                    cx = 0.5 * (bxmin + bxmax)
                    cy = 0.5 * (bymin + bymax)
                    lon, lat = to_ll.transform(cx, cy)

                    rows.append({
                        "level_factor": factor,
                        "tile_id": tile_id,
                        "path": out_path.as_posix(),
                        "bbox_xmin": bxmin,
                        "bbox_ymin": bymin,
                        "bbox_xmax": bxmax,
                        "bbox_ymax": bymax,
                        "center_x": cx,
                        "center_y": cy,
                        "center_lat": lat,
                        "center_lon": lon,
                        "crs": crs,
                        "pixel_size_m_x": base_res_x * factor,
                        "pixel_size_m_y": base_res_y * factor,
                        "tile_px": args.tile,
                        "stride_px": stride,
                    })

                    tile_id += 1

    # Guardar índice
    with args.index_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else [])
        w.writeheader()
        for r in rows:
            w.writerow(r)

    print(f"OK -> tiles en {args.out_dir}")
    print(f"Index -> {args.index_csv} (tiles: {len(rows)})")

if __name__ == "__main__":
    main()
