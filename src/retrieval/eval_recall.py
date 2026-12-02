from __future__ import annotations
import pandas as pd

def pick_col(df, options):
    for c in options:
        if c in df.columns:
            return c
    raise RuntimeError(f"Falta columna. Probé: {options}. Tengo: {list(df.columns)}")

df = pd.read_csv("data/processed/dataset.csv").head(20)
tiles = pd.read_csv("data/processed/maps/icv2022/tiles.csv")
topk = pd.read_csv("data/processed/retrieval/topk_candidates_local.csv")

# columnas robustas
txmin = pick_col(tiles, ["bbox_xmin","xmin"])
tymin = pick_col(tiles, ["bbox_ymin","ymin"])
txmax = pick_col(tiles, ["bbox_xmax","xmax"])
tymax = pick_col(tiles, ["bbox_ymax","ymax"])
tidc  = pick_col(tiles, ["tile_id","id"])

k = 10
hits = 0

for _, r in df.iterrows():
    fid = int(r["frame_id"])
    x = float(r["x_utm"]); y = float(r["y_utm"])
    t = tiles[(tiles[txmin] <= x) & (tiles[txmax] >= x) & (tiles[tymin] <= y) & (tiles[tymax] >= y)]
    gt_tid = None if len(t)==0 else int(t.iloc[0][tidc])

    cand = topk[topk["frame_id"]==fid].head(k)
    cand_ids = list(cand["tile_id"]) if "tile_id" in cand.columns else []
    hit = (gt_tid in set(cand_ids)) if gt_tid is not None and cand_ids else False
    hits += int(hit)
    print(fid, "gt_tile", gt_tid, "hit@10", hit, "top5", cand_ids[:5])

print(f"\nRecall@{k}: {hits}/{len(df)} = {100*hits/len(df):.1f}%")
