"""Independent verifier for work/cmdj2/planar_block_assets/.

Reconstructs every state from disk: baseline index+zlib + per-state owner map
(int16le[1000], 0 = baseline, else occurrence event_index+1) + block variant
pixel payloads; compares to the original 320x200 index snapshot and its RGB
via the palette record.  Also checks the occurrence ledger consistency.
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
TILE = ROOT / "work/cmdj2/planar_tile_assets"
BLK = ROOT / "work/cmdj2/planar_block_assets"
CAP = ROOT / "work/cmdj2/plane_capture/hrc_planes.bin"
GH, GW, TS = 25, 40, 8


def main():
    errors = []
    snaps = read_snapshots(CAP)

    # palettes from tile registry
    palettes = {}
    for line in (TILE / "palettes.jsonl").open(encoding="utf-8"):
        p = json.loads(line)
        palettes[p["palette_id"]] = p

    # block variants
    bvars = {}
    with (BLK / "block_variants.jsonl").open(encoding="utf-8") as f:
        for line in f:
            b = json.loads(line)
            bvars[b["variant_id"]] = b
    payload = {}
    for bid, b in bvars.items():
        idx = np.frombuffer(bytes.fromhex(b["index_hex"]), dtype=np.uint8)
        if idx.size != b["total_pixels"]:
            errors.append(f"block payload size {bid}")
        idx = idx.reshape(b["tile_height"] * TS, b["tile_width"] * TS)
        exp = "mb8_" + hashlib.sha256(
            b"tile8_block_v1|" + struct.pack("<HH", b["tile_width"], b["tile_height"]) + idx.tobytes()
        ).hexdigest()[:16]
        if exp != bid:
            errors.append(f"block id hash mismatch {bid}")
        payload[bid] = idx

    # occurrences
    occ = []
    with (BLK / "block_occurrences.jsonl").open(encoding="utf-8") as f:
        for line in f:
            occ.append(json.loads(line))
    occ_count = Counter()
    occ_states = defaultdict(set)
    events_by_state = defaultdict(list)
    for i, o in enumerate(occ):
        if o["event_index"] != i:
            errors.append(f"event_index {i}")
        bid = o["variant_id"]
        if bid not in bvars:
            errors.append(f"missing variant {bid}")
            continue
        if o["occurrence_index"] != occ_count[bid]:
            errors.append(f"occurrence_index {i}")
        occ_count[bid] += 1
        occ_states[bid].add(o["state_index"])
        events_by_state[o["state_index"]].append(i)
        if o["state_index"] == 0:
            errors.append("event at baseline state 0")
    for bid, b in bvars.items():
        if occ_count[bid] != b["occurrence_count"]:
            errors.append(f"block occurrence count mismatch {bid}")
        if len(occ_states[bid]) != b["state_count"]:
            errors.append(f"block state count mismatch {bid}")

    # plans + owners + baseline + reconstruction
    plans = [json.loads(l) for l in (BLK / "render_plan/plans.jsonl").open(encoding="utf-8")]
    if len(plans) != len(snaps):
        errors.append("plan/snapshot count")
    baseline_states = {p["state_index"] for p in plans if p["baseline"]}
    index_exact = rgb_exact = 0
    base_cache = {}
    for si, (plan, snap) in enumerate(zip(plans, snaps)):
        if plan["state_index"] != si or plan["icount"] != int(snap["ic"]):
            errors.append(f"plan metadata {si}")
        ev = plan["block_event_indices"]
        if ev != events_by_state.get(si, []):
            errors.append(f"plan event list {si}")
        if plan["baseline"] and ev:
            errors.append(f"baseline state has events {si}")
        if not plan["baseline"] and not ev and plan["changed_slots_from_prev"] != 0:
            errors.append(f"missing events for changed state {si}")
        br = plan["baseline_ref_state"]
        bf = (BLK / "render_plan" / plan["baseline_file"])
        if br not in base_cache:
            base_cache[br] = np.frombuffer(zlib.decompress(bf.read_bytes()), dtype=np.uint8).reshape(200, 320)
        base = base_cache[br]
        owner = np.frombuffer(zlib.decompress((BLK / "render_plan" / plan["owner_file"]).read_bytes()),
                              dtype="<i2").reshape(GH, GW)
        idx = base.copy()
        for y in range(GH):
            for x in range(GW):
                ov = int(owner[y, x])
                if ov == 0:
                    continue
                evi = ov - 1
                if evi < 0 or evi >= len(occ):
                    errors.append(f"owner event range {si}")
                    continue
                o = occ[evi]
                ry = y - o["tile_y"]
                rx = x - o["tile_x"]
                if not (0 <= ry < o["tile_height"] and 0 <= rx < o["tile_width"]):
                    errors.append(f"owner outside block bbox state {si} slot {y},{x}")
                    continue
                blk = payload[o["variant_id"]]
                idx[y * 8:(y + 1) * 8, x * 8:(x + 1) * 8] = blk[ry * 8:(ry + 1) * 8, rx * 8:(rx + 1) * 8]
        if np.array_equal(idx, snap["idx"]):
            index_exact += 1
        else:
            errors.append(f"index mismatch state {si}")
        p = palettes[plan["palette_id"]]
        pal = np.frombuffer(bytes.fromhex(p["palette_hex"]), dtype=np.uint8).reshape(256, 3).astype(np.int32)
        if not p["dac8"]:
            pal = np.minimum(255, pal << 2)
        rgb = pal[idx.astype(np.int32) & p["dac_mask"]].astype(np.uint8)
        if np.array_equal(rgb, snap["rgb"]):
            rgb_exact += 1
        else:
            errors.append(f"rgb mismatch state {si}")

    result = {
        "states_checked": len(snaps),
        "block_variants_loaded": len(bvars),
        "block_occurrences_checked": len(occ),
        "index_exact": index_exact,
        "index_mismatch": len(snaps) - index_exact,
        "rgb_exact": rgb_exact,
        "rgb_mismatch": len(snaps) - rgb_exact,
        "error_count": len(errors),
        "errors": errors[:50],
    }
    (BLK / "validation.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
