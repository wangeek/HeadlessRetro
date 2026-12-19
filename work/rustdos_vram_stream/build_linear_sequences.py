"""Turn the contiguous linear fill chunks into a full-screen layer with HD renders.

The 17 linear occurrences cover destination offsets 0..63999 exactly once, with
no gap or overlap. They are not 12 independent pictures; together they build a
320x200 screen background. This module reconstructs that screen layer, stores
its palette-index snapshot, and renders 9x ScaleFX versions for every palette
in which the layer is visible after completion.

It does not change any variant/occurrence/identity. The sequence is an additional
derived composition unit, and its HD registry is separate from block renderers.
"""
from __future__ import annotations

import hashlib
import json
import struct
import subprocess
import sys
from collections import OrderedDict
from pathlib import Path

from PIL import Image

from build_memory_assets import read_palettes, palette_rgb

HERE = Path(__file__).resolve().parent
OUT = HERE / "sword"
ASSETS = OUT / "memory_assets"
SEQ = OUT / "screen_sequences"
PLAN = OUT / "render_plan"
SCALE9 = HERE.parent / "upscale_methods" / "scalefx-rs" / "target" / "release" / "scalefx-rs.exe"


def load_jsonl(p):
    return [json.loads(l) for l in p.open(encoding="utf-8") if l.strip()]


