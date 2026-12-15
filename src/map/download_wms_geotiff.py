from __future__ import annotations
import argparse
import json
import math
from pathlib import Path
from datetime import datetime, timezone

import cv2
import numpy as np
import pandas as pd
import requests
import rasterio
from rasterio.transform import from_bounds
from pyproj import Transformer

def dataset_bbox_utm(dataset_csv: Path, margin_m: float):
    df = pd.read_csv(dataset_csv)
    epsg = int(df["utm_epsg"].iloc[0])
    xmin, xmax = float(df["x_utm"].min()), float(df["x_utm"].max())
    ymin, ymax = float(df["y_utm"].min()), float(df["y_utm"].max())
    return epsg, xmin - margin_m, ymin - margin_m, xmax + margin_m, ymax + margin_m

def transform_bbox(src_epsg: int, dst_epsg: int, xmin, ymin, xmax, ymax):
    if src_epsg == dst_epsg:
        return xmin, ymin, xmax, ymax
    tr = Transformer.from_crs(f"EPSG:{src_epsg}", f"EPSG:{dst_epsg}", always_xy=True)
    xs, ys = tr.transform([xmin, xmax, xmin, xmax], [ymin, ymin, ymax, ymax])
    return min(xs), min(ys), max(xs), max(ys)

def ensure_base_wms(url: str) -> str:
    u = url.strip()
    if "?" in u:
        return u
    return u + "?"

def build_getmap_url(base_wms: str, layer: str, crs: str, bbox, width: int, height: int,
                     fmt: str, time_param: str | None, version: str = "1.1.1"):
    params = {
        "SERVICE": "WMS",
        "REQUEST": "GetMap",
        "VERSION": version,
        "LAYERS": layer,
        "STYLES": "",
        "SRS": crs,
        "BBOX": f"{bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}",
        "WIDTH": str(width),
        "HEIGHT": str(height),
        "FORMAT": fmt,
        "TRANSPARENT": "FALSE",
    }
    if time_param:
        params["TIME"] = time_param

    from urllib.parse import urlencode
    qs = urlencode(params, safe=",:")
    sep = "&" if base_wms.endswith("?") is False and "?" in base_wms else ""
    if base_wms.endswith("?"):
        return base_wms + qs
    if "?" in base_wms:
        return base_wms + "&" + qs
    return base_wms + "?" + qs

def decode_image(content: bytes):
    arr = np.frombuffer(content, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_UNCHANGED)
    if img is None:
        raise RuntimeError("No se pudo decodificar la imagen (respuesta no es imagen).")
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)
    elif img.shape[2] == 4:
        img = img[:, :, :3]
    img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    return img

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", type=Path, default=Path("data/processed/dataset.csv"))
    ap.add_argument("--margin_m", type=float, default=300.0)

    ap.add_argument("--wms", required=True, help="Base WMS (sin GetCapabilities)")
    ap.add_argument("--layer", required=True, help="Nombre de capa (usa wms_capabilities.py)")
    ap.add_argument("--crs", default="EPSG:25830", help="CRS en el que pedir el WMS (metros recomendado)")
    ap.add_argument("--gsd", type=float, default=0.5, help="Resolución deseada (m/pixel) en el CRS de salida")
    ap.add_argument("--max_size", type=int, default=4096, help="Máximo WIDTH/HEIGHT por petición")

    ap.add_argument("--format", default="image/jpeg", help="image/jpeg o image/png")
    ap.add_argument("--time", default="", help="TIME si el servicio lo soporta (opcional)")

    ap.add_argument("--out", type=Path, default=Path("data/processed/maps/map_raw.tif"))
    ap.add_argument("--meta", type=Path, default=Path("data/processed/maps/map_meta.json"))
    args = ap.parse_args()

    src_epsg, xmin, ymin, xmax, ymax = dataset_bbox_utm(args.dataset, args.margin_m)

    dst_epsg = int(args.crs.split(":")[1])
    bxmin, bymin, bxmax, bymax = transform_bbox(src_epsg, dst_epsg, xmin, ymin, xmax, ymax)

    width_total = int(math.ceil((bxmax - bxmin) / args.gsd))
    height_total = int(math.ceil((bymax - bymin) / args.gsd))

    xres = (bxmax - bxmin) / max(1, width_total)
    yres = (bymax - bymin) / max(1, height_total)

    cols = int(math.ceil(width_total / args.max_size))
    rows = int(math.ceil(height_total / args.max_size))

    out_rgb = np.zeros((height_total, width_total, 3), dtype=np.uint8)

    base_wms = ensure_base_wms(args.wms)
    time_param = args.time.strip() or None

    for r in range(rows):
        for c in range(cols):
            x0 = bxmin + c * args.max_size * xres
            x1 = min(bxmin + (c + 1) * args.max_size * xres, bxmax)
            y1 = bymax - r * args.max_size * yres
            y0 = max(bymax - (r + 1) * args.max_size * yres, bymin)
            
            w = int(round((x1 - x0) / xres))
            h = int(round((y1 - y0) / yres))
            w = max(1, min(args.max_size, w))
            h = max(1, min(args.max_size, h))

            url = build_getmap_url(
                base_wms=base_wms,
                layer=args.layer,
                crs=args.crs,
                bbox=(x0, y0, x1, y1),
                width=w,
                height=h,
                fmt=args.format,
                time_param=time_param,
            )

            resp = requests.get(url, timeout=120)
            resp.raise_for_status()
            img = decode_image(resp.content)

            img = img[:h, :w, :]

            r0 = r * args.max_size
            c0 = c * args.max_size
            out_rgb[r0:r0 + img.shape[0], c0:c0 + img.shape[1], :] = img

    args.out.parent.mkdir(parents=True, exist_ok=True)
    transform = from_bounds(bxmin, bymin, bxmax, bymax, width_total, height_total)

    with rasterio.open(
        args.out,
        "w",
        driver="GTiff",
        height=height_total,
        width=width_total,
        count=3,
        dtype=out_rgb.dtype,
        crs=args.crs,
        transform=transform,
        compress="deflate",
    ) as dst:
        dst.write(np.transpose(out_rgb, (2, 0, 1)))

    meta = {
        "source_dataset": str(args.dataset),
        "downloaded_at_utc": datetime.now(timezone.utc).isoformat(),
        "wms": args.wms,
        "layer": args.layer,
        "time": time_param,
        "crs": args.crs,
        "bbox_crs": [bxmin, bymin, bxmax, bymax],
        "gsd_requested_m_per_px": args.gsd,
        "pixel_size_m": [xres, yres],
        "size_px": [width_total, height_total],
        "note": "GeoTIFF generado a partir de WMS GetMap (mosaico si excede max_size).",
    }

    args.meta.parent.mkdir(parents=True, exist_ok=True)
    args.meta.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    print(f"OK -> {args.out}")
    print(f"Meta -> {args.meta}")

if __name__ == "__main__":
    main()
