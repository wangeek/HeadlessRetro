#!/usr/bin/env python3
"""Optional YOLO feasibility probe (run on the GPU server with ultralytics + torch).

Usage: python yolo_probe.py <model.pt> <image> [--imgsz 640] [--conf 0.05]
Downloads weights separately (HF mirror: Ultralytics/YOLO11). Reports boxes and (for -seg) mask areas.
This is a lab script, not production code.
"""
from __future__ import annotations

import argparse
import time

from ultralytics import YOLO


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("image")
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--conf", type=float, default=0.05)
    ap.add_argument("--device", default="0")
    args = ap.parse_args()
    model = YOLO(args.model)
    t = time.time()
    r = model.predict(args.image, imgsz=args.imgsz, conf=args.conf, verbose=False, device=args.device)[0]
    print("predict_seconds", round(time.time() - t, 3), "boxes", 0 if r.boxes is None else len(r.boxes))
    names = r.names
    for i in range(0 if r.boxes is None else len(r.boxes)):
        cls = names[int(r.boxes.cls[i])]
        area = ""
        if r.masks is not None and r.masks.data is not None:
            area = " mask_area=%d" % int((r.masks.data[i].cpu().numpy() > 0.5).sum())
        print(i, cls, round(float(r.boxes.conf[i]), 3), [round(float(v), 1) for v in r.boxes.xyxy[i]], area)


if __name__ == "__main__":
    main()
