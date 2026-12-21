"""Independent verifier for work/cmdj2/planar_tile_assets/.

Re-reads the generated JSONL + zlib grids from disk (does not trust the builder's
in-memory structures), reconstructs every state's 320x200 palette-index frame
and 8-bit RGB frame from render_plan + variants + palettes, and checks the
occurrence ledger.  Writes validation.json next to summary.json.
"""
from __future__ import annotations

import hashlib
import json
import struct
import sys
import zlib
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run_plane_diff import read_snapshots

ROOT = HERE.parents[1]
CAP = ROOT / "work/cmdj2/plane_capture/hrc_planes.bin"
ASSETS = ROOT / "work/cmdj2/planar_tile_assets"
TS = 8
GH, GW = 25, 40


def vid_of(tile: bytes) -> str:
    return "mt8_" + hashlib.sha256(b"tile8_v1|" + tile).hexdigest()[:16]


def pid_of(snap) -> str:
    return "pal_" + hashlib.sha256(snap["pal"].tobytes() + bytes([snap["dac_mask"], snap["dac8"]])).hexdigest()[:12]


def main():
    errors = []
    snaps = read_snapshots(CAP)

    # --- variants -----------------------------------------------------
    variants = []
    with (ASSETS / "variants_tile8.jsonl").open(encoding="utf-8") as f:
        for line in f:
            variants.append(json.loads(line))
    V = len(variants)
    payload = np.zeros((V, 8, 8), dtype=np.uint8)
    for i, v in enumerate(variants):
        if v["rank"] != i:
            errors.append(f"rank order mismatch at {i}")
        tile = bytes.fromhex(v["index_hex"])
        if len(tile) != 64:
            errors.append(f"tile hex length at {i}")
        if vid_of(tile) != v["variant_id"]:
            errors.append(f"variant_id hash mismatch {v['variant_id']}")
        if hashlib.sha256(tile).hexdigest() != v["index_sha256"]:
            errors.append(f"index_sha256 mismatch {i}")
        payload[i] = np.frombuffer(tile, dtype=np.uint8).reshape(8, 8)

    # --- palettes -----------------------------------------------------
    palettes = {}
    with (ASSETS / "palettes.jsonl").open(encoding="utf-8") as f:
        for line in f:
            p = json.loads(line)
            raw = bytes.fromhex(p["palette_hex"])
            if len(raw) != 768:
                errors.append(f"palette hex len {p['palette_id']}")
            exp = "pal_" + hashlib.sha256(raw + bytes([p["dac_mask"], p["dac8"]])).hexdigest()[:12]
            if exp != p["palette_id"]:
                errors.append(f"palette id hash mismatch {p['palette_id']}")
            palettes[p["palette_id"]] = p

    # --- plans + snapshots --------------------------------------------
    plans = []
    with (ASSETS / "render_plan/plans.jsonl").open(encoding="utf-8") as f:
        for line in f:
            plans.append(json.loads(line))
    if len(plans) != len(snaps):
        errors.append(f"plan count {len(plans)} != snapshot count {len(snaps)}")

    index_exact = rgb_exact = 0
    grid_payload = []
    vid_by_rank = [v["variant_id"] for v in variants]
    visible_states_by_vid = defaultdict(set)
    for si, (plan, snap) in enumerate(zip(plans, snaps)):
        if plan["state_index"] != si or int(plan["icount"]) != int(snap["ic"]):
            errors.append(f"plan state/icount mismatch {si}")
        if plan["palette_id"] != pid_of(snap):
            errors.append(f"plan palette mismatch {si}")
        if int(plan["start_addr"]) != int(snap["start"]):
            errors.append(f"plan start addr mismatch {si}")
        raw = zlib.decompress((ASSETS / "render_plan" / plan["grid_file"]).read_bytes())
        if len(raw) != 2000:
            errors.append(f"grid len {si}: {len(raw)}")
        grid = np.frombuffer(raw, dtype="<u2").reshape(GH, GW)
        if int(grid.max()) >= V:
            errors.append(f"grid rank out of range {si}")
        idx = np.zeros((200, 320), dtype=np.uint8)
        for y in range(GH):
            for x in range(GW):
                idx[y * 8:(y + 1) * 8, x * 8:(x + 1) * 8] = payload[int(grid[y, x])]
        if np.array_equal(idx, snap["idx"]):
            index_exact += 1
        else:
            errors.append(f"index reconstruction mismatch state {si}")
        p = palettes[plan["palette_id"]]
        pal = np.frombuffer(bytes.fromhex(p["palette_hex"]), dtype=np.uint8).reshape(256, 3).astype(np.int32)
        if not p["dac8"]:
            pal = np.minimum(255, pal << 2)
        rgb = pal[idx.astype(np.int32) & p["dac_mask"]].astype(np.uint8)
        if np.array_equal(rgb, snap["rgb"]):
            rgb_exact += 1
        else:
            errors.append(f"rgb reconstruction mismatch state {si}")
        grid_payload.append(grid)
        for r in np.unique(grid).tolist():
            visible_states_by_vid[vid_by_rank[int(r)]].add(si)

    # --- occurrence ledger -------------------------------------------
    occ_rows = []
    with (ASSETS / "occurrences_tile8.jsonl").open(encoding="utf-8") as f:
        for line in f:
            occ_rows.append(json.loads(line))
    occ_count = Counter()
    per_state = Counter()
    vids_index = {vv["variant_id"]: vv["rank"] for vv in variants}
    for i, o in enumerate(occ_rows):
        if o["event_index"] != i:
            errors.append(f"event_index not consecutive at {i}")
        v = o["variant_id"]
        if o["occurrence_index"] != occ_count[v]:
            errors.append(f"occurrence_index mismatch at event {i}")
        occ_count[v] += 1
        si = int(o["state_index"]); x = int(o["slot_x"]); y = int(o["slot_y"])
        per_state[si] += 1
        if o["state_index"] == 0 and o["reason"] != "initial":
            errors.append("state0 reason")
        if o["state_index"] > 0 and o["reason"] != "changed":
            errors.append("later reason")
        if int(grid_payload[si][y, x]) != vids_index[v]:
            errors.append(f"occurrence does not match grid at event {i}")
    for v in variants:
        if occ_count[v["variant_id"]] != v["occurrence_count"]:
            errors.append(f"variant occurrence count mismatch {v['variant_id']}")
        if len(visible_states_by_vid[v["variant_id"]]) != v["state_count"]:
            errors.append(f"variant state count mismatch {v['variant_id']}")

    # compare per-state occurrence counts with plan changed counts
    for si, plan in enumerate(plans):
        want = 1000 if si == 0 else plan["changed_slots_from_prev"]
        if per_state[si] != want:
            errors.append(f"per-state occurrence count {si}: {per_state[si]} != {want}")
        wg = grid_payload[si]
        pg = grid_payload[si - 1] if si > 0 else None
        changed = 1000 if si == 0 else int((wg != pg).sum())
        if changed != (1000 if si == 0 else plan["changed_slots_from_prev"]):
            errors.append(f"changed slot count mismatch {si}")

    validation = {
        "states_checked": len(snaps),
        "variants_loaded": V,
        "palettes_loaded": len(palettes),
        "index_exact": index_exact,
        "index_mismatch": len(snaps) - index_exact,
        "rgb_exact": rgb_exact,
        "rgb_mismatch": len(snaps) - rgb_exact,
        "occurrence_events_checked": len(occ_rows),
        "errors": errors[:50],
        "error_count": len(errors),
    }
    (ASSETS / "validation.json").write_text(json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(validation, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
