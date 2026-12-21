"""Lightweight generic path: display-frame tile hashing + dirty-tile stats.

The idea: forget EGA/VGA memory semantics for a moment and treat the display
frame as a stream of fixed-grid tiles.  Hash each 8x8 (or 16x16) tile's RGB
content; identical tiles map to one content-addressed entry no matter where or
when they appear.  That gives a reusable HD cache key without knowing anything
about planar planes, EGA latches or the game.

Outputs out/cmdj2_gameplay/tile_index.json:
    - unique tile count / cache hit rate, with and without blank tiles
    - payload bytes if every unique tile were cached as raw RGB
    - frame-to-frame dirty tile / dirty pixel / bbox stats
    - the same for the gameplay window (ms >= 42610, after the opening dialogue)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from lr.sources import read_binlog

ROOT = HERE.parents[1]
CAP = ROOT / "work/cmdj2/gameplay_capture/hrc_frames.bin"
OUT = HERE / "out/cmdj2_gameplay"
GAMEPLAY_MS = 42610
SIZES = (8, 16)


def tile_hashes(rgb: np.ndarray, ts: int):
    """FNV-1a 64-bit hash per tile (grid cropped to multiples of ts)."""
    gh, gw = rgb.shape[0] // ts, rgb.shape[1] // ts
    t = rgb[:gh * ts, :gw * ts].reshape(gh, ts, gw, ts, 3).transpose(0, 2, 1, 3, 4).reshape(
        gh * gw, ts * ts * 3)
    h = np.full(len(t), 0xCBF29CE484222325, dtype=np.uint64)
    prime = np.uint64(1099511628211)
    for i in range(t.shape[1]):
        h ^= t[:, i].astype(np.uint64)
        h *= prime
    blank = (t == t[:, :1]).all(axis=1)
    return h, blank, gh, gw


def tile_stats(frames, ts: int) -> dict:
    hashes = []
    blanks = []
    for f in frames:
        h, b, gh, gw = tile_hashes(f.rgb, ts)
        hashes.append(h)
        blanks.append(b)
    H = np.concatenate(hashes)
    B = np.concatenate(blanks)
    u_all = np.unique(H)
    u_nb, c_nb = np.unique(H[~B], return_counts=True)
    n_nb = int((~B).sum())
    payload = int(ts * ts * 3)
    return {
        "tile_size": ts,
        "grid": [gh, gw],
        "instances": int(len(H)),
        "blank_instances": int(B.sum()),
        "nonblank_instances": n_nb,
        "unique_all": int(len(u_all)),
        "unique_nonblank": int(len(u_nb)),
        "cache_hit_rate_all": round(1.0 - len(u_all) / len(H), 4),
        "cache_hit_rate_nonblank": round(1.0 - len(u_nb) / n_nb, 4),
        "singletons_nonblank": int((c_nb == 1).sum()),
        "reused_nonblank_tiles": int((c_nb >= 2).sum()),
        "top_occurrences_nonblank": [int(x) for x in np.sort(c_nb)[-5:][::-1]],
        "unique_payload_bytes_nonblank": int(len(u_nb) * payload),
        "stream_payload_bytes_nonblank": int(n_nb * payload),
        "payload_reuse_factor": round(n_nb / len(u_nb), 2),
    }


def dirty_stats(frames, ts: int) -> dict:
    pairs = 0
    px_fracs = []
    tile_fracs = []
    tile_bbox_area = []
    px_bbox_area = []
    for a, b in zip(frames[:-1], frames[1:]):
        d = np.any(a.rgb != b.rgb, axis=2)
        if not d.any():
            continue
        pairs += 1
        H, W = d.shape
        px_fracs.append(float(d.mean()))
        la, _b, gh, gw = tile_hashes(a.rgb, ts)
        lb, _b2, _gh, _gw = tile_hashes(b.rgb, ts)
        td = (la != lb).reshape(gh, gw)
        tile_fracs.append(float(td.mean()))
        ys, xs = np.where(td)
        tile_bbox_area.append(float((ys.max() - ys.min() + 1) * (xs.max() - xs.min() + 1)) / (gh * gw))
        ys, xs = np.where(d)
        px_bbox_area.append(float((ys.max() - ys.min() + 1) * (xs.max() - xs.min() + 1)) / (H * W))
    if not pairs:
        return {"pairs": 0}
    return {
        "pairs": pairs,
        "mean_changed_pixel_fraction": round(float(np.mean(px_fracs)), 4),
        "mean_changed_tile_fraction": round(float(np.mean(tile_fracs)), 4),
        "mean_tile_bbox_fraction": round(float(np.mean(tile_bbox_area)), 4),
        "mean_pixel_bbox_fraction": round(float(np.mean(px_bbox_area)), 4),
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    allf = read_binlog(CAP)
    native = [f for f in allf if f.rgb.shape[:2] == (200, 320)]
    gameplay = [f for f in native if f.ms >= GAMEPLAY_MS]
    res = {"source": str(CAP.relative_to(ROOT)), "native_frames": len(native),
           "gameplay_frames": len(gameplay), "gameplay_ms_from": GAMEPLAY_MS, "tile_sizes": {}}
    for ts in SIZES:
        key = str(ts)
        res["tile_sizes"][key] = {
            "all": tile_stats(native, ts),
            "gameplay_window": tile_stats(gameplay, ts),
            "dirty_all": dirty_stats(native, ts),
            "dirty_gameplay": dirty_stats(gameplay, ts),
        }
    (OUT / "tile_index.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2)[:6000])


if __name__ == "__main__":
    main()
