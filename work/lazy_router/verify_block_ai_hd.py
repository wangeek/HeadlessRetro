"""Verify the cached CMDJ2 block AI8 assets and composed states."""
from __future__ import annotations

import hashlib
import json
import zlib
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BLK = ROOT / "work/cmdj2/planar_block_assets"
OUT = BLK / "hd_ai8"
TILE = ROOT / "work/cmdj2/planar_tile_assets"
TS, SCALE = 8, 8


def main():
    assets = {}
    for line in (OUT / "asset_index.jsonl").open(encoding="utf-8"):
        r = json.loads(line); assets[r["cache_key"]] = r
    errors = []
    for key, r in assets.items():
        p = OUT / "assets" / r["asset_file"]
        if not p.exists():
            errors.append("missing " + r["asset_file"]); continue
        im = Image.open(p)
        exp = (r["native_width"] * 8, r["native_height"] * 8)
        if im.size != exp:
            errors.append(f"size {r['asset_file']} {im.size} != {exp}")
        if im.mode != "RGB":
            errors.append(f"mode {r['asset_file']} {im.mode}")
        if not r.get("used_from_disk_cache", False):
            errors.append("asset_index flag not cached after rerun: " + key)

    occ = [json.loads(l) for l in (BLK / "block_occurrences.jsonl").open(encoding="utf-8")]
    plans = [json.loads(l) for l in (BLK / "render_plan/plans.jsonl").open(encoding="utf-8")]
    state_rows = {r["state_index"]: r for r in map(json.loads, (OUT / "state_index.jsonl").open(encoding="utf-8"))}
    initial = {r["state_index"]: r for r in map(json.loads, (OUT / "state_index_initial.jsonl").open(encoding="utf-8"))}
    pstate = {}
    # validate state hashes, recompute each state from assets + owner
    for si, row in state_rows.items():
        sp = OUT / row["state_file"]
        data = sp.read_bytes()
        if hashlib.sha256(data).hexdigest() != row["state_sha256"]:
            errors.append(f"state hash {si}")
        if row["state_sha256"] != initial[si]["state_sha256"]:
            errors.append(f"state changed after cache rerun {si}")
        im = np.asarray(Image.open(sp).convert("RGB"))
        if im.shape != (1600, 2560, 3):
            errors.append(f"state shape {si} {im.shape}")
        p = plans[si]["palette_id"]
        owner = np.frombuffer(zlib.decompress((BLK / "render_plan" / plans[si]["owner_file"]).read_bytes()),
                              dtype="<i2").reshape(25, 40)
        # rebuild from cache assets
        arr = np.zeros_like(im)
        for slot in range(1000):
            ov = int(owner.reshape(-1)[slot])
            if ov == 0:
                errors.append(f"owner0 at {si}"); continue
            ev = ov - 1; q = occ[ev]
            # find asset by (variant,palette) from index; build by reading cache_key derivation
            from hashlib import sha256
            key = sha256(("sfx9_to_lanczos2_then_swinir_s_x4_lightweight_img64|" + q["variant_id"] + "|" + p).encode()).hexdigest()[:24]
            a = globals().setdefault("_arrcache", {})
            if key not in a:
                a[key] = np.asarray(Image.open(OUT / "assets" / assets[key]["asset_file"]).convert("RGB"))
            y, x = divmod(slot, 40); ry = y - q["tile_y"]; rx = x - q["tile_x"]
            arr[y * 64:(y + 1) * 64, x * 64:(x + 1) * 64] = a[key][ry * 64:(ry + 1) * 64, rx * 64:(rx + 1) * 64]
        if not np.array_equal(arr, im):
            errors.append(f"recompose mismatch {si}")

    # optional comparison to full-frame same pipeline (state 307) from earlier run
    ff = ROOT / "work/ai_lab/results/swinir_probe/after_scalefx2/cmdj2_state0307__swinir_sfx2_x4_x8.png"
    ff_res = None
    if ff.exists():
        a = np.asarray(Image.open(OUT / "states/state_0307_hd8.png").convert("RGB")).astype(np.int16)
        b = np.asarray(Image.open(ff).convert("RGB")).astype(np.int16)
        d = np.abs(a - b)
        ff_res = {"mean_abs": round(float(d.mean()), 3), "max": int(d.max()),
                  "frac_gt8": round(float((d.max(axis=2) > 8).mean()), 5),
                  "frac_gt16": round(float((d.max(axis=2) > 16).mean()), 5)}
    result = {
        "assets_checked": len(assets),
        "state_checked": len(state_rows),
        "error_count": len(errors),
        "errors": errors[:30],
        "fullframe_comparison_state307": ff_res,
        "state_event_total": sum(r["visible_block_events"] for r in state_rows.values()),
        "cache_hits_from_earlier_states": sum(r["cache_hits_from_earlier_states"] for r in state_rows.values()),
        "note": "state 307 block-composed vs full-frame SFX2->SwinIR x4; diff is block-context boundary effect",
    }
    (OUT / "verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
