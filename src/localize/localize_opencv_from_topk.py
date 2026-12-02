from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Dict, Tuple, Optional, List

import cv2
import numpy as np
import pandas as pd
from tqdm import tqdm


def preprocess_gray(img_bgr: np.ndarray, frame_width: int, crop_bottom: float, use_clahe: bool) -> np.ndarray:
    h, w = img_bgr.shape[:2]
    if frame_width and frame_width > 0 and w != frame_width:
        s = frame_width / float(w)
        nh = max(2, int(round(h * s)))
        img_bgr = cv2.resize(img_bgr, (frame_width, nh), interpolation=cv2.INTER_AREA)

    if crop_bottom > 0:
        hh = img_bgr.shape[0]
        y1 = max(2, int(round(hh * (1.0 - crop_bottom))))
        img_bgr = img_bgr[:y1, :]

    g = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    if use_clahe:
        g = cv2.createCLAHE(2.0, (8, 8)).apply(g)
    return g


def parse_scales(s: str) -> List[float]:
    out = []
    for x in s.split(","):
        x = x.strip()
        if x:
            out.append(float(x))
    return out if out else [1.0]


def tile_pixel_to_utm(u: float, v: float, W: int, H: int, xmin: float, ymin: float, xmax: float, ymax: float) -> Tuple[float, float]:
    # north-up: u derecha xmin->xmax ; v abajo ymax->ymin
    den_w = max(1, W - 1)
    den_h = max(1, H - 1)
    x = xmin + (u / den_w) * (xmax - xmin)
    y = ymax - (v / den_h) * (ymax - ymin)
    return float(x), float(y)


