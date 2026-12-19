"""Build last-writer visibility plans for the HD render path.

This is deliberately a *separate* layer from the memory asset catalog:

  asset catalog (variants.jsonl / occurrences.jsonl / hd9/*) is read-only here
  render_plan/ is a derived optimization for deciding what is visible at a state

It never removes or rewrites a variant or occurrence. A variant that is fully
overwritten in every state is still in the catalog. Occurrences are provenance
records, not draw commands; this resolver folds the ordered stream into a
per-pixel final owner for each requested state.

Outputs (under sword/render_plan/):
  plans.jsonl                  one plan per unique state icount in the window
  owners/<icount>.i16.z        zlib-compressed i16le[64000] (occ_index + 1, 0=unowned)
  summary.json                 aggregate saving + coverage checks
"""
from __future__ import annotations

import bisect
import collections
import json
import struct
import zlib
from pathlib import Path

from build_memory_assets import read_json_rows, read_stream, read_palettes

HERE = Path(__file__).resolve().parent
OUT = HERE / "sword"
CATALOG = OUT / "memory_assets"
PLAN = OUT / "render_plan"
WINDOW_START = 180_000_000
WINDOW_END = 405_000_000
CYC_PER_MS = 30_000


def load_jsonl(p):
    return [json.loads(l) for l in p.open(encoding="utf-8") if l.strip()]


