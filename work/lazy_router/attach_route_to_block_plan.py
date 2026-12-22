"""Attach the v3.1 lazy-router policy to the CMDJ2 planar block plan.

Runs the existing label-free policy (lr.policy.build_policy) over the 26
scene epochs of the plane capture (308 present-time snapshots) and stores a
per-state route table at tile-slot resolution (25x40).

The route is NOT part of variant identity.  A state's route is a separate
mask: 1 = texture branch (masked de-dither), 0 = structure branch (ScaleFX).
The v3.1 decision is made once per epoch from that epoch's frames, exactly as
in work/lazy_router/run_gameplay_capture.py.
"""
from __future__ import annotations

import json
import sys
import zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from lr import epochs as E
from lr.policy import build_policy
from lr.sources import Frame
from run_plane_diff import read_snapshots

ROOT = HERE.parents[1]
CAP = ROOT / "work/cmdj2/plane_capture/hrc_planes.bin"
BLK = ROOT / "work/cmdj2/planar_block_assets"
OUT = BLK / "route_table"
GH, GW = 25, 40


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "epochs").mkdir(exist_ok=True)

    snaps = read_snapshots(CAP)
    frames = [Frame(ms=round(s["ic"] / 30000), rgb=s["rgb"], index=s["idx"], native_scale=1)
              for s in snaps]
    idmap = {id(f): i for i, f in enumerate(frames)}
    eps = E.segment(frames)

    # block occurrences / plans for alignment stats
    occ = [json.loads(l) for l in (BLK / "block_occurrences.jsonl").open(encoding="utf-8")]
    occ_by_state = {}
    for o in occ:
        occ_by_state.setdefault(o["state_index"], []).append(o)
    block_plans = [json.loads(l) for l in (BLK / "render_plan/plans.jsonl").open(encoding="utf-8")]

    def visible_occ_ids(si):
        raw = zlib.decompress((BLK / "render_plan" / block_plans[si]["owner_file"]).read_bytes())
        owner = np.frombuffer(raw, dtype="<i2")
        return [int(v) - 1 for v in np.unique(owner) if int(v) > 0]

    state_rows = []
    epoch_rows = []
    epoch_of_state = {}

    for k, ep in enumerate(eps):
        ids = [idmap[id(f)] for f in ep]
        pol = build_policy([f.rgb for f in ep])
        if pol.cells:
            rg = pol.cells["final"][:GH, :GW].astype(np.uint8)
        else:
            rg = np.zeros((GH, GW), dtype=np.uint8)
        # sanity: tile-grid mask expanded to pixel mask must equal pol.mask top-left
        if pol.mask.any():
            exp = np.repeat(np.repeat(rg.astype(bool), 8, 0), 8, 1)[:200, :320]
            if not np.array_equal(exp, pol.mask):
                # shape of final after pad may be (26,40); top 25 rows should equal
                print("WARN mask mismatch epoch", k, int((exp != pol.mask).sum()))
        fname = f"epochs/epoch_{k:03d}.u8.z"
        (OUT / fname).write_bytes(zlib.compress(rg.tobytes(), 9))
        epoch_info = {
            "epoch_index": k,
            "state_indices": ids,
            "n_states": len(ids),
            "ms_first": int(ep[0].ms), "ms_last": int(ep[-1].ms),
            "mode": pol.mode,
            "reason": pol.reason,
            "threshold": round(float(pol.threshold), 4),
            "eta": round(float(pol.eta), 4),
            "class_ratio": round(float(pol.class_ratio), 4),
            "minor_frac": round(float(pol.minor_frac), 4),
            "tex_frac": round(float(pol.tex_frac), 4),
            "route_texture_slots": int(rg.sum()),
            "route_structure_slots": int(GH * GW - rg.sum()),
            "route_grid_file": fname,
        }
        # occurrence alignment: blocks VISIBLE in the epoch's states (owner map,
        # including blocks placed in an earlier epoch) by texture coverage.
        covered = []
        for si in ids:
            for evi in visible_occ_ids(si):
                o = occ[evi]
                m = rg[o["tile_y"]:o["tile_y"] + o["tile_height"], o["tile_x"]:o["tile_x"] + o["tile_width"]]
                covered.append((evi, int(m.sum()), int(m.size)))
        # unique by event index inside this epoch
        seen_cov = {}
        for evi, c, n in covered:
            seen_cov[evi] = (c, n)
        covered = [(e, c, n) for e, (c, n) in seen_cov.items()]
        epoch_info["block_occurrences"] = len(covered)
        epoch_info["block_occurrences_any_texture"] = sum(1 for _, c, n in covered if c > 0)
        epoch_info["block_occurrences_all_texture"] = sum(1 for _, c, n in covered if c == n)
        epoch_info["block_occurrences_mixed_texture"] = sum(1 for _, c, n in covered if 0 < c < n)
        epoch_rows.append(epoch_info)
        for si in ids:
            epoch_of_state[si] = k
            state_rows.append({
                "state_index": si,
                "epoch_index": k,
                "mode": pol.mode,
                "route_grid_file": fname,
                "route_texture_slots": int(rg.sum()),
                "route_tex_frac": round(float(rg.mean()), 4),
                "epoch_n_states": len(ids),
            })

    # E.segment drops 1-frame epochs (len < 2).  Those states were not given a
    # v3.1 policy: they fall back to structure-only (uniform) with zeros.
    all_zero_path = "epochs/all_structure.u8.z"
    (OUT / all_zero_path).write_bytes(zlib.compress(np.zeros((GH, GW), dtype=np.uint8).tobytes(), 9))
    covered_states = {r["state_index"] for r in state_rows}
    missing = []
    for si in range(len(snaps)):
        if si in covered_states:
            continue
        missing.append(si)
        state_rows.append({
            "state_index": si,
            "epoch_index": None,
            "mode": "uniform",
            "reason": "not in E.segment output (1-frame epoch) -> structure-only fallback",
            "route_grid_file": all_zero_path,
            "route_texture_slots": 0,
            "route_tex_frac": 0.0,
            "epoch_n_states": 0,
        })
    state_rows.sort(key=lambda r: r["state_index"])
    (OUT / "epochs.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in epoch_rows) + "\n",
        encoding="utf-8")
    (OUT / "states.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in state_rows) + "\n",
        encoding="utf-8")

    summary = {
        "source": "work/cmdj2/plane_capture/hrc_planes.bin -> 26 epochs via lr.epochs.segment",
        "policy": "lr.policy.build_policy v3.1 (flat/dynamic gate, bimodal lap_norm, e1/e3 guard, lumvar<=512, MIN_TEX_FRAC=0.05, 16->8 refine)",
        "epochs": len(epoch_rows),
        "states": len(state_rows),
        "route_epochs": [r["epoch_index"] for r in epoch_rows if r["mode"] == "route"],
        "route_states": [r["state_index"] for r in state_rows if r["mode"] == "route"],
        "missing_singleton_states": missing,
        "state_rows_total": len(state_rows),
        "uniform_epochs": sum(1 for r in epoch_rows if r["mode"] != "route"),
        "route_epoch_stats": [
            {k: r[k] for k in ("epoch_index", "state_indices", "ms_first", "ms_last", "eta",
                               "threshold", "tex_frac", "route_texture_slots",
                               "block_occurrences", "block_occurrences_any_texture",
                               "block_occurrences_all_texture", "block_occurrences_mixed_texture")}
            for r in epoch_rows if r["mode"] == "route"
        ],
    }
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
