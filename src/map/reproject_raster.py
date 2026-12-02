from __future__ import annotations
import argparse
from pathlib import Path

import rasterio
from rasterio.warp import calculate_default_transform, reproject, Resampling

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--dst", type=Path, required=True)
    ap.add_argument("--dst_crs", default="EPSG:32630")
    ap.add_argument("--resampling", default="bilinear", choices=["nearest", "bilinear", "cubic"])
    args = ap.parse_args()

    rs = {
        "nearest": Resampling.nearest,
        "bilinear": Resampling.bilinear,
        "cubic": Resampling.cubic,
    }[args.resampling]

    args.dst.parent.mkdir(parents=True, exist_ok=True)

    with rasterio.open(args.src) as src:
        transform, width, height = calculate_default_transform(
            src.crs, args.dst_crs, src.width, src.height, *src.bounds
        )
        profile = src.profile.copy()
        profile.update(
            crs=args.dst_crs,
            transform=transform,
            width=width,
            height=height,
            compress="deflate",
        )

        with rasterio.open(args.dst, "w", **profile) as dst:
            for i in range(1, src.count + 1):
                reproject(
                    source=rasterio.band(src, i),
                    destination=rasterio.band(dst, i),
                    src_transform=src.transform,
                    src_crs=src.crs,
                    dst_transform=transform,
                    dst_crs=args.dst_crs,
                    resampling=rs,
                )

    print(f"OK -> {args.dst}")

if __name__ == "__main__":
    main()
