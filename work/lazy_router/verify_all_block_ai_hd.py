"""Verify hd_ai8_all: 558 assets, 308 composed states, files/hashes and
exact equality of the 11 route states to the earlier palette-keyed subset."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
B = ROOT / "work/cmdj2/planar_block_assets"
ALL = B / "hd_ai8_all"
OLD = B / "hd_ai8"


def main():
    errors = []
    assets = [json.loads(l) for l in (ALL / "asset_index.jsonl").open(encoding="utf-8")]
    if len(assets) != 558:
        errors.append(f"asset count {len(assets)}")
    for r in assets:
        p = (ALL / ("assets" if r["kind"] == "block" else "baselines")) / r["asset_file"]
        if not p.exists():
            errors.append("missing " + r["asset_file"]); continue
        if p.stat().st_size != r["asset_bytes"]:
            errors.append("bytes " + r["asset_file"])
        im = Image.open(p)
        if im.size != (r["asset_width"], r["asset_height"]):
            errors.append(f"size {r['asset_file']}")
        if im.mode != "RGB":
            errors.append(f"mode {r['asset_file']}")

    states = [json.loads(l) for l in (ALL / "state_index.jsonl").open(encoding="utf-8")]
    if len(states) != 308 or sorted(r["state_index"] for r in states) != list(range(308)):
        errors.append("state rows")
    for r in states:
        p = ALL / r["state_file"]
        if not p.exists():
            errors.append("missing state " + r["state_file"]); continue
        if p.stat().st_size != r["bytes"]:
            errors.append("state bytes " + r["state_file"])
        if hashlib.sha256(p.read_bytes()).hexdigest() != r["sha256"]:
            errors.append("state sha " + r["state_file"])
        if Image.open(p).size != (2560, 1600):
            errors.append("state size " + r["state_file"])

    # previous 11 route states must be exactly reproduced by the all-state colour-sig cache
    old_by_si = {r["state_index"]: r for r in map(json.loads, (OLD / "state_index.jsonl").open(encoding="utf-8"))}
    same = []
    for si in (282, 283, 284, 285, 286, 287, 303, 304, 305, 306, 307):
        a = (ALL / "states" / f"state_{si:04d}_ai8.png").read_bytes()
        b_old = (OLD / "states" / f"state_{si:04d}_hd8.png").read_bytes()
        same.append((si, a == b_old))
    if not all(x[1] for x in same):
        errors.append("route old mismatch " + str([x for x in same if not x[1]]))

    res = {
        "assets_checked": len(assets), "states_checked": len(states),
        "errors": errors[:30], "error_count": len(errors),
        "route_states_equal_to_palette_keyed_subset": {str(k): v for k, v in same},
        "state_event_references": sum(r["block_events"] for r in states),
        "states_with_baseline_pixels": sum(1 for r in states if r["baseline_key"] is not None),
    }
    (ALL / "verification.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
