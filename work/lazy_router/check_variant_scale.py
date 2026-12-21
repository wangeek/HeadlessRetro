"""Is CMDJ2's tile variant count really orders of magnitude above SWORD's?

Checks the units: SWORD's 79 `variants` are whole blocks (43 rectangular 2D
blocks, 24 write8, 12 linear), while the CMDJ2 registry contains 8x8 tiles.
This script slices SWORD's real index frames to 8x8 / 16x16 tiles and compares
like with like: counts, per-emulated-second rates, same-length first window,
and pixel area.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run_plane_diff import read_snapshots
from lr.sources import SwordReplay

ROOT = HERE.parents[1]


def uniq_tiles(idx_frames, ts):
    seen = set()
    for idx in idx_frames:
        gh, gw = idx.shape[0] // ts, idx.shape[1] // ts
        t = idx[:gh * ts, :gw * ts].reshape(gh, ts, gw, ts).transpose(0, 2, 1, 3).reshape(gh * gw, ts * ts)
        for row in t:
            seen.add(row.tobytes())
    return len(seen)


def main():
    sr = SwordReplay(ROOT / "work/rustdos_vram_stream/sword")
    sw = sr.frames(180_000_000, 405_000_000)
    cj = read_snapshots(ROOT / "work/cmdj2/plane_capture/hrc_planes.bin")
    sw_idx = [f.index for f in sw if f.index is not None]
    cj_idx = [s["idx"] for s in cj]

    out = {
        "sword": {
            "window_ms": [6010, 13500], "duration_ms": 7490, "frames": len(sw_idx),
            "variants_whole_blocks": 79,
            "variant_shapes": {"rect": 43, "write8": 24, "linear": 12},
            "rect_variant_area_px_sum": 601794,
            "mean_rect_variant_area_px": round(601794 / 43, 1),
            "unique_tiles_8x8": uniq_tiles(sw_idx, 8),
            "unique_tiles_16x16": uniq_tiles(sw_idx, 16),
        },
        "cmdj2": {
            "window_ms": [160, 57900], "duration_ms": 57740, "frames": len(cj_idx),
            "variants_tile8": 11386,
            "unique_tiles_8x8": uniq_tiles(cj_idx, 8),
            "unique_tiles_16x16": uniq_tiles(cj_idx, 16),
            "tile8_area_px_sum": 11386 * 64,
            "first_7p5s_unique_tiles_8x8": None,  # filled below using state boundaries
        },
    }
    # same-duration first window (<= 7510 ms, same 7.5 s span as SWORD)
    first = [s["idx"] for s in cj if s["ic"] / 30000.0 <= 7510]
    out["cmdj2"]["first_7p5s_states"] = len(first)
    out["cmdj2"]["first_7p5s_unique_tiles_8x8"] = uniq_tiles(first, 8)

    s = out["sword"]; c = out["cmdj2"]
    out["ratios"] = {
        "raw_whole_block_variant_vs_tile_count": round(c["variants_tile8"] / s["variants_whole_blocks"], 1),
        "same_unit_unique_8x8_raw": round(c["unique_tiles_8x8"] / s["unique_tiles_8x8"], 2),
        "same_unit_unique_16x16_raw": round(c["unique_tiles_16x16"] / s["unique_tiles_16x16"], 2),
        "duration_ratio": round(c["duration_ms"] / s["duration_ms"], 2),
        "unique_8x8_per_second_sword": round(s["unique_tiles_8x8"] / (s["duration_ms"] / 1000), 1),
        "unique_8x8_per_second_cmdj2": round(c["unique_tiles_8x8"] / (c["duration_ms"] / 1000), 1),
        "unique_16x16_per_second_sword": round(s["unique_tiles_16x16"] / (s["duration_ms"] / 1000), 1),
        "unique_16x16_per_second_cmdj2": round(c["unique_tiles_16x16"] / (c["duration_ms"] / 1000), 1),
        "unique_tile_area_ratio": round(c["tile8_area_px_sum"] / s["rect_variant_area_px_sum"], 2),
        "first_same_duration_unique_8x8_ratio": round(c["first_7p5s_unique_tiles_8x8"] / s["unique_tiles_8x8"], 2),
    }
    out["conclusion"] = (
        "The 'orders of magnitude' gap is a unit mismatch: SWORD 79 variants are whole blocks "
        "(43 rect, mean ~14k px), CMDJ2 11,386 are 8x8 tiles. On the same unit (unique 8x8 "
        "index tiles) SWORD 1,645 vs CMDJ2 11,386 for a 7.7x longer capture: per-second rates "
        "~220 vs ~197, same order. The real gap is that the CMDJ2 tile dictionary has not been "
        "merged into block-level identities yet."
    )
    path = ROOT / "work/cmdj2/planar_tile_assets/scale_check.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
