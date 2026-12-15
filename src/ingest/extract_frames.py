from __future__ import annotations
import csv
import argparse
from pathlib import Path
import cv2
from tqdm import tqdm

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True, type=Path)
    ap.add_argument("--out_dir", default=Path("data/frames"), type=Path)
    ap.add_argument("--out_csv", default=Path("data/processed/frames.csv"), type=Path)
    ap.add_argument("--t0", type=float, default=50.0)     # 00:00:50
    ap.add_argument("--t1", type=float, default=497.0)    # 00:08:17
    ap.add_argument("--fps", type=float, default=2.0)     # muestreo
    ap.add_argument("--jpeg_q", type=int, default=95)
    args = ap.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True) 
    args.out_csv.parent.mkdir(parents=True, exist_ok=True)

    cap = cv2.VideoCapture(str(args.video))
    if not cap.isOpened():
        raise RuntimeError(f"No se puede abrir el vídeo: {args.video}")

    video_fps = cap.get(cv2.CAP_PROP_FPS) or 0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

    step = 1.0 / args.fps   # how many seconds a fotogram is saved
    next_t = args.t0        # The next instant(in seconds) in which the  frame is saved
    frame_idx = 0           # read fotogram counter
    saved = 0       # saved fotogram counter
    rows = []               # list of tuples (frame_id, frame_path, t_s)

    pbar = tqdm(total=total_frames if total_frames > 0 else None, desc="Leyendo video")
    while True:
        ok, frame = cap.read()
        if not ok:
            break

        t_s = (cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0) / 1000.0 # current time in seconds
        frame_idx += 1
        pbar.update(1)

        if t_s < args.t0:
            continue
        if t_s > args.t1:
            break

        if t_s + 1e-6 >= next_t:    # saves the frame if the current time is greater than or equal to the next instant
            name = f"frame_{saved:06d}.jpg"
            out_path = args.out_dir / name
            cv2.imwrite(str(out_path), frame, [cv2.IMWRITE_JPEG_QUALITY, args.jpeg_q])
            rows.append((saved, f"{out_path.as_posix()}", t_s))
            saved += 1
            next_t += step

    pbar.close()
    cap.release()

    with args.out_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["frame_id", "frame_path", "t_s"])
        w.writerows(rows)

    print(f"OK: {saved} frames guardados -> {args.out_dir}")
    print(f"frames.csv -> {args.out_csv}")
    print(f"(video_fps={video_fps:.2f}, total_frames={total_frames})")

if __name__ == "__main__":
    main()
