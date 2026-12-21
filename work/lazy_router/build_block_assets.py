"""Merge 8x8 tiles into coarse changed-region blocks (SWORD-like v1 block assets).

Input : work/cmdj2/planar_tile_assets/  (tile grids, variants, plans)
Output: work/cmdj2/planar_block_assets/

Method (snapshot-derived, no write-mode emulation):
  * state 0 and every full-screen change (changed_slots == 1000) are baseline
    states: their complete native index frame is the baseline, not a block.
  * for every other state transition, take the 4-connected components of the
    changed tile-slot mask.  Each component is ONE block occurrence; its block
    is the bounding rectangle of the component, with the post-state index
    pixels (full opaque rect).  Connected changed tiles = merged tiles.
  * block identity is palette-neutral: sha256 over (tile_w, tile_h, 8x8-tile
    pixel payload).  A block that repeats anywhere gets the same block id.
  * per-state owner map (int16[1000], zlib) stores the last block occurrence
    that covers each tile slot; 0 means "from the active baseline".  It is the
    coarse-block analogue of SWORD's render_plan owner map.

Files:
  block_variants.jsonl       unique merged blocks
  block_occurrences.jsonl    one per changed component (event_index = global)
  render_plan/plans.jsonl    per state: baseline ref / event list / owner file
  render_plan/owners/NNNN.i16.z   zlib(int16le[1000]) owner map
  render_plan/baselines/NNNN.idx.z  zlib(uint8[64000]) baseline index frame
  summary.json, validation.json, README.md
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
OUT = ROOT / "work/cmdj2/planar_block_assets"
CAP = ROOT / "work/cmdj2/plane_capture/hrc_planes.bin"
GH, GW = 25, 40
N = GH * GW
TS = 8


def load_tiles():
    variants = [json.loads(l) for l in (TILE / "variants_tile8.jsonl").open(encoding="utf-8")]
    payload = np.zeros((len(variants), 8, 8), dtype=np.uint8)
    for i, v in enumerate(variants):
        payload[i] = np.frombuffer(bytes.fromhex(v["index_hex"]), dtype=np.uint8).reshape(8, 8)
    plans = [json.loads(l) for l in (TILE / "render_plan/plans.jsonl").open(encoding="utf-8")]
    grids = []
    for p in plans:
        raw = zlib.decompress((TILE / "render_plan" / p["grid_file"]).read_bytes())
        grids.append(np.frombuffer(raw, dtype="<u2").reshape(GH, GW))
    return variants, payload, plans, grids


def state_index(grid, payload):
    return payload[grid].transpose(0, 2, 1, 3).reshape(GH * TS, GW * TS)


def block_id_of(idx: np.ndarray):
    th, tw = idx.shape[0] // TS, idx.shape[1] // TS
    full = hashlib.sha256(
        b"tile8_block_v1|" + struct.pack("<HH", tw, th) + idx.tobytes()
    ).hexdigest()
    return "mb8_" + full[:16], full


def components(mask):
    """4-connected components of a 25x40 bool mask, row-major deterministic."""
    seen = np.zeros_like(mask, bool)
    out = []
    H, W = mask.shape
    for y, x in zip(*np.where(mask)):
        if seen[y, x]:
            continue
        seen[y, x] = True
        st = [(int(y), int(x))]
        cells = []
        while st:
            cy, cx = st.pop()
            cells.append((cy, cx))
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = cy + dy, cx + dx
                if 0 <= ny < H and 0 <= nx < W and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    st.append((ny, nx))
        out.append(cells)
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rp = OUT / "render_plan"
    (rp / "owners").mkdir(parents=True, exist_ok=True)
    (rp / "baselines").mkdir(parents=True, exist_ok=True)

    variants, payload, tile_plans, grids = load_tiles()
    snaps = read_snapshots(CAP)   # only for truth comparison (verify); build uses grids+payload
    assert len(snaps) == len(grids) == len(tile_plans)

    meta = [p for p in tile_plans]
    # state index images (palette-index) rebuilt from tile grids
    state_idx = [state_index(grids[i], payload) for i in range(len(grids))]

    # find baseline states: state 0 + full-screen change (changed_slots == 1000)
    baseline_states = {0}
    for i in range(1, len(grids)):
        if int((grids[i] != grids[i - 1]).sum()) == N:
            baseline_states.add(i)
    baseline_states = sorted(baseline_states)

    block_variants = {}       # bid -> dict
    block_payload = {}        # bid -> np array
    block_occ = []
    events_by_state = defaultdict(list)

    for i in range(1, len(grids)):
        if i in baseline_states:
            continue
        m = grids[i] != grids[i - 1]
        if not m.any():
            continue
        comps = components(m)
        for cells in comps:
            ys = [c[0] for c in cells]
            xs = [c[1] for c in cells]
            ty0, ty1, tx0, tx1 = min(ys), max(ys), min(xs), max(xs)
            th, tw = ty1 - ty0 + 1, tx1 - tx0 + 1
            idx = state_idx[i][ty0 * TS:(ty1 + 1) * TS, tx0 * TS:(tx1 + 1) * TS].copy()
            bid, full = block_id_of(idx)
            if bid not in block_variants:
                block_payload[bid] = idx
                block_variants[bid] = {
                    "variant_id": bid,
                    "shape": "rect",
                    "kind": "tile_component_block_v1",
                    "tile_width": tw, "tile_height": th,
                    "width": tw * TS, "height": th * TS,
                    "total_pixels": tw * TS * th * TS,
                    "tile_area": tw * th,
                    "index_sha256": full,
                    "occurrence_count": 0,
                    "state_indices": set(),
                    "palette_ids": set(),
                    "first_icount": None, "last_icount": None,
                    "changed_slots_sum": 0,
                }
            bv = block_variants[bid]
            ev = len(block_occ)
            rec = {
                "event_index": ev,
                "variant_id": bid,
                "occurrence_index": bv["occurrence_count"],
                "state_index": i,
                "icount": meta[i]["icount"],
                "time_ms_approx": meta[i]["time_ms_approx"],
                "palette_id": meta[i]["palette_id"],
                "start_addr": meta[i]["start_addr"],
                "tile_x": tx0, "tile_y": ty0,
                "tile_width": tw, "tile_height": th,
                "dest_x": tx0 * TS, "dest_y": ty0 * TS,
                "dest_width": tw * TS, "dest_height": th * TS,
                "dest_bbox": [tx0 * TS, ty0 * TS, (tx1 + 1) * TS - 1, (ty1 + 1) * TS - 1],
                "changed_slots": len(cells),
                "changed_fraction": round(len(cells) / (tw * th), 4),
                "reason": "changed_component",
            }
            block_occ.append(rec)
            events_by_state[i].append(ev)
            bv["occurrence_count"] += 1
            bv["state_indices"].add(i)
            bv["palette_ids"].add(meta[i]["palette_id"])
            bv["changed_slots_sum"] += len(cells)
            if bv["first_icount"] is None:
                bv["first_icount"] = meta[i]["icount"]
            bv["last_icount"] = meta[i]["icount"]

    # ---- baseline files ------------------------------------------------
    for bi in baseline_states:
        (rp / "baselines" / f"{bi:04d}.idx.z").write_bytes(zlib.compress(state_idx[bi].tobytes(), 9))

    # ---- owner maps + plans -------------------------------------------
    owner = np.zeros(N, dtype=np.int16)
    active_baseline = 0
    plans = []
    owner_hash = {}
    for i in range(len(grids)):
        if i in baseline_states:
            active_baseline = i
            owner[:] = 0
        for ev in events_by_state.get(i, []):
            o = block_occ[ev]
            y0, y1 = o["tile_y"], o["tile_y"] + o["tile_height"]
            x0, x1 = o["tile_x"], o["tile_x"] + o["tile_width"]
            sub = owner.reshape(GH, GW)
            sub[y0:y1, x0:x1] = ev + 1
            owner = sub.reshape(-1)
        ob = owner.astype("<i2").tobytes()
        (rp / "owners" / f"{i:04d}.i16.z").write_bytes(zlib.compress(ob, 9))
        owner_hash[i] = hashlib.sha256(ob).hexdigest()
        changed = N if i == 0 else int((grids[i] != grids[i - 1]).sum())
        vis = np.unique(owner)
        visible_events = int((vis != 0).sum())
        plans.append({
            "state_index": i,
            "icount": meta[i]["icount"],
            "time_ms_approx": meta[i]["time_ms_approx"],
            "palette_id": meta[i]["palette_id"],
            "start_addr": meta[i]["start_addr"],
            "baseline": i in baseline_states,
            "baseline_ref_state": active_baseline,
            "baseline_file": f"baselines/{active_baseline:04d}.idx.z",
            "changed_slots_from_prev": changed,
            "block_event_indices": events_by_state.get(i, []),
            "block_event_count": len(events_by_state.get(i, [])),
            "visible_event_count": visible_events,
            "owner_file": f"owners/{i:04d}.i16.z",
        })

    # ---- write block variants -----------------------------------------
    bid_order = sorted(block_variants)
    # map event_index invariant: occurrence event_index is global and stored
    with (OUT / "block_variants.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for bid in bid_order:
            b = block_variants[bid]
            rec = {k: v for k, v in b.items() if k not in ("state_indices", "palette_ids", "block_idx")}
            rec["state_count"] = len(b["state_indices"])
            rec["palette_count"] = len(b["palette_ids"])
            rec["palette_ids"] = sorted(b["palette_ids"])
            rec["index_hex"] = block_payload[bid].tobytes().hex()
            rec["changed_slots_mean"] = round(b["changed_slots_sum"] / b["occurrence_count"], 2)
            f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")

    with (OUT / "block_occurrences.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for o in block_occ:
            f.write(json.dumps(o, ensure_ascii=False, separators=(",", ":")) + "\n")
    with (rp / "plans.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for p in plans:
            f.write(json.dumps(p, ensure_ascii=False, separators=(",", ":")) + "\n")

    # ---- HD cache estimate at block level ------------------------------
    block_occ_array = block_occ
    all_bids = [o["variant_id"] for o in block_occ_array]
    block_palette_pairs = {(o["variant_id"], o["palette_id"]) for o in block_occ_array}
    hd_estimate = {
        "unit": "one block occurrence (changed connected component); baseline states excluded",
        "block_occurrences": len(block_occ_array),
        "unique_block_variants": len(block_variants),
        "unique_block_palette_pairs": len(block_palette_pairs),
        "note": "no HD images rendered; block-level identity is palette-neutral index. "
                "A full-palette-id HD key gives this pair count; colour-subset signatures not computed for blocks.",
    }

    # ---- summaries -----------------------------------------------------
    occ_counts = Counter(o["variant_id"] for o in block_occ_array)
    area_hist = Counter((block_variants[b]["tile_width"], block_variants[b]["tile_height"]) for b in block_variants)
    occ_areas = [block_variants[o["variant_id"]]["tile_area"] for o in block_occ_array]
    gameplay_occ = [o for o in block_occ_array if o["time_ms_approx"] >= 42610]
    summary = {
        "source": str(TILE.relative_to(ROOT)),
        "tile_size": TS,
        "states": len(grids),
        "baseline_states": baseline_states,
        "baseline_count": len(baseline_states),
        "block_variants": len(block_variants),
        "block_occurrences": len(block_occ_array),
        "block_variants_with_occurrence_ge2": sum(1 for c in occ_counts.values() if c >= 2),
        "block_variants_singleton_occurrence": sum(1 for c in occ_counts.values() if c == 1),
        "max_blocks_per_state": max((len(v) for v in events_by_state.values()), default=0),
        "max_occurrence_count": max(occ_counts.values()) if occ_counts else 0,
        "tile8_variants_before": len(variants),
        "reduction_factor_vs_tile8": round(len(variants) / len(block_variants), 2),
        "block_tile_area": {
            "sum": int(sum(block_variants[b]["tile_area"] for b in block_variants)),
            "mean_occurrence_weighted": round(float(np.mean(occ_areas)), 1),
            "median_occurrence_weighted": float(np.median(occ_areas)),
            "p99_occurrence_weighted": float(np.percentile(occ_areas, 99)),
            "max": int(max(occ_areas)),
        },
        "gameplay_window_from_ms": 42610,
        "gameplay_window": {
            "block_occurrences": len(gameplay_occ),
            "unique_block_variants": len({o["variant_id"] for o in gameplay_occ}),
            "unique_block_palette_pairs": len({(o["variant_id"], o["palette_id"]) for o in gameplay_occ}),
        },
        "block_tile_dims_top": [list(k) for k, _ in area_hist.most_common(10)],
        "hd_cache_estimate": hd_estimate,
        "files": {
            "variants": "block_variants.jsonl",
            "occurrences": "block_occurrences.jsonl",
            "plans": "render_plan/plans.jsonl",
            "owners": "render_plan/owners/NNNN.i16.z",
            "baselines": "render_plan/baselines/NNNN.idx.z",
        },
    }
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2)[:4000])

    # quick in-memory self-check (independent verifier does full from-disk check)
    # replay: baseline states reset the grid; block events overlay bbox from stored payload
    grid_from_blocks = [None] * len(grids)
    cur = None
    for i in range(len(grids)):
        if i in baseline_states:
            cur = state_idx[i].copy()
        for ev in events_by_state.get(i, []):
            o = block_occ[ev]
            y0, x0 = o["tile_y"], o["tile_x"]
            h, w = o["tile_height"], o["tile_width"]
            cur[y0 * TS:(y0 + h) * TS, x0 * TS:(x0 + w) * TS] = block_payload[o["variant_id"]]
        grid_from_blocks[i] = cur.copy()
    print("self-check replay equal:", sum(np.array_equal(a, b) for a, b in zip(grid_from_blocks, state_idx)), "/", len(grids))


if __name__ == "__main__":
    main()