def main():
    rows = read_json_rows(OUT / "sword_v13.jsonl")
    stream, _ = read_stream(OUT / "sword_v13_vram.bin")
    palettes = read_palettes(OUT / "sword_v13_palette.bin")
    occurrences = load_jsonl(CATALOG / "occurrences.jsonl")
    variants = {v["variant_id"]: v for v in load_jsonl(CATALOG / "variants.jsonl")}

    # Catalog indices are immutable identifiers referenced by the plan; the
    # resolver never edits the files that define them.
    occ_by_idx = {o["occurrence_index"]: o for o in occurrences}
    by_ic = collections.defaultdict(list)
    for o in occurrences:
        by_ic[o["icount"]].append(o)

    # Palette in force at each state (same lookup rule as the catalog builder).
    pal_ics = [p["icount"] for p in palettes]

    def palette_for(ic):
        j = bisect.bisect_right(pal_ics, ic) - 1
        return palettes[j]

    state_ics = sorted({r["icount"] for r in rows if WINDOW_START <= r["icount"] <= WINDOW_END})
    state_index = {}
    for i, r in enumerate(rows):
        state_index.setdefault(r["icount"], i)

    PLAN.mkdir(parents=True, exist_ok=True)
    (PLAN / "owners").mkdir(exist_ok=True)
    for p in (PLAN / "owners").glob("*.i16.z"):
        p.unlink()

    owner = [-1] * 64000
    plans = []
    totals = {
        "states": len(state_ics),
        "states_with_occurrences": 0,
        "state_input_mask_pixels": 0,
        "state_surviving_pixels": 0,
        "state_removed_pixels": 0,
        "state_with_surviving_overwrite": 0,
        "occurrence_refs_total": 0,
        "occurrence_refs_visible": 0,
    }
    all_ev_mapped = 0

    for ic in state_ics:
        ev = stream.get(ic, [])
        state_occs = sorted(by_ic.get(ic, []), key=lambda x: x["occurrence_index"])
        copies = [o for o in state_occs if o["shape"] in ("rect", "linear")]
        writes = [o for o in state_occs if o["shape"] == "write8"]
        if len(writes) > 1:
            raise ValueError(f"state {ic}: multiple write8 occurrences")
        ci = 0
        crem = copies[0]["copy_ops"] if copies else 0
        wrem = writes[0]["write_ops"] if writes else 0
        for e in ev:
            if e[0] == 1:
                if not writes or wrem <= 0:
                    raise ValueError(f"state {ic}: Store8 without write8 occurrence")
                oi = writes[0]["occurrence_index"]
                owner[e[1]] = oi
                wrem -= 1
            elif e[0] == 2:
                if ci >= len(copies) or crem <= 0:
                    raise ValueError(f"state {ic}: Copy without copy occurrence")
                o = copies[ci]
                oi = o["occurrence_index"]
                _, src, dst, ln, h = e
                for k in range(ln):
                    owner[dst + k] = oi
                crem -= 1
                if crem == 0:
                    ci += 1
                    crem = copies[ci]["copy_ops"] if ci < len(copies) else 0
            elif e[0] == 3:
                raise ValueError(f"state {ic}: Fill events are outside this mode-13 stream")
            all_ev_mapped += 1
        if ci != len(copies) or (writes and wrem != 0):
            raise ValueError(
                f"state {ic}: occurrence event mapping mismatch: copies {ci}/{len(copies)}, "
                f"remaining write8 ops {wrem}"
            )

        cnt = collections.Counter(owner)
        unowned = cnt.pop(-1, 0)
        visible = []
        for oi, n in sorted(cnt.items()):
            o = occ_by_idx[oi]
            v = variants[o["variant_id"]]
            total = o.get("covered_pixels", o.get("length"))
            if v["shape"] == "linear":
                total = o["length"]
            visible.append(
                {
                    "occurrence_index": oi,
                    "variant_id": o["variant_id"],
                    "shape": v["shape"],
                    "width": v["width"],
                    "height": v["height"],
                    "visible_pixels": n,
                    "occurrence_covered_pixels": total,
                    "visible_ratio": round(n / total, 6) if total else None,
                    "dest_bbox": o.get("dest_bbox")
                    or [o.get("dest_start"), o.get("dest_start", 0) + o.get("length", 0) - 1],
                }
            )

        # Which pixels from *this state's* occurrences survive the state?
        input_pixels = 0
        surviving = 0
        for o in state_occs:
            n_total = (
                o["covered_pixels"] if o["shape"] in ("rect", "write8") else o["length"]
            )
            input_pixels += n_total
            n_surv = cnt.get(o["occurrence_index"], 0)
            surviving += n_surv
        if state_occs:
            totals["states_with_occurrences"] += 1
            totals["state_input_mask_pixels"] += input_pixels
            totals["state_surviving_pixels"] += surviving
            totals["state_removed_pixels"] += input_pixels - surviving
            if surviving < input_pixels:
                totals["state_with_surviving_overwrite"] += 1
            totals["occurrence_refs_total"] += len(state_occs)
            totals["occurrence_refs_visible"] += sum(
                1 for o in state_occs if cnt.get(o["occurrence_index"], 0) > 0
            )

        pal = palette_for(ic)
        owners_file = f"owners/{ic}.i16.z"
        # Stored convention: 0 = unowned, occurrence_index + 1 otherwise.
        raw_owner = struct.pack("<64000h", *[x + 1 for x in owner])
        (PLAN / owners_file).write_bytes(zlib.compress(raw_owner, 6))

        plan = {
            "icount": ic,
            "time_ms_approx": round(ic / CYC_PER_MS, 3),
            "state_index": state_index.get(ic),
            "palette_id": pal["id"],
            "palette_icount": pal["icount"],
            "owner_file": owners_file,
            "owner_format": "zlib(i16le[64000]); value = occurrence_index + 1; 0 = unowned relative to this run",
            "unowned_pixels": unowned,
            "owned_pixels": 64000 - unowned,
            "visible_blocks": visible,
            "state_input_mask_pixels": input_pixels,
            "state_surviving_pixels": surviving,
            "state_removed_pixels": input_pixels - surviving,
        }
        plans.append(plan)

    # Cross-check against the catalog's independent numbers: total input mask
    # pixels = sum of every occurrence mask; removed = earlier union measure.
    all_mask = sum(
        o["covered_pixels"] if o["shape"] in ("rect", "write8") else o["length"]
        for o in occurrences
    )
    if totals["state_input_mask_pixels"] != all_mask:
        raise ValueError(
            f"input pixel total mismatch: {totals['state_input_mask_pixels']} vs catalog {all_mask}"
        )
    if totals["state_surviving_pixels"] + totals["state_removed_pixels"] != all_mask:
        raise ValueError("surviving + removed != input")
    if all_ev_mapped != sum(len(ev) for ic, ev in stream.items() if WINDOW_START <= ic <= WINDOW_END):
        raise ValueError("not all stream events were visited")

    complete = [p["icount"] for p in plans if p["unowned_pixels"] == 0]
    summary = {
        "window_icount": [WINDOW_START, WINDOW_END],
        "states_planned": len(plans),
        "states_with_occurrences": totals["states_with_occurrences"],
        "stream_events_mapped": all_ev_mapped,
        "catalog_total_input_mask_pixels": all_mask,
        "state_surviving_pixels": totals["state_surviving_pixels"],
        "state_removed_overwritten_pixels": totals["state_removed_pixels"],
        "removed_fraction_of_input_mask_pixels": round(
            totals["state_removed_pixels"] / all_mask, 6
        ),
        "states_with_any_overwrite": totals["state_with_surviving_overwrite"],
        "occurrence_refs_total": totals["occurrence_refs_total"],
        "occurrence_refs_visible": totals["occurrence_refs_visible"],
        "first_complete_state_icount": complete[0] if complete else None,
        "last_state_unowned_pixels": plans[-1]["unowned_pixels"] if plans else None,
        "notes": [
            "plans only cover owners from occurrences catalogued in this run's window",
            "unowned_pixels early in the window = pixels last written before the window or not covered by a catalog block",
            "visible_blocks include persistent owners; state_input/surviving fields measure the current state's writes only",
        ],
    }
    (PLAN / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (PLAN / "plans.jsonl").open("w", encoding="utf-8") as f:
        for p in plans:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