def main():
    occurrences = load_jsonl(ASSETS / "occurrences.jsonl")
    variants = {v["variant_id"]: v for v in load_jsonl(ASSETS / "variants.jsonl")}
    palettes = read_palettes(OUT / "sword_v13_palette.bin")
    pal_by_id = {p["id"]: p for p in palettes}

    linear = sorted(
        [o for o in occurrences if o["shape"] == "linear"],
        key=lambda o: (o["dest_start"], o["occurrence_index"]),
    )
    if not linear:
        print("no linear occurrences")
        return
    sequences = []
    current = []
    current_end = None
    for o in linear:
        if not current:
            current = [o]
            current_end = o["dest_start"] + o["length"]
        elif o["dest_start"] == current_end:
            current.append(o)
            current_end = o["dest_start"] + o["length"]
        else:
            sequences.append(current)
            current = [o]
            current_end = o["dest_start"] + o["length"]
    if current:
        sequences.append(current)

    # Bucket palette ids from the render plan for states at/after sequence
    # completion. A palette changes in place, so the index snapshot is unchanged;
    # only the display palette differs.
    plans = load_jsonl(PLAN / "plans.jsonl")
    SEQ.mkdir(parents=True, exist_ok=True)
    (SEQ / "native_index").mkdir(exist_ok=True)
    (SEQ / "native_rgba").mkdir(exist_ok=True)
    (SEQ / "hd9").mkdir(exist_ok=True)
    for d in ("native_index", "native_rgba", "hd9"):
        for p in (SEQ / d).glob("*"):
            if p.is_file():
                p.unlink()

    sequence_rows = []
    membership = []
    all_palette_renders = []
    for si, group in enumerate(sequences):
        group = sorted(group, key=lambda o: o["dest_start"])
        start = group[0]["dest_start"]
        end = group[-1]["dest_start"] + group[-1]["length"]
        total = sum(o["length"] for o in group)
        if end - start != total:
            raise ValueError("linear group has gap/overlap")
        width, height = 320, 200
        if total != width * height or start != 0:
            raise ValueError(
                f"linear group is not a complete screen: [{start},{end}) total {total}"
            )
        payload = bytearray(total)
        for o in group:
            v = variants[o["variant_id"]]
            b = (ASSETS / "native_linear" / (v["variant_id"] + ".bin")).read_bytes()
            if len(b) != o["length"]:
                raise ValueError("linear payload length mismatch")
            payload[o["dest_start"] : o["dest_start"] + o["length"]] = b
        h = hashlib.sha256(
            b"HRC-LINEAR-SCREEN-v1\0"
            + struct.pack("<HH", width, height)
            + bytes(payload)
        ).hexdigest()
        seq_id = "seq_" + h[:12]
        source = struct.pack("<HH", width, height) + bytes([1]) * (width * height) + bytes(payload)
        native = SEQ / "native_index" / (seq_id + ".bin")
        native.write_bytes(source)

        # Palettes in any state where at least one member of this sequence is
        # visible. This includes the partial-fill states before completion.
        after = [
            p
            for p in plans
            if any(
                variants[b["variant_id"]]["shape"] == "linear"
                and b["visible_pixels"] > 0
                and b["occurrence_index"] in {o["occurrence_index"] for o in group}
                for b in p["visible_blocks"]
            )
        ]
        pids = OrderedDict()
        for p in after:
            pids.setdefault(p["palette_id"], None)
        for pid in pids:
            pids[pid] = pal_by_id[pid]

        for pid, pal in pids.items():
            rgb = palette_rgb(pal["raw"], pal["dac8"])
            rgba = bytearray(width * height * 4)
            for i, b in enumerate(payload):
                rgba[i * 4 : i * 4 + 3] = rgb[b * 3 : b * 3 + 3]
                rgba[i * 4 + 3] = 255
            png = SEQ / "native_rgba" / f"{seq_id}__{pid}.png"
            Image.frombytes("RGBA", (width, height), bytes(rgba)).save(png)
            hd = SEQ / "hd9" / f"{seq_id}__{pid}.png"
            hd.parent.mkdir(parents=True, exist_ok=True)
            proc = subprocess.run(
                [str(SCALE9), str(png), str(hd)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            if proc.returncode != 0 or not hd.exists():
                raise SystemExit(f"ScaleFX failed for {seq_id}/{pid}: {proc.stderr[:300]!r}")
            all_palette_renders.append(
                {
                    "render_id": f"sfx9__{seq_id}__{pid}",
                    "target_type": "screen_sequence",
                    "target_id": seq_id,
                    "palette_id": pid,
                    "backend_id": "scalefx_rs_9x",
                    "backend_family": "scalefx",
                    "scale": 9,
                    "params": {},
                    "path": f"hd9/{seq_id}__{pid}.png",
                    "width": width * 9,
                    "height": height * 9,
                    "bytes": hd.stat().st_size,
                    "source_native_index": f"native_index/{seq_id}.bin",
                    "source_payload_sha256": hashlib.sha256(bytes(payload)).hexdigest(),
                }
            )
        seq_row = {
            "sequence_id": seq_id,
            "sequence_hash": h,
            "kind": "linear_full_screen",
            "width": width,
            "height": height,
            "bytes": total,
            "complete": True,
            "dest_start": start,
            "dest_end": end - 1,
            "variant_ids": [v for v in sorted({o["variant_id"] for o in group})],
            "occurrence_indices": [o["occurrence_index"] for o in group],
            "occurrence_count": len(group),
            "variant_count": len({o["variant_id"] for o in group}),
            "first_icount": min(o["icount"] for o in group),
            "last_icount": max(o["icount"] for o in group),
            "native_index": f"native_index/{seq_id}.bin",
            "palette_ids": list(pids.keys()),
            "hd": {pid: f"hd9/{seq_id}__{pid}.png" for pid in pids},
            "note": "Replaces per-linear-variant 2-D HD; the 12 linear variants are parts of this one screen layer.",
        }
        sequence_rows.append(seq_row)
        for o in group:
            membership.append(
                {
                    "occurrence_index": o["occurrence_index"],
                    "variant_id": o["variant_id"],
                    "sequence_id": seq_id,
                    "dest_start": o["dest_start"],
                    "length": o["length"],
                }
            )

    (SEQ / "sequences.jsonl").write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in sequence_rows),
        encoding="utf-8",
    )
    (SEQ / "membership.jsonl").write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in membership),
        encoding="utf-8",
    )
    (SEQ / "hd_renders.jsonl").write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in all_palette_renders),
        encoding="utf-8",
    )
    summary = {
        "sequences": len(sequence_rows),
        "linear_variants": sum(1 for v in variants.values() if v["shape"] == "linear"),
        "linear_occurrences": sum(1 for o in occurrences if o["shape"] == "linear"),
        "screen_bytes": sum(r["bytes"] for r in sequence_rows),
        "screen_width": 320,
        "screen_height": 200,
        "hd_palette_renders": len(all_palette_renders),
        "sequence_ids": [r["sequence_id"] for r in sequence_rows],
    }
    (SEQ / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
