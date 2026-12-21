"""Feature probe: does the physical layer separate dithered texture from structure?

Prints per-class statistics of lap_norm / e1 / e3 / noise_ratio on the three
games, using the crude colour proxies that already exist in the repo
(evaluation only - the router never reads them).
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from lr import features as F
from lr.sources import SwordReplay, read_binlog

ROOT = HERE.parents[1]
WS = 16


def sword_proxy(rgba_rgb):
    r, g, b = [rgba_rgb[..., i].astype(int) for i in range(3)]
    return (r > 105) & (r > g * 1.22) & (g > b * 1.05) & (b < 145) & (r - b > 55)


def cmdj2_proxy(rgb):
    r, g, b = [rgb[..., i].astype(int) for i in range(3)]
    return (r > g) & (g > b) & (r > 70) & (g > 50) & (r - b > 20)


def stats(name, frames, proxy_fn):
    grids = [F.frame_features(f.rgb, WS) for f in frames]
    med = {k: np.median(np.stack([g[k] for g in grids]), axis=0) for k in grids[0]}
    if proxy_fn is None:
        print(f"\n== {name}: {len(frames)} frames, grid {med['lap_norm'].shape}")
        for k in ("lap_norm", "lumvar", "ncolors", "e1", "e3"):
            v = med[k].ravel()
            print(f"   {k:9s} p10 {np.percentile(v,10):9.3f} p50 {np.percentile(v,50):9.3f} "
                  f"p90 {np.percentile(v,90):9.3f}")
        nr = med["e1"] / (med["e3"] + 1e-6)
        v = nr.ravel()
        print(f"   {'e1/e3':9s} p10 {np.percentile(v,10):9.3f} p50 {np.percentile(v,50):9.3f} "
              f"p90 {np.percentile(v,90):9.3f}")
        return med
    lab = F.cell_mean(proxy_fn(frames[-1].rgb).astype(np.float64), WS)
    print(f"\n== {name}: {len(frames)} frames, grid {med['lap_norm'].shape}, "
          f"ground cells {int((lab>=.9).sum())} structure cells {int((lab<=.1).sum())}")
    for cls, sel in (("ground", lab >= .9), ("struct", lab <= .1)):
        if not sel.any():
            continue
        row = []
        for k in ("lap_norm", "lumvar", "ncolors", "e1", "e3"):
            v = med[k][sel]
            row.append(f"{k} {np.median(v):8.3f}")
        nr = med["e1"][sel] / (med["e3"][sel] + 1e-6)
        row.append(f"e1/e3 {np.median(nr):8.3f}")
        print(f"   {cls:6s} n={int(sel.sum()):4d}  " + "  ".join(row))


def main():
    sr = SwordReplay(ROOT / "work/rustdos_vram_stream/sword")
    sword = sr.frames(180_000_000, 405_000_000, max_frames=40, step=1)
    stats("SWORD town (native replay)", sword, sword_proxy)

    cmdj2 = read_binlog(ROOT / "work/cmdj2/lazy_capture/hrc_frames.bin")
    cmdj2 = [f for f in cmdj2 if f.rgb.shape[:2] == (200, 320)]
    stats("CMDJ2 (display frames, 320x200 native)", cmdj2, cmdj2_proxy)

    richw = read_binlog(ROOT / "work/richw/ega_capture/richw_frames.bin")
    ega = [f for f in richw if f.rgb.shape[0] == 350]
    stats("RICHW EGA title (no proxy)", ega, None)


if __name__ == "__main__":
    main()
