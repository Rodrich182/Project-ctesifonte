from __future__ import annotations
import argparse
from pathlib import Path
import pandas as pd
from pyproj import Transformer

def utm_epsg_from_mean(lat: float, lon: float) -> int:
    zone = int((lon + 180) // 6) + 1
    north = lat >= 0
    return (32600 + zone) if north else (32700 + zone)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames_csv", default=Path("data/processed/frames.csv"), type=Path)
    ap.add_argument("--gps_csv", default=Path("data/processed/gps_raw.csv"), type=Path)
    ap.add_argument("--out", default=Path("data/processed/dataset.csv"), type=Path)
    ap.add_argument("--max_dt", type=float, default=1.0, help="máx diferencia temporal (s)")
    args = ap.parse_args()

    frames = pd.read_csv(args.frames_csv)
    gps = pd.read_csv(args.gps_csv)

    frames = frames.sort_values("t_s")
    gps = gps.sort_values("t_s")

    gps_i = gps.set_index("t_s").interpolate(method="index").reset_index()

    merged = pd.merge_asof(
        frames, gps_i,
        on="t_s", direction="nearest",
        tolerance=args.max_dt
    )

    merged = merged.dropna(subset=["lat", "lon"]).copy()

    mean_lat = float(merged["lat"].mean())
    mean_lon = float(merged["lon"].mean())
    epsg = utm_epsg_from_mean(mean_lat, mean_lon)

    transformer = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    x, y = transformer.transform(merged["lon"].to_numpy(), merged["lat"].to_numpy())
    merged["x_utm"] = x
    merged["y_utm"] = y
    merged["utm_epsg"] = epsg

    args.out.parent.mkdir(parents=True, exist_ok=True)
    merged.to_csv(args.out, index=False)

    print(f"OK: dataset -> {args.out}")
    print(f"EPSG UTM usado: {epsg}")
    print(f"Filas: {len(merged)} (descartadas por falta de GPS o tolerancia temporal: {len(frames)-len(merged)})")

if __name__ == "__main__":
    main()
    