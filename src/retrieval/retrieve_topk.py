from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
from tqdm import tqdm


def preprocess_gray(img_bgr: np.ndarray, crop_bottom: float = 0.0, use_clahe: bool = False) -> np.ndarray:
    h, w = img_bgr.shape[:2]
    if crop_bottom > 0:
        y1 = max(1, int(round(h * (1.0 - crop_bottom))))
        img_bgr = img_bgr[:y1, :]
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    if use_clahe:
        gray = cv2.createCLAHE(2.0, (8, 8)).apply(gray)
    return gray


def center_crop(img: np.ndarray, scale: float) -> np.ndarray:
    if scale >= 0.999:
        return img
    h, w = img.shape[:2]
    nh, nw = int(h * scale), int(w * scale)
    nh = max(2, nh)
    nw = max(2, nw)
    y0 = (h - nh) // 2
    x0 = (w - nw) // 2
    return img[y0 : y0 + nh, x0 : x0 + nw]


def image_descriptor(img_bgr: np.ndarray, out_hw: int = 32, crop_bottom: float = 0.0, use_clahe: bool = False) -> np.ndarray:
    """Descriptor global simple: gray -> (crop/clahe) -> resize -> z-score -> L2."""
    gray = preprocess_gray(img_bgr, crop_bottom=crop_bottom, use_clahe=use_clahe)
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


def parse_scales(s: str) -> list[float]:
    if not s:
        return [1.0]
    out = []
    for x in s.split(","):
        x = x.strip()
        if not x:
            continue
        out.append(float(x))
    return out if out else [1.0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", type=Path, default=Path("data/processed/dataset.csv"))
    ap.add_argument("--tiles_meta", type=Path, default=Path("data/processed/maps/icv2022/tile_desc_meta.csv"))
    ap.add_argument("--tiles_desc", type=Path, default=Path("data/processed/maps/icv2022/tile_desc_32x32.npy"))

    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--limit", type=int, default=0, help="si >0, procesa solo los primeros N frames")
    ap.add_argument("--out_hw", type=int, default=32)

    ap.add_argument("--out", type=Path, default=Path("data/processed/retrieval/topk_candidates_local.csv"))

    # Robustez (recomendado)
    ap.add_argument("--use_rotations", action="store_true", help="evalúa 0/90/180/270 y usa el máximo")
    ap.add_argument("--scales", type=str, default="1.0,0.85", help="escalas centro-crop separadas por coma")
    ap.add_argument("--crop_bottom", type=float, default=0.12)
    ap.add_argument("--use_clahe", action="store_true")

    # Control tiles
    ap.add_argument("--only_level", type=int, default=0, help="0=no filtrar, si no filtra level_factor")
    ap.add_argument("--dedup_tile_id", action="store_true", help="evita duplicados por tile_id")

    args = ap.parse_args()

    df_frames = pd.read_csv(args.dataset)
    df_tiles = pd.read_csv(args.tiles_meta)
    tile_desc = np.load(args.tiles_desc).astype(np.float32)  # (Ntiles, D)

    if len(df_tiles) != tile_desc.shape[0]:
        raise RuntimeError("tile_desc y tile_desc_meta no tienen el mismo nº de filas.")

    # Filtrar nivel si aplica
    if args.only_level and args.only_level > 0 and "level_factor" in df_tiles.columns:
        mask = (df_tiles["level_factor"].astype(int) == int(args.only_level)).to_numpy()
        if mask.any():
            df_tiles = df_tiles.loc[mask].copy()
            tile_desc = tile_desc[mask]
        df_tiles = df_tiles.reset_index(drop=True)

    # Dedup tile_id si aplica
    if args.dedup_tile_id and "tile_id" in df_tiles.columns:
        keep_idx = df_tiles.drop_duplicates("tile_id", keep="first").index.to_numpy()
        df_tiles = df_tiles.iloc[keep_idx].copy().reset_index(drop=True)
        tile_desc = tile_desc[keep_idx]

    if args.limit and args.limit > 0:
        df_frames = df_frames.iloc[: args.limit].copy()

    args.out.parent.mkdir(parents=True, exist_ok=True)

    scales = parse_scales(args.scales)
    if 1.0 not in scales:
        scales = [1.0] + scales

    rows = []
    N = tile_desc.shape[0]
    if N == 0:
        raise RuntimeError("No hay tiles tras aplicar filtros.")

    for _, fr in tqdm(df_frames.iterrows(), total=len(df_frames), desc="Frames -> topK"):
        fpath = Path(fr["frame_path"])
        img = cv2.imread(str(fpath), cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError(f"No se puede leer frame: {fpath}")

        variants: list[np.ndarray] = []
        if args.use_rotations:
            variants = [
                img,
                cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE),
                cv2.rotate(img, cv2.ROTATE_180),
                cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE),
            ]
        else:
            variants = [img]

        qs = []
        for v in variants:
            for s in scales:
                vc = center_crop(v, s)
                qs.append(image_descriptor(vc, out_hw=args.out_hw, crop_bottom=args.crop_bottom, use_clahe=args.use_clahe))

        # Similaridad: máximo entre rotaciones/escalas
        sims_all = np.stack([tile_desc @ q for q in qs], axis=0)  # (R, Ntiles)
        sims = sims_all.max(axis=0)  # (Ntiles,)

        k = min(int(args.k), int(N))
        idx = np.argpartition(-sims, k - 1)[:k]
        idx = idx[np.argsort(-sims[idx])]

        for rank, j in enumerate(idx, start=1):
            tr = df_tiles.iloc[int(j)]
            rows.append(
                {
                    "frame_id": int(fr["frame_id"]),
                    "frame_path": fr["frame_path"],
                    "t_s": float(fr["t_s"]),
                    "rank": int(rank),
                    "sim": float(sims[int(j)]),
                    "level_factor": int(tr["level_factor"]) if "level_factor" in tr else "",
                    "tile_id": int(tr["tile_id"]) if "tile_id" in tr else int(j),
                    "tile_path": tr["path"] if "path" in tr else tr.get("tile_path", ""),
                    "bbox_xmin": float(tr["bbox_xmin"]) if "bbox_xmin" in tr else float(tr["xmin"]),
                    "bbox_ymin": float(tr["bbox_ymin"]) if "bbox_ymin" in tr else float(tr["ymin"]),
                    "bbox_xmax": float(tr["bbox_xmax"]) if "bbox_xmax" in tr else float(tr["xmax"]),
                    "bbox_ymax": float(tr["bbox_ymax"]) if "bbox_ymax" in tr else float(tr["ymax"]),
                    "tile_center_x": float(tr["center_x"]) if "center_x" in tr else float(tr["x_center"]),
                    "tile_center_y": float(tr["center_y"]) if "center_y" in tr else float(tr["y_center"]),
                }
            )

    pd.DataFrame(rows).to_csv(args.out, index=False)
    print("OK ->", args.out, f"(frames={len(df_frames)}, k={args.k}, rows={len(rows)})")


if __name__ == "__main__":
    main()