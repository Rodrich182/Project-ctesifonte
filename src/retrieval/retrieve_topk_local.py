from __future__ import annotations
import argparse
from pathlib import Path
import cv2
import numpy as np
import pandas as pd
from tqdm import tqdm


def desc_edges(bgr: np.ndarray, out_hw: int = 64, crop_bottom: float = 0.12, use_clahe: bool = True) -> np.ndarray:
    h, w = bgr.shape[:2]
    y1 = max(1, int(round(h * (1.0 - crop_bottom))))
    bgr = bgr[:y1, :]

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    if use_clahe:
        gray = cv2.createCLAHE(2.0, (8, 8)).apply(gray)

    edges = cv2.Canny(gray, 60, 160)
    small = cv2.resize(edges, (out_hw, out_hw), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    v = small.reshape(-1)

    n = float(np.linalg.norm(v))
    if n > 1e-6:
        v = v / n
    return v.astype(np.float32)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", type=Path, default=Path("data/processed/dataset.csv"))
    ap.add_argument("--tiles_csv", type=Path, default=Path("data/processed/maps/icv2022/tiles.csv"))
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--radius_m", type=float, default=300.0, help="radio de búsqueda alrededor de la pose predicha")
    ap.add_argument("--out_hw", type=int, default=64)
    ap.add_argument("--only_level", type=int, default=4, help="usa solo tiles de este level_factor (0 = no filtrar)")
    ap.add_argument("--dedup_tile_id", action="store_true", help="una fila por tile_id (evita duplicados por niveles)")
    ap.add_argument("--crop_bottom", type=float, default=0.12)
    ap.add_argument("--use_clahe", action="store_true")
    ap.add_argument("--limit", type=int, default=0)

    # Inicialización del sistema (seed)
    ap.add_argument("--seed_from_gt", action="store_true", help="usa el GT del primer frame como seed (solo para tests)")
    ap.add_argument("--seed_x", type=float, default=None)
    ap.add_argument("--seed_y", type=float, default=None)

    ap.add_argument("--out", type=Path, default=Path("data/processed/retrieval/topk_candidates_local.csv"))
    args = ap.parse_args()

    df = pd.read_csv(args.dataset)
    tiles = pd.read_csv(args.tiles_csv)

    if args.limit and args.limit > 0:
        df = df.iloc[:args.limit].copy()

    # Filtrar nivel
    if args.only_level and args.only_level > 0 and "level_factor" in tiles.columns:
        tiles2 = tiles[tiles["level_factor"] == args.only_level]
        if len(tiles2) > 0:
            tiles = tiles2.copy()

    # Quitar duplicados por tile_id
    if args.dedup_tile_id and "tile_id" in tiles.columns:
        # nos quedamos con la primera fila por tile_id (misma bbox, distinto path por nivel)
        tiles = tiles.drop_duplicates("tile_id").copy()

    tiles = tiles.reset_index(drop=True)

    # Columnas robustas
    def pick(cols):
        for c in cols:
            if c in tiles.columns:
                return c
        raise RuntimeError(f"Faltan columnas {cols} en tiles.csv")

    col_path = pick(["path", "tile_path"])
    col_id   = pick(["tile_id", "id"])
    xmin_c = pick(["bbox_xmin", "xmin"])
    ymin_c = pick(["bbox_ymin", "ymin"])
    xmax_c = pick(["bbox_xmax", "xmax"])
    ymax_c = pick(["bbox_ymax", "ymax"])
    cx_c   = pick(["center_x", "x_center"])
    cy_c   = pick(["center_y", "y_center"])

    # Precomputar descriptores de tiles (solo los que queden tras filtro)
    desc_dim = args.out_hw * args.out_hw
    tile_desc = np.zeros((len(tiles), desc_dim), dtype=np.float32)
    for i, r in tqdm(enumerate(tiles.itertuples(index=False)), total=len(tiles), desc="Tiles desc"):
        img = cv2.imread(str(getattr(r, col_path)), cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError(f"No leo tile {getattr(r, col_path)}")
        tile_desc[i] = desc_edges(img, out_hw=args.out_hw, crop_bottom=0.0, use_clahe=args.use_clahe)

    # Seed inicial
    if args.seed_from_gt:
        x_pred = float(df.iloc[0]["x_utm"])
        y_pred = float(df.iloc[0]["y_utm"])
    else:
        if args.seed_x is None or args.seed_y is None:
            raise RuntimeError("Necesitas --seed_from_gt o bien --seed_x y --seed_y")
        x_pred = float(args.seed_x)
        y_pred = float(args.seed_y)

    rows = []
    last_ok = True

    for _, fr in tqdm(df.iterrows(), total=len(df), desc="Frames -> topK local"):
        fid = int(fr["frame_id"])
        fpath = str(fr["frame_path"])

        # ventana local por distancia al centro del tile
        dx = tiles[cx_c].to_numpy(dtype=np.float64) - x_pred
        dy = tiles[cy_c].to_numpy(dtype=np.float64) - y_pred
        dist = np.sqrt(dx*dx + dy*dy)
        keep = dist <= float(args.radius_m)

        idx_pool = np.where(keep)[0]
        # fallback: si el radio es demasiado pequeño, no filtra
        if len(idx_pool) == 0:
            idx_pool = np.arange(len(tiles))

        imgf = cv2.imread(fpath, cv2.IMREAD_COLOR)
        if imgf is None:
            raise RuntimeError(f"No leo frame {fpath}")
        q = desc_edges(imgf, out_hw=args.out_hw, crop_bottom=args.crop_bottom, use_clahe=args.use_clahe)

        sims = tile_desc[idx_pool] @ q
        k = min(args.k, len(idx_pool))
        top = idx_pool[np.argpartition(-sims, k-1)[:k]]
        sims_top = (tile_desc[top] @ q)
        order = np.argsort(-sims_top)
        top = top[order]
        sims_top = sims_top[order]

        for rank, (j, sim) in enumerate(zip(top, sims_top), start=1):
            tr = tiles.iloc[int(j)]
            rows.append({
                "frame_id": fid,
                "frame_path": fpath,
                "t_s": float(fr["t_s"]),
                "rank": rank,
                "sim": float(sim),
                "tile_id": int(tr[col_id]),
                "tile_path": str(tr[col_path]),
                "bbox_xmin": float(tr[xmin_c]),
                "bbox_ymin": float(tr[ymin_c]),
                "bbox_xmax": float(tr[xmax_c]),
                "bbox_ymax": float(tr[ymax_c]),
                "tile_center_x": float(tr[cx_c]),
                "tile_center_y": float(tr[cy_c]),
            })

        # Nota: x_pred/y_pred se actualizarán con la estimación de la etapa 2.
        # Por ahora no tocamos aquí (lo haremos en el localizador).

    args.out.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(args.out, index=False)
    print("OK ->", args.out, f"(frames={len(df)}, k={args.k}, rows={len(rows)})")


if __name__ == "__main__":
    main()
