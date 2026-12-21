"""Build the planar 8x8 tile asset registry + occurrence ledger + render plans.

Input:  work/cmdj2/plane_capture/hrc_planes.bin
        (308 present-time 4-plane snapshots, 160-57900 ms, already validated
         against HRC_FRAME_BINLOG 308/308)
Output: work/cmdj2/planar_tile_assets/

    palettes.jsonl             palette_id -> dac8/dac_mask/palette_hex
    variants_tile8.jsonl       palette-neutral 8x8 index-payload identities
    occurrences_tile8.jsonl    each visible placement change (initial + changed)
    render_plan/plans.jsonl     one line per state: palette_id, grid_file, ...
    render_plan/grids/NNNN.u16.z   zlib(u16[1000]) rank into variants order
    summary.json                counts / validation / HD-cache estimates

Identity:
    variant_id = "mt8_" + sha256(b"tile8_v1|" + 64 tile index bytes)[:16]
    (palette, screen position, time, routing are NOT part of the identity)
    palette_id = "pal_" + sha256(palette bytes + dac_mask + dac8)[:12]

State model: a state is one present-time snapshot.  State 0 is the initial
placement of all 1000 tiles; for later states an occurrence is recorded only
when a slot's variant changes from the previous state.  The plan grid is the
visible last-owner view (tile variant at every slot), not a write-op log.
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
OUT = ROOT / "work/cmdj2/planar_tile_assets"
TS = 8
GH, GW = 25, 40
N_SLOTS = GH * GW


def vid_of(tile: bytes) -> tuple[str, str]:
    full = hashlib.sha256(tile).hexdigest()
    vid = "mt8_" + hashlib.sha256(b"tile8_v1|" + tile).hexdigest()[:16]
    return vid, full


def pid_of(snap) -> str:
    h = hashlib.sha256(snap["pal"].tobytes() + bytes([snap["dac_mask"], snap["dac8"]])).hexdigest()
    return "pal_" + h[:12]


def get_rgb8(pal: np.ndarray, dac8: int) -> np.ndarray:
    """256x3 8-bit colours exactly like VgaCard::get_rgb (6-bit DAC -> <<2)."""
    a = pal.astype(np.int32)
    if not dac8:
        a = np.minimum(255, a << 2)
    return a.astype(np.uint8)


def color_signature_id(snap, tile: bytes) -> str:
    """Hash of only the colours this tile actually uses (palette subset).

    Two global palettes that differ only on entries the tile does not use give
    the same signature: the tile's HD pixels are the same either way for a
    tile-local backend.  dac_8bit/dac_mask are folded in through the actual
    8-bit RGB values plus the ordered index->rgb pairs.
    """
    rgb = get_rgb8(snap["pal"], snap["dac8"])
    used = sorted(set(tile))
    arr = []
    for i in used:
        j = i & snap["dac_mask"]
        r, g, b = (int(v) for v in rgb[j])
        arr.append(bytes([j, r, g, b]))
    return hashlib.blake2b(b"".join(arr) + bytes([snap["dac8"], snap["dac_mask"]]),
                           digest_size=12).hexdigest()


def grid_of(idx: np.ndarray) -> list[bytes]:
    t = idx.reshape(GH, TS, GW, TS).transpose(0, 2, 1, 3).reshape(N_SLOTS, TS * TS)
    return [t[i].tobytes() for i in range(N_SLOTS)]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rp = OUT / "render_plan"
    (rp / "grids").mkdir(parents=True, exist_ok=True)

    snaps = read_snapshots(CAP)
    n_states = len(snaps)
    print("snapshots", n_states)

    # ---- palettes --------------------------------------------------------
    palettes = {}
    state_pid = []
    state_rgb = []
    for s in snaps:
        pid = pid_of(s)
        state_pid.append(pid)
        rgb = get_rgb8(s["pal"], s["dac8"])
        state_rgb.append(rgb)
        if pid not in palettes:
            palettes[pid] = {"palette_id": pid, "dac8": int(s["dac8"]),
                             "dac_mask": int(s["dac_mask"]),
                             "palette_hex": s["pal"].tobytes().hex(),
                             "snapshot_count": 0, "first_icount": int(s["ic"]),
                             "last_icount": int(s["ic"])}
        p = palettes[pid]
        p["snapshot_count"] += 1
        p["last_icount"] = int(s["ic"])

    pal_path = OUT / "palettes.jsonl"
    with pal_path.open("w", encoding="utf-8", newline="\n") as f:
        for pid in sorted(palettes):
            f.write(json.dumps(palettes[pid], ensure_ascii=False, separators=(",", ":")) + "\n")

    # ---- tile variants ---------------------------------------------------
    # variant key = 16*4 = 64 bytes of index payload; rank order is sorted vid
    store = {}            # vid -> {"tile": bytes, "index_sha256": full}
    state_ids = []        # per state: list of variant_id strings
    for s in snaps:
        tiles = grid_of(s["idx"])
        ids = []
        for t in tiles:
            vid, full = vid_of(t)
            if vid not in store:
                store[vid] = {"tile": t, "index_sha256": full}
            ids.append(vid)
        state_ids.append(ids)
    vids = sorted(store)
    rank = {v: i for i, v in enumerate(vids)}
    print("states", n_states, "variants", len(vids))

    # per-variant aggregates
    ncolors = np.zeros(len(vids), dtype=np.int32)
    for v in vids:
        ncolors[rank[v]] = len(set(store[v]["tile"]))
    state_ranks = [np.array([rank[v] for v in ids], dtype=np.uint16) for ids in state_ids]

    vis_states = defaultdict(set)          # vid -> state indices visible in
    pal_ids = defaultdict(set)
    color_sigs = defaultdict(set)
    first_ic = {}
    last_ic = {}
    for si, s in enumerate(snaps):
        seen = {}
        for t in grid_of(s["idx"]):
            vid, _ = vid_of(t)
            seen[vid] = t
        for vid, t in seen.items():
            vis_states[vid].add(si)
            pal_ids[vid].add(state_pid[si])
            color_sigs[vid].add(color_signature_id(s, t))
            if vid not in first_ic:
                first_ic[vid] = int(s["ic"])
            last_ic[vid] = int(s["ic"])

    # occurrence ledger: state 0 = initial 1000 placements; then changed slots
    occ_rows = []
    occ_count = Counter()
    event_index = 0
    for si in range(n_states):
        cur = state_ranks[si]
        prev = state_ranks[si - 1] if si > 0 else None
        changed = np.ones(N_SLOTS, dtype=bool) if prev is None else (cur != prev)
        ys, xs = np.where(changed.reshape(GH, GW))
        for y, x in zip(ys.tolist(), xs.tolist()):
            slot = y * GW + x
            v = vids[int(cur[slot])]
            reason = "initial" if si == 0 else "changed"
            rec = {
                "event_index": event_index,
                "variant_id": v,
                "occurrence_index": occ_count[v],
                "state_index": si,
                "icount": int(snaps[si]["ic"]),
                "time_ms_approx": round(snaps[si]["ic"] / 30000.0, 2),
                "slot_x": x, "slot_y": y,
                "dest_bbox": [x * TS, y * TS, (x + 1) * TS, (y + 1) * TS],
                "palette_id": state_pid[si],
                "start_addr": int(snaps[si]["start"]),
                "reason": reason,
            }
            if reason == "changed":
                rec["previous_variant_id"] = vids[int(prev[slot])]
            occ_rows.append(rec)
            occ_count[v] += 1
            event_index += 1

    # tail event stats
    changed_counts = []
    for si in range(1, n_states):
        changed_counts.append(int((state_ranks[si] != state_ranks[si - 1]).sum()))

    # ---- variants.jsonl (rank == line order) -----------------------------
    var_path = OUT / "variants_tile8.jsonl"
    with var_path.open("w", encoding="utf-8", newline="\n") as f:
        for v in vids:
            i = rank[v]
            rec = {
                "variant_id": v,
                "rank": i,
                "kind": "tile8",
                "shape": "rect",
                "tile_size": TS,
                "width": TS, "height": TS,
                "mask": "full",
                "index_sha256": store[v]["index_sha256"],
                "index_hex": store[v]["tile"].hex(),
                "ncolors": int(ncolors[i]),
                "blank": bool(ncolors[i] == 1),
                "occurrence_count": int(occ_count.get(v, 0)),
                "state_count": len(vis_states.get(v, ())),
                "first_icount": first_ic.get(v),
                "last_icount": last_ic.get(v),
                "palette_count": len(pal_ids.get(v, ())),
                "palette_ids": sorted(pal_ids.get(v, ())),
                "color_signature_count": len(color_sigs.get(v, ())),
            }
            f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")

    occ_path = OUT / "occurrences_tile8.jsonl"
    with occ_path.open("w", encoding="utf-8", newline="\n") as f:
        for rec in occ_rows:
            f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")

    # ---- render plan grids ------------------------------------------------
    plan_rows = []
    for si, s in enumerate(snaps):
        grid = state_ranks[si].astype("<u2").tobytes()   # 2000 bytes, 1000 refs
        gz = zlib.compress(grid, 9)
        gf = rp / "grids" / f"{si:04d}.u16.z"
        gf.write_bytes(gz)
        changed = N_SLOTS if si == 0 else int(changed_counts[si - 1])
        row = {
            "state_index": si,
            "icount": int(s["ic"]),
            "time_ms_approx": round(s["ic"] / 30000.0, 2),
            "palette_id": state_pid[si],
            "start_addr": int(s["start"]),
            "grid_file": f"grids/{si:04d}.u16.z",
            "grid_dtype": "u16le[1000]",
            "grid_order": "row_major_40x25",
            "changed_slots_from_prev": changed,
            "initial": si == 0,
            "full_screen_change": bool(si > 0 and changed == N_SLOTS),
            "unique_variants": int(len(set(state_ranks[si].tolist()))),
        }
        plan_rows.append(row)
    with (rp / "plans.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for row in plan_rows:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")

    # ---- reconstruct from the written files (self-check) ----------------
    # (independent verifier verify_planar_tile_assets.py re-reads everything too)
    index_ok = rgb_ok = 0
    index_bad = []
    rgb_bad = []
    var_payload = {v: bytes.fromhex(store[v]["tile"].hex()) for v in vids}
    for si, s in enumerate(snaps):
        with (rp / "grids" / f"{si:04d}.u16.z").open("rb") as fh:
            grid = np.frombuffer(zlib.decompress(fh.read()), dtype="<u2").reshape(GH, GW)
        if grid.shape != (GH, GW):
            raise AssertionError(grid.shape)
        idx = np.zeros((200, 320), dtype=np.uint8)
        for y in range(GH):
            for x in range(GW):
                payload = var_payload[vids[int(grid[y, x])]]
                idx[y * 8:(y + 1) * 8, x * 8:(x + 1) * 8] = np.frombuffer(payload, dtype=np.uint8).reshape(8, 8)
        if np.array_equal(idx, s["idx"]):
            index_ok += 1
        else:
            index_bad.append(si)
        rgb = state_rgb[si][idx.astype(np.int32) & s["dac_mask"]]
        if np.array_equal(rgb, s["rgb"]):
            rgb_ok += 1
        else:
            rgb_bad.append(si)

    # ---- HD cache estimates ----------------------------------------------
    # Three key granularities (all for the same 308,000 visible slots):
    total_slots = n_states * N_SLOTS
    keys_variant_only = len(vids)
    keys_variant_palette = set()
    keys_variant_colorsig = set()
    for si, s in enumerate(snaps):
        tiles_by_vid = {}
        for t in grid_of(s["idx"]):
            vid, _ = vid_of(t)
            tiles_by_vid.setdefault(vid, t)
        for v, t in tiles_by_vid.items():
            keys_variant_palette.add((v, state_pid[si]))
            keys_variant_colorsig.add((v, color_signature_id(s, t)))
    rate_vp = 1.0 - len(keys_variant_palette) / total_slots
    rate_vcs = 1.0 - len(keys_variant_colorsig) / total_slots
    hd_est = {
        "total_slot_instances": total_slots,
        "keys_variant_only": keys_variant_only,
        "hit_variant_only": round(1.0 - keys_variant_only / total_slots, 5),
        "keys_variant_plus_palette_id": len(keys_variant_palette),
        "hit_variant_plus_palette_id": round(rate_vp, 5),
        "keys_variant_plus_local_colors": len(keys_variant_colorsig),
        "hit_variant_plus_local_colors": round(rate_vcs, 5),
        "definition": {
            "variant_only": "variant_id only (ignores colour; NOT sufficient for exact RGB HD)",
            "variant_plus_palette_id": "variant_id + full palette_id (exact but 128 palettes)",
            "variant_plus_local_colors": "variant_id + hash of the actual 8-bit RGB values of the indices the tile uses (tile-local backend; recommended v1 key)",
        },
        "note": "counts from 308 states x 1000 slots; no HD images were rendered; "
                "tile-local key ignores neighbour context needed by ScaleFX/de-dither.",
    }

    # ---- summary / validation --------------------------------------------
    occ_hist = Counter(occ_count.values())
    state_hist = Counter(len(v) for v in vis_states.values())
    summary = {
        "source": str(CAP.relative_to(ROOT)),
        "tile_size": TS,
        "grid": [GW, GH],
        "slots_per_state": N_SLOTS,
        "states": n_states,
        "first_ms": round(snaps[0]["ic"] / 30000.0, 2),
        "last_ms": round(snaps[-1]["ic"] / 30000.0, 2),
        "variants_total": len(vids),
        "variants_blank": int((ncolors == 1).sum()),
        "variants_nonblank": int((ncolors > 1).sum()),
        "palettes_total": len(palettes),
        "occurrence_events_total": len(occ_rows),
        "occurrence_events_initial": N_SLOTS,
        "occurrence_events_changed": len(occ_rows) - N_SLOTS,
        "changed_slots_per_transition": {
            "min": min(changed_counts), "median": float(np.median(changed_counts)),
            "mean": round(float(np.mean(changed_counts)), 1), "max": max(changed_counts),
            "full_screen_changes": sum(1 for x in changed_counts if x == N_SLOTS),
        },
        "variants_singleton_occurrence": sum(1 for c in occ_count.values() if c == 1),
        "variants_reused_occurrence_ge2": sum(1 for c in occ_count.values() if c >= 2),
        "max_occurrence_count": max(occ_count.values()),
        "variants_seen_under_multiple_palettes": sum(1 for ids in pal_ids.values() if len(ids) > 1),
        "max_palettes_per_variant": max(len(ids) for ids in pal_ids.values()),
        "max_color_signatures_per_variant": max(len(s) for s in color_sigs.values()),
        "variants_with_multiple_color_signatures": sum(1 for s in color_sigs.values() if len(s) > 1),
        "reconstruction": {
            "states_checked": n_states,
            "index_exact": index_ok, "index_mismatch": len(index_bad),
            "rgb_exact": rgb_ok, "rgb_mismatch": len(rgb_bad),
            "index_mismatch_states": index_bad[:20], "rgb_mismatch_states": rgb_bad[:20],
        },
        "hd_cache_estimate": hd_est,
        "files": {
            "variants": "variants_tile8.jsonl",
            "occurrences": "occurrences_tile8.jsonl",
            "palettes": "palettes.jsonl",
            "plans": "render_plan/plans.jsonl",
            "grids": "render_plan/grids/NNNN.u16.z",
        },
    }
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "hd_cache_estimate.json").write_text(
        json.dumps({
            "key_spec_v1": {
                "identity": "variant_id (index payload, palette-neutral)",
                "appearance": "local_color_signature = blake2b(ordered (index&dac_mask, r8,g8,b8) for indices used by the tile + dac8/dac_mask)[:24]",
                "hd_key": "(variant_id, local_color_signature, backend_id, scale, params)",
                "why_not_full_palette_id": "128 palettes; most tiles use only a few palette entries, so full palette_id explodes the key space",
                "caveat": "tile-local key assumes a tile-local backend; neighbourhood-dependent ScaleFX/de-dither needs a halo/context component (not in this estimate)",
            },
            **hd_est,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2)[:5000])


if __name__ == "__main__":
    main()
