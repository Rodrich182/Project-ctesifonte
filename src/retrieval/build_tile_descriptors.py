from __future__ import annotations
import argparse
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
from tqdm import tqdm


def image_descriptor(img_bgr: np.ndarray, out_hw: int = 32) -> np.ndarray:
    """Descriptor global simple (baseline): gray -> resize -> z-score -> L2."""
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (out_hw, out_hw), interpolation=cv2.INTER_AREA).astype(np.float32)

    v = small.reshape(-1)
    v = v - float(v.mean())
    s = float(v.std())
    if s > 1e-6:
        v = v / s

    n = float(np.linalg.norm(v))
    if n > 1e-6:
        v = v / n
    return v.astype(np.float32)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tiles_csv", type=Path, default=Path("data/processed/maps/icv2022/tiles.csv"))
    ap.add_argument("--out_dir", type=Path, default=Path("data/processed/maps/icv2022"))
    ap.add_argument("--out_hw", type=int, default=32)
    args = ap.parse_args()

    df = pd.read_csv(args.tiles_csv)
    if "path" not in df.columns:
        raise RuntimeError("tiles.csv debe tener columna 'path' (ruta al jpg del tile).")

    desc_dim = args.out_hw * args.out_hw
    desc = np.zeros((len(df), desc_dim), dtype=np.float32)

    for i, row in tqdm(df.iterrows(), total=len(df), desc="Tiles -> desc"):
        p = Path(row["path"])
        img = cv2.imread(str(p), cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError(f"No se puede leer tile: {p}")
        desc[i] = image_descriptor(img, out_hw=args.out_hw)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    out_npy = args.out_dir / f"tile_desc_{args.out_hw}x{args.out_hw}.npy"
    out_meta = args.out_dir / "tile_desc_meta.csv"

    np.save(out_npy, desc)
    df.to_csv(out_meta, index=False)

    print("OK desc:", out_npy, desc.shape)
    print("OK meta:", out_meta, f"(rows={len(df)})")


if __name__ == "__main__":
    main()