def create_detector(name: str):
    name = name.lower()
    if name == "sift":
        if not hasattr(cv2, "SIFT_create"):
            raise RuntimeError("Tu OpenCV no tiene SIFT_create(). Usa --detector orb")
        det = cv2.SIFT_create()
        norm = cv2.NORM_L2
        return det, norm, "SIFT"
    if name == "orb":
        det = cv2.ORB_create(nfeatures=8000)
        norm = cv2.NORM_HAMMING
        return det, norm, "ORB"
    raise RuntimeError("detector debe ser: sift | orb")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", type=Path, default=Path("data/processed/dataset.csv"))
    ap.add_argument("--topk", type=Path, default=Path("data/processed/retrieval/topk_candidates_local.csv"))
    ap.add_argument("--out", type=Path, default=Path("data/processed/results/estimates_opencv.csv"))

    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--frame_width", type=int, default=1024)
    ap.add_argument("--crop_bottom", type=float, default=0.12)
    ap.add_argument("--use_clahe", action="store_true")

    ap.add_argument("--detector", type=str, default="sift", help="sift | orb")
    ap.add_argument("--ratio", type=float, default=0.90)          # Lowe ratio
    ap.add_argument("--ransac", type=float, default=10.0)         # px
    ap.add_argument("--min_good", type=int, default=15)
    ap.add_argument("--min_inliers", type=int, default=10)
    ap.add_argument("--min_inlier_ratio", type=float, default=0.08)

    ap.add_argument("--tile_scales", type=str, default="0.5,0.65,0.8,1.0,1.25,1.5")
    ap.add_argument("--dedup_tile_id", action="store_true")

    ap.add_argument("--debug_frame_id", type=int, default=-1)
    ap.add_argument("--debug_out", type=Path, default=Path("data/processed/debug"))

    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.debug_out.mkdir(parents=True, exist_ok=True)

    ds = pd.read_csv(args.dataset)
    topk = pd.read_csv(args.topk)

    for c in ["frame_id", "frame_path", "t_s", "x_utm", "y_utm"]:
        if c not in ds.columns:
            raise RuntimeError(f"dataset.csv no tiene '{c}'")

    for c in ["frame_id", "rank", "tile_path", "bbox_xmin", "bbox_ymin", "bbox_xmax", "bbox_ymax"]:
        if c not in topk.columns:
            raise RuntimeError(f"topk_candidates*.csv no tiene '{c}'")

    if args.limit and args.limit > 0:
        ds = ds.iloc[: args.limit].copy()

    det, norm, det_name = create_detector(args.detector)
    matcher = cv2.BFMatcher(norm, crossCheck=False)
    tile_scales = parse_scales(args.tile_scales)

    # cache por (tile_path, width_px) -> (W0,H0,Wg,Hg,kps,des,img_tile)
    cache: Dict[Tuple[str, int], Tuple[int, int, int, int, list, Optional[np.ndarray], np.ndarray]] = {}

    def tile_feats(tile_path: str, width_px: int):
        key = (tile_path, int(width_px))
        if key in cache:
            return cache[key]

        img_tile = cv2.imread(tile_path, cv2.IMREAD_COLOR)
        if img_tile is None:
            return None

        H0, W0 = img_tile.shape[:2]
        g = preprocess_gray(img_tile, frame_width=width_px, crop_bottom=0.0, use_clahe=args.use_clahe)
        kps, des = det.detectAndCompute(g, None)
        Hg, Wg = g.shape[:2]

        cache[key] = (W0, H0, Wg, Hg, kps, des, img_tile)
        return cache[key]

    out_rows = []
    success = 0

    for _, fr in tqdm(ds.iterrows(), total=len(ds), desc=f"Etapa2 OpenCV {det_name}+H"):
        fid = int(fr["frame_id"])
        fpath = Path(fr["frame_path"])
        debug_this = (args.debug_frame_id == fid)

        img = cv2.imread(str(fpath), cv2.IMREAD_COLOR)
        if img is None:
            out_rows.append({**fr.to_dict(), "status": "NO_IMAGE"})
            continue

        gq = preprocess_gray(img, frame_width=args.frame_width, crop_bottom=args.crop_bottom, use_clahe=args.use_clahe)
        kq, dq = det.detectAndCompute(gq, None)
        if dq is None or kq is None or len(kq) < 40:
            out_rows.append({**fr.to_dict(), "status": "NO_KP"})
            continue

        cand = topk[topk["frame_id"].astype(int) == fid].copy()
        if cand.empty:
            out_rows.append({**fr.to_dict(), "status": "NO_CAND"})
            continue

        cand = cand.sort_values("rank").head(args.k)
        if args.dedup_tile_id and "tile_id" in cand.columns:
            cand = cand.drop_duplicates("tile_id", keep="first")

        best = None
        best_vis = None
        best_fail = {"good": 0, "inliers": 0, "tile_path": "", "rank": -1, "scale": 1.0}
        best_fail_vis = None

        t0 = time.perf_counter()

        for _, c in cand.iterrows():
            tp = str(c["tile_path"])
            xmin = float(c["bbox_xmin"]); ymin = float(c["bbox_ymin"])
            xmax = float(c["bbox_xmax"]); ymax = float(c["bbox_ymax"])
            sim = float(c["sim"]) if "sim" in c and pd.notna(c["sim"]) else 0.0
            rank = int(c["rank"])

            for s in tile_scales:
                tile_w = max(256, int(round(args.frame_width * float(s))))
                tf = tile_feats(tp, tile_w)
                if tf is None:
                    continue
                W0, H0, Wg, Hg, kt, dt, img_tile = tf
                if dt is None or kt is None or len(kt) < 40:
                    continue

                knn = matcher.knnMatch(dq, dt, k=2)
                good = []
                for m, n in knn:
                    if m.distance < args.ratio * n.distance:
                        good.append(m)

                if debug_this and len(good) > best_fail["good"]:
                    best_fail.update({"good": len(good), "tile_path": tp, "rank": rank, "scale": float(s)})
                    best_fail_vis = cv2.drawMatches(
                        cv2.cvtColor(gq, cv2.COLOR_GRAY2BGR), kq,
                        img_tile, kt,
                        good[:120], None,
                        flags=cv2.DrawMatchesFlags_NOT_DRAW_SINGLE_POINTS
                    )

                if len(good) < args.min_good:
                    continue

                src = np.float32([kq[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
                dst = np.float32([kt[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)

                Hm, inl = cv2.findHomography(src, dst, cv2.RANSAC, args.ransac, maxIters=5000, confidence=0.99)
                if Hm is None or inl is None:
                    continue

                inl_mask = inl.ravel().astype(bool)
                inliers = int(inl_mask.sum())
                inlier_ratio = inliers / max(1, len(good))

                if debug_this and inliers > best_fail["inliers"]:
                    best_fail.update({"inliers": inliers, "tile_path": tp, "rank": rank, "scale": float(s)})
                    inlier_matches = [m for m, ok in zip(good, inl_mask) if ok]
                    best_fail_vis = cv2.drawMatches(
                        cv2.cvtColor(gq, cv2.COLOR_GRAY2BGR), kq,
                        img_tile, kt,
                        inlier_matches[:120], None,
                        flags=cv2.DrawMatchesFlags_NOT_DRAW_SINGLE_POINTS
                    )

                if inliers < args.min_inliers or inlier_ratio < args.min_inlier_ratio:
                    continue

                cx, cy = gq.shape[1] / 2.0, gq.shape[0] / 2.0
                p = Hm @ np.array([cx, cy, 1.0], dtype=np.float64)
                if abs(p[2]) < 1e-9:
                    continue
                u = float(p[0] / p[2])
                v = float(p[1] / p[2])

                # coords en imagen reescalada (Wg,Hg) -> pixel original (W0,H0)
                u0 = u * (W0 / max(1, Wg))
                v0 = v * (H0 / max(1, Hg))
                x_est, y_est = tile_pixel_to_utm(u0, v0, W0, H0, xmin, ymin, xmax, ymax)

                score = float(inliers) + 10.0 * sim
                if best is None or score > best["score"]:
                    best = {
                        "score": score, "rank": rank, "tile_path": tp, "tile_scale": float(s),
                        "good": int(len(good)), "inliers": inliers,
                        "x_est": x_est, "y_est": y_est
                    }
                    if debug_this:
                        inlier_matches = [m for m, ok in zip(good, inl_mask) if ok]
                        best_vis = cv2.drawMatches(
                            cv2.cvtColor(gq, cv2.COLOR_GRAY2BGR), kq,
                            img_tile, kt,
                            inlier_matches[:120], None,
                            flags=cv2.DrawMatchesFlags_NOT_DRAW_SINGLE_POINTS
                        )

        dt_ms = (time.perf_counter() - t0) * 1000.0

        if debug_this:
            # Guarda siempre algo (aunque sea fail)
            if best_vis is not None:
                cv2.imwrite(str(args.debug_out / f"frame_{fid:06d}_BEST_inliers.jpg"), best_vis)
            if best_fail_vis is not None:
                cv2.imwrite(str(args.debug_out / f"frame_{fid:06d}_FAIL_best.jpg"), best_fail_vis)

        if best is None:
            out_rows.append({**fr.to_dict(), "status": "FAIL", "time_ms": dt_ms})
        else:
            success += 1
            dx = float(best["x_est"]) - float(fr["x_utm"])
            dy = float(best["y_est"]) - float(fr["y_utm"])
            err = float((dx * dx + dy * dy) ** 0.5)

            out_rows.append({
                **fr.to_dict(),
                "status": "OK",
                "time_ms": dt_ms,
                "picked_rank": best["rank"],
                "picked_tile_path": best["tile_path"],
                "picked_tile_scale": best["tile_scale"],
                "good_matches": best["good"],
                "inliers": best["inliers"],
                "x_est": best["x_est"],
                "y_est": best["y_est"],
                "err_m": err,
            })

    pd.DataFrame(out_rows).to_csv(args.out, index=False)
    print("OK ->", args.out)
    print("Success:", success, "/", len(ds))


if __name__ == "__main__":
    main()  