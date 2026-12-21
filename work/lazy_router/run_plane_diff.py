"""Verify HRC_PLANE_BINLOG snapshots and measure adjacent-frame plane diffs.

The CMDJ2 capture has HRC_FRAME_BINLOG (display RGBA) and HRC_PLANE_BINLOG
(4 x 64 KiB VRAM planes + latched display registers + DAC palette) written on
the same display-present tick with the same throttle.  This script:

  1. reconstructs the native 320x200 palette-index image from each plane
     snapshot and compares it with the recorded display frame;
  2. measures adjacent-snapshot diffs: changed bytes per plane, changed
     native pixels, changed 8x8 / 16x16 blocks, start-address (page flip) and
     palette changes.

Output: out/cmdj2_gameplay/plane_diff.json
"""
from __future__ import annotations

import hashlib
import json
import struct
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

ROOT = HERE.parents[1]
CAP = ROOT / "work/cmdj2/plane_capture"
PLANES = CAP / "hrc_planes.bin"
FRAMES = CAP / "hrc_frames.bin"
OUT = HERE / "out/cmdj2_gameplay"
HEADER = struct.Struct("<QIIIIIIHHBBBBI")   # 44 bytes
PAL = 768
GAMEPLAY_MS = 42610


def read_snapshots(path: Path):
    b = path.read_bytes()
    pos = 0
    out = []
    while pos < len(b):
        (ic, cw, ch, sw, sh, start, mask, stride, split, pan, split_pan,
         dac_mask, dac8, psz) = HEADER.unpack_from(b, pos)
        pos += HEADER.size
        pal = np.frombuffer(b, dtype=np.uint8, count=PAL, offset=pos).reshape(256, 3).copy()
        pos += PAL
        vram = np.frombuffer(b, dtype=np.uint8, count=psz * 4, offset=pos).reshape(4, psz).copy()
        pos += psz * 4
        # Reconstruct the 256-colour planar index image exactly as
        # render_graphics_mode() in video/mod.rs does.
        ys = np.arange(sh)[:, None]
        xs = np.arange(sw)[None, :]
        row = np.where(ys < split, start + ys * stride, (ys - split) * stride)
        p = np.where(ys < split, pan, split_pan)
        px = xs + p
        idx = vram[px & 3, (row + (px >> 2)) & mask].astype(np.uint8)
        rgb = pal[idx.astype(np.int32) & dac_mask]
        if not dac8:
            rgb = np.minimum(255, rgb.astype(np.int32) << 2).astype(np.uint8)
        out.append({"ic": int(ic), "cw": cw, "ch": ch, "sw": sw, "sh": sh,
                    "start": int(start), "mask": int(mask), "stride": int(stride),
                    "split": int(split), "pan": int(pan), "split_pan": int(split_pan),
                    "dac_mask": int(dac_mask), "dac8": int(dac8), "psz": int(psz),
                    "pal": pal, "vram": vram, "idx": idx, "rgb": rgb})
    return out


def read_frames(path: Path):
    """Native RGB frames from HRC_FRAME_BINLOG, keyed by icount."""
    b = path.read_bytes()
    pos = 0
    out = {}
    while pos < len(b):
        ic, w, h, n = struct.unpack_from("<QIII", b, pos)
        pos += 20
        a = np.frombuffer(b, dtype=np.uint8, count=n, offset=pos).reshape(h, w, 4)[..., :3]
        pos += n
        k = 2 if w == 640 and h == 400 else 1
        if w == 640 and h == 400:
            # exact 2x display upsample; verify and undo
            if not np.array_equal(a[0::2, 0::2], a[1::2, 0::2]) or not np.array_equal(a[0::2, 0::2], a[0::2, 1::2]):
                k = 1
        out[int(ic)] = a[::k, ::k].copy() if k > 1 else a.copy()
    return out


def block_changed(idiff: np.ndarray, ts: int) -> int:
    h, w = idiff.shape
    gh, gw = h // ts, w // ts
    return int(idiff[:gh * ts, :gw * ts].reshape(gh, ts, gw, ts).any(axis=(1, 3)).sum())


def tile_hashes(a: np.ndarray, ts: int) -> np.ndarray:
    """64-bit FNV of every tile's raw bytes (RGB or index array)."""
    h, w = a.shape[:2]
    gh, gw = h // ts, w // ts
    if a.ndim == 3:
        t = a[:gh * ts, :gw * ts].reshape(gh, ts, gw, ts, 3).transpose(0, 2, 1, 3, 4).reshape(
            gh * gw, ts * ts * 3)
    else:
        t = a[:gh * ts, :gw * ts].reshape(gh, ts, gw, ts).transpose(0, 2, 1, 3).reshape(
            gh * gw, ts * ts)
    v = np.full(len(t), 0xCBF29CE484222325, dtype=np.uint64)
    for i in range(t.shape[1]):
        v ^= t[:, i].astype(np.uint64)
        v *= np.uint64(1099511628211)
    return v


def palette_invalidation(snaps, sel):
    """How much RGB-tile hashing loses to palette-only changes."""
    out = {}
    for ts in (8, 16):
        rh = [tile_hashes(s["rgb"], ts) for s in snaps]
        ih = [tile_hashes(s["idx"], ts) for s in snaps]
        r_all = np.concatenate([rh[i] for i in sel])
        i_all = np.concatenate([ih[i] for i in sel])
        ru = np.unique(r_all)
        iu = np.unique(i_all)
        invalidated = 0
        total = 0
        for j in range(1, len(sel)):
            a, b = sel[j - 1], sel[j]
            if b != a + 1:
                continue        # only adjacent capture samples
            invalidated += int(((ih[a] == ih[b]) & (rh[a] != rh[b])).sum())
            total += len(rh[a])
        out[f"t{ts}"] = {
            "rgb_instances": int(len(r_all)), "rgb_unique": int(len(ru)),
            "idx_instances": int(len(i_all)), "idx_unique": int(len(iu)),
            "rgb_hit_rate": round(1.0 - len(ru) / len(r_all), 4),
            "idx_hit_rate": round(1.0 - len(iu) / len(i_all), 4),
            "palette_invalidated_tile_slots": invalidated,
            "adjacent_tile_slots": total,
            "palette_invalidated_frac": round(invalidated / total, 4) if total else 0.0,
        }
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    snaps = read_snapshots(PLANES)
    frames = read_frames(FRAMES)
    print("snapshots", len(snaps), "frames", len(frames))

    # 1. reconstruction check
    match = 0
    mismatch = []
    for s in snaps:
        fr = frames.get(s["ic"])
        if fr is not None and fr.shape == s["rgb"].shape and np.array_equal(fr, s["rgb"]):
            match += 1
        else:
            mismatch.append(s["ic"])
    print("reconstruction exact match", match, "mismatch", len(mismatch))
    if mismatch:
        # record max error for the first few
        for ic in mismatch[:5]:
            s = next(x for x in snaps if x["ic"] == ic)
            fr = frames.get(ic)
            if fr is not None and fr.shape == s["rgb"].shape:
                d = np.abs(fr.astype(np.int32) - s["rgb"].astype(np.int32))
                print("  mismatch", ic / 30000, "max", int(d.max()), "mean", float(d.mean()))
            else:
                print("  mismatch", ic / 30000, "shape/frame missing", None if fr is None else fr.shape, s["rgb"].shape)

    # 2. adjacent diffs
    pairs = []
    for a, b in zip(snaps[:-1], snaps[1:]):
        pc = (a["vram"] != b["vram"]).sum(axis=1)
        idiff = a["idx"] != b["idx"]
        pal_same = bool(np.array_equal(a["pal"], b["pal"]) and a["dac_mask"] == b["dac_mask"] and a["dac8"] == b["dac8"])
        pairs.append({
            "ms": round(b["ic"] / 30000),
            "changed_plane_bytes": [int(x) for x in pc],
            "changed_index_pixels": int(idiff.sum()),
            "changed_index_frac": round(float(idiff.mean()), 5),
            "changed_display_pixels": int((a["rgb"] != b["rgb"]).any(axis=2).sum()),
            "changed_8x8_blocks": block_changed(idiff, 8),
            "changed_16x16_blocks": block_changed(idiff, 16),
            "palette_changed": not pal_same,
            "start_changed": a["start"] != b["start"],
            "start": [a["start"], b["start"]],
        })
    pbytes = np.array([sum(p["changed_plane_bytes"]) for p in pairs])
    npx = np.array([p["changed_index_pixels"] for p in pairs])
    n8 = np.array([p["changed_8x8_blocks"] for p in pairs])
    n16 = np.array([p["changed_16x16_blocks"] for p in pairs])
    nrgb = np.array([p["changed_display_pixels"] for p in pairs])
    pal_changes = [p["ms"] for p in pairs if p["palette_changed"]]
    start_changes = [p["ms"] for p in pairs if p["start_changed"]]

    def summary(idx=None):
        idx = list(range(len(pairs))) if idx is None else idx
        if not idx:
            return None
        pb = pbytes[idx]; px = npx[idx]; b8 = n8[idx]; b16 = n16[idx]
        planebytes = np.array([pairs[i]["changed_plane_bytes"] for i in idx])
        return {
            "pairs": len(idx),
            "changed_plane_bytes_mean": int(round(float(pb.mean()))),
            "changed_plane_bytes_median": int(np.median(pb)),
            "changed_plane_bytes_mean_per_plane": [int(round(float(x))) for x in planebytes.mean(axis=0)],
            "changed_native_pixel_frac_mean": round(float(px.mean()) / 64000.0, 5),
            "changed_native_pixel_frac_median": round(float(np.median(px)) / 64000.0, 5),
            "changed_8x8_block_frac_mean": round(float(b8.mean()) / 1000.0, 4),
            "changed_16x16_block_frac_mean": round(float(b16.mean()) / 240.0, 4),
            "pairs_zero_vis_pixels": int((px == 0).sum()),
            "pairs_zero_index_pixels_but_rgb_changed": int(((px == 0) & (nrgb[idx] > 0)).sum()),
            "pairs_palette_changed": sum(1 for i in idx if pairs[i]["palette_changed"]),
            "pairs_start_changed": sum(1 for i in idx if pairs[i]["start_changed"]),
        }

    gameplay_idx = [i for i, p in enumerate(pairs) if p["ms"] >= GAMEPLAY_MS]
    result = {
        "source": str(CAP.relative_to(ROOT)),
        "snapshots": len(snaps),
        "first_ms": round(snaps[0]["ic"] / 30000),
        "last_ms": round(snaps[-1]["ic"] / 30000),
        "snapshot_size": {"canvas": [640, 400], "native": [320, 200], "plane_size": 65536},
        "reconstruction": {"match": match, "mismatch": len(mismatch), "mismatch_ics": mismatch[:20]},
        "distinct_start_addresses": sorted({s["start"] for s in snaps}),
        "palette_changes": len(pal_changes), "palette_change_ms": pal_changes[:50],
        "start_address_changes": len(start_changes), "start_address_change_ms": start_changes[:50],
        "whole_capture": summary(),
        "gameplay_window_from_ms": GAMEPLAY_MS,
        "gameplay_window": summary(gameplay_idx),
        "palette_invalidation": {
            "whole_capture": palette_invalidation(snaps, list(range(len(snaps)))),
            "gameplay_window": palette_invalidation(snaps, [i for i, s in enumerate(snaps) if s["ic"] / 30000 >= GAMEPLAY_MS]),
        },
        "pairs": pairs,
    }
    (OUT / "plane_diff.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "pairs"}, ensure_ascii=False, indent=2)[:4000])


if __name__ == "__main__":
    main()
