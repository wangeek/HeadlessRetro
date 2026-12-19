#!/usr/bin/env python3
"""Read-only frame-difference statistics for offline HD strategy planning.

Usage: python analyze_frames.py <captures_dir> [--threshold 0]
Prints distinct frames, identical transitions, changed-pixel fraction quantiles,
and naive +/-8 px integer-translation match (scroll evidence, not a detector).
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from PIL import Image


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir", type=Path)
    ap.add_argument("--threshold", type=int, default=0,
                    help="changed if max-channel abs diff > threshold (0 works for palette-8 deltas)")
    ap.add_argument("--shift", type=int, default=8)
    args = ap.parse_args()
    files = sorted(args.dir.glob("frame_*.png")) or sorted(args.dir.glob("*.png"))
    if not files:
        raise SystemExit(f"no PNG frames in {args.dir}")
    arrs = [np.asarray(Image.open(p).convert("RGB"), dtype=np.int16) for p in files]
    h = {a.tobytes() for a in arrs}
    changed = []
    for i in range(1, len(arrs)):
        d = np.abs(arrs[i] - arrs[i - 1]).max(axis=2) > args.threshold
        if d.any():
            changed.append((i, float(d.mean()), int(d.sum())))
    print("frames", len(files), "distinct", len(h))
    print("identical transitions", len(files) - 1 - len(changed), "changed", len(changed))
    if changed:
        fr = np.array([c[1] for c in changed])
        for q in (0, 25, 50, 75, 90, 100):
            print(f"changed_fraction p{q}", round(float(np.percentile(fr, q)), 4))
        for i, f, n in sorted(changed, key=lambda c: c[1])[:3]:
            d = np.abs(arrs[i] - arrs[i - 1]).max(axis=2) > args.threshold
            ys, xs = np.nonzero(d)
            print("small-change", i, round(f, 4), "bbox", int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))
        # naive global-translation check on first few changed transitions
        for i, f, _ in changed[:5]:
            a, b = arrs[i], arrs[i - 1]
            best = (0.0, 0, 0)
            for dy in range(-args.shift, args.shift + 1):
                for dx in range(-args.shift, args.shift + 1):
                    if dx == 0 and dy == 0:
                        continue
                    ya0, ya1 = max(0, dy), min(a.shape[0], a.shape[0] + dy)
                    yb0, yb1 = ya0 - dy, ya1 - dy
                    xa0, xa1 = max(0, dx), min(a.shape[1], a.shape[1] + dx)
                    xb0, xb1 = xa0 - dx, xa1 - dx
                    aa, bb = a[ya0:ya1, xa0:xa1], b[yb0:yb1, xb0:xb1]
                    m = float((np.abs(aa - bb).max(axis=2) <= args.threshold).mean())
                    if m > best[0]:
                        best = (m, dx, dy)
            print("shift-probe", i, "best_match", round(best[0], 3), "dxdy", best[1:])


if __name__ == "__main__":
    main()
