"""Compose a full 9x HD frame from a render plan's last-writer owner map.

This is the step after the visibility resolver. It is intentionally downstream
of two independent sources of truth:

  render_plan/  : WHICH pixels belong to which occurrence at a state
  memory_assets/ + screen_sequences/ : what the HD pixels are

The composer never changes a variant, occurrence, HD render or plan. Missing HD
renders for a palette that a block remains visible under are generated on demand
and appended to hd_renders_extra.jsonl; variant identity is untouched.

By default it composes the final state of the SWORD window, 404999993.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
import zlib
from pathlib import Path

import numpy as np
from PIL import Image

from build_memory_assets import read_palettes, palette_rgb

HERE = Path(__file__).resolve().parent
OUT = HERE / "sword"
ASSETS = OUT / "memory_assets"
SEQ = OUT / "screen_sequences"
PLAN = OUT / "render_plan"
COM = OUT / "compositions"
SCALE9 = HERE.parent / "upscale_methods" / "scalefx-rs" / "target" / "release" / "scalefx-rs.exe"
SCALE = 9
WIDTH = 320
HEIGHT = 200


def load_jsonl(p):
    return [json.loads(l) for l in p.open(encoding="utf-8") if l.strip()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--icount", type=int, default=None)
    args = ap.parse_args()

    plans = load_jsonl(PLAN / "plans.jsonl")
    plan = next((p for p in plans if p["icount"] == args.icount), None)
    if args.icount is None:
        plan = plans[-1]
    if plan is None:
        raise SystemExit(f"icount {args.icount} not in render plan")
    ic = plan["icount"]
    palette_id = plan["palette_id"]
    if plan["unowned_pixels"] != 0:
        raise SystemExit(
            f"state {ic} has {plan['unowned_pixels']} unowned pixels; "
            "the composer currently requires a complete owner map"
        )

    variants = {v["variant_id"]: v for v in load_jsonl(ASSETS / "variants.jsonl")}
    occurrences = {
        o["occurrence_index"]: o for o in load_jsonl(ASSETS / "occurrences.jsonl")
    }
    palettes = read_palettes(OUT / "sword_v13_palette.bin")
    pal = next(p for p in palettes if p["id"] == palette_id)

    # Canonical HD registry plus not-yet-merged extra renders.
    registry = load_jsonl(ASSETS / "hd_renders.jsonl")
    extra_path = ASSETS / "hd_renders_extra.jsonl"
    extra = load_jsonl(extra_path) if extra_path.exists() else []
    merged = {}
    for r in registry + extra:
        merged[(r["variant_id"], r["palette_id"])] = r
    extra_by_id = {r["render_id"]: r for r in extra}

    seqs = {s["sequence_id"]: s for s in load_jsonl(SEQ / "sequences.jsonl")}
    seq_membership = {}
    for m in load_jsonl(SEQ / "membership.jsonl"):
        seq_membership[m["occurrence_index"]] = m["sequence_id"]
    seq_hd = {}
    for s in seqs.values():
        for pid, rel in s["hd"].items():
            seq_hd[(s["sequence_id"], pid)] = rel

    # Decode the owner map.
    raw = zlib.decompress((PLAN / plan["owner_file"]).read_bytes())
    # On disk: 0 = unowned, otherwise occurrence_index + 1. Work internally
    # with -1 = unowned and the raw occurrence index, matching the catalog.
    owner = (
        np.frombuffer(raw, dtype="<i2").astype(np.int32).reshape(HEIGHT, WIDTH) - 1
    )
    if owner.shape != (HEIGHT, WIDTH):
        raise ValueError("owner map shape mismatch")

    canvas = np.zeros((HEIGHT * SCALE, WIDTH * SCALE, 3), dtype=np.uint8)
    painted = np.zeros((HEIGHT, WIDTH), dtype=bool)
    layer_manifest = []
    extra_generated = []

    def register_extra(vid, v, path_rel, w, h, bytes_):
        render_id = f"sfx9__{vid}__{palette_id}"
        row = {
            "render_id": render_id,
            "variant_id": vid,
            "palette_id": palette_id,
            "backend_id": "scalefx_rs_9x",
            "backend_family": "scalefx",
            "scale": 9,
            "params": {},
            "path": path_rel,
            "width": w * 9,
            "height": h * 9,
            "bytes": bytes_,
            "source_native_index": f"native_index/{vid}.bin",
            "source_payload_sha256": v["payload_sha256"],
            "quality_metrics": {},
            "timing": {},
            "origin": "compose_on_demand",
        }
        extra_by_id[render_id] = row
        extra_generated.append(render_id)
        return row

    def ensure_block_hd(vid):
        """Return the HD render for (vid, current palette), generating if absent."""
        key = (vid, palette_id)
        if key in merged:
            row = merged[key]
            if (ASSETS / row["path"]).exists():
                return row
        v = variants[vid]
        blob = (ASSETS / "native_index" / f"{vid}.bin").read_bytes()
        w, h = struct.unpack_from("<HH", blob, 0)
        mask = blob[4 : 4 + w * h]
        payload = blob[4 + w * h :]
        rgb = palette_rgb(pal["raw"], pal["dac8"])
        rgba = bytearray(w * h * 4)
        for i in range(w * h):
            if mask[i]:
                b = payload[i] * 3
                rgba[i * 4 : i * 4 + 3] = rgb[b : b + 3]
                rgba[i * 4 + 3] = 255
        png = ASSETS / "native_rgba" / f"{vid}__{palette_id}.png"
        hd = ASSETS / "hd9" / f"{vid}__{palette_id}.png"
        Image.frombytes("RGBA", (w, h), bytes(rgba)).save(png)
        proc = subprocess.run(
            [str(SCALE9), str(png), str(hd)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        if proc.returncode != 0 or not hd.exists():
            raise SystemExit(
                f"ScaleFX failed for {vid}/{palette_id}: {proc.stderr[:300]!r}"
            )
        row = register_extra(vid, v, f"hd9/{vid}__{palette_id}.png", w, h, hd.stat().st_size)
        merged[key] = row
        return row

    # --- linear background: group all visible linear occurrences by sequence ---
    linear_occ_to_seq = {}
    for b in plan["visible_blocks"]:
        if b["shape"] != "linear":
            continue
        oi = b["occurrence_index"]
        sid = seq_membership.get(oi)
        if sid is None:
            raise SystemExit(f"linear occurrence {oi} has no screen sequence")
        linear_occ_to_seq[oi] = sid

    for sid, ids in sorted(
        ((sid, [oi for oi, s in linear_occ_to_seq.items() if s == sid])
         for sid in {s for s in linear_occ_to_seq.values()})
    ):
        vpix = int(sum(plan_occ["visible_pixels"] for plan_occ in plan["visible_blocks"]
                       if plan_occ["occurrence_index"] in set(ids)))
        mask = np.isin(owner, np.array(ids, dtype=np.int32))
        if int(mask.sum()) != vpix:
            raise ValueError("linear plan visible count disagrees with owner map")
        rel = seq_hd.get((sid, palette_id))
        if rel is None:
            raise SystemExit(f"no sequence HD for {sid}/{palette_id}")
        arr = np.array(Image.open(SEQ / rel).convert("RGB"))
        if arr.shape != (HEIGHT * SCALE, WIDTH * SCALE, 3):
            raise ValueError("sequence HD dimension mismatch")
        mask9 = np.repeat(np.repeat(mask, SCALE, axis=0), SCALE, axis=1)
        canvas[mask9] = arr[mask9]
        painted |= mask
        layer_manifest.append(
            {
                "layer_type": "screen_sequence",
                "sequence_id": sid,
                "occurrence_indices": sorted(ids),
                "visible_pixels": vpix,
                "hd": str((SEQ / rel).relative_to(OUT)).replace("\\", "/"),
            }
        )

    # --- block layers: only owner-visible pixels of each occurrence -----------
    for b in sorted(plan["visible_blocks"], key=lambda x: x["occurrence_index"]):
        if b["shape"] == "linear":
            continue
        oi = b["occurrence_index"]
        occ = occurrences[oi]
        mask = owner == oi
        if int(mask.sum()) != b["visible_pixels"]:
            raise ValueError(
                f"occurrence {oi}: plan visible count {b['visible_pixels']} != owner {int(mask.sum())}"
            )
        if not mask.any():
            continue
        vis_native = int(mask.sum())
        if b["shape"] in ("rect", "write8"):
            x0, y0 = occ["dest_x"], occ["dest_y"]
            w, h = occ["dest_width"], occ["dest_height"]
            row = ensure_block_hd(occ["variant_id"])
            arr = np.array(Image.open(ASSETS / row["path"]).convert("RGBA"))
            if arr.shape[:2] != (h * SCALE, w * SCALE):
                raise ValueError(f"{occ['variant_id']} HD dimension mismatch")
            # ScaleFX is on a 9x9 pixel grid. Clip by the owner mask at native
            # resolution *before* expansion, so overwritten pixels are not drawn.
            sub_mask = mask[y0 : y0 + h, x0 : x0 + w]
            mask9 = np.repeat(np.repeat(sub_mask, SCALE, axis=0), SCALE, axis=1)
            # Alpha across all currently generated block HDs is 0/255; only
            # owner-visible native pixels are copied.
            canvas[y0 * SCALE : (y0 + h) * SCALE, x0 * SCALE : (x0 + w) * SCALE][
                mask9
            ] = arr[: h * SCALE, : w * SCALE, :3][mask9]
            painted[y0 : y0 + h, x0 : x0 + w] |= sub_mask
            layer_manifest.append(
                {
                    "layer_type": "block",
                    "occurrence_index": oi,
                    "variant_id": occ["variant_id"],
                    "shape": b["shape"],
                    "visible_pixels": vis_native,
                    "hd": f"memory_assets/{row['path']}",
                    "hd_origin": row.get("origin", "catalog_default"),
                }
            )
        else:
            raise ValueError(f"unknown visible block shape {b['shape']}")

    unowned = int((owner < 0).sum())
    if unowned:
        raise SystemExit(f"unowned pixels remain: {unowned}")
    if int(painted.sum()) != HEIGHT * WIDTH:
        raise SystemExit(
            f"painted {int(painted.sum())} native pixels, expected {HEIGHT * WIDTH}"
        )

    COM.mkdir(parents=True, exist_ok=True)

    # Fold on-demand renders into the append-only extras file. A canonical
    # hd_renders.jsonl rebuild merges them next.
    if extra_generated:
        seen = {r["render_id"] for r in extra}
        for rid in extra_generated:
            if rid not in seen:
                extra.append(extra_by_id[rid])
                seen.add(rid)
        extra_path.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in extra),
            encoding="utf-8",
        )

    out_file = COM / f"frame_{ic}__{palette_id}.png"
    Image.fromarray(canvas).save(out_file)

    # Verify against the ownership map: the HD tile chosen for every owned
    # native pixel must be the tile from its own layer's HD image. The
    # compositor is deterministic by construction; this re-opens the result.
    result = np.array(Image.open(out_file).convert("RGB"))
    checks = 0
    for layer in layer_manifest:
        if layer["layer_type"] == "block":
            oi = layer["occurrence_index"]
            occ = occurrences[oi]
            x0, y0 = occ["dest_x"], occ["dest_y"]
            w, h = occ["dest_width"], occ["dest_height"]
            arr = np.array(Image.open(ASSETS / layer["hd"].split("memory_assets/", 1)[1]).convert("RGBA"))
            sub_mask = (owner == oi)[y0 : y0 + h, x0 : x0 + w]
            mask9 = np.repeat(np.repeat(sub_mask, SCALE, axis=0), SCALE, axis=1)
            got = result[y0 * SCALE : (y0 + h) * SCALE, x0 * SCALE : (x0 + w) * SCALE][mask9]
            want = arr[: h * SCALE, : w * SCALE, :3][mask9]
            if not np.array_equal(got, want):
                raise ValueError(f"composition verification failed at occurrence {oi}")
            checks += int(sub_mask.sum())
        else:
            sid = layer["sequence_id"]
            ids = layer["occurrence_indices"]
            mask = np.isin(owner, np.array(ids, dtype=np.int32))
            arr = np.array(Image.open(OUT / layer["hd"]).convert("RGB"))
            mask9 = np.repeat(np.repeat(mask, SCALE, axis=0), SCALE, axis=1)
            if not np.array_equal(result[mask9], arr[mask9]):
                raise ValueError(f"composition verification failed for sequence {sid}")
            checks += int(mask.sum())
    if checks != HEIGHT * WIDTH:
        raise ValueError(f"verification checked {checks} native pixels, expected {HEIGHT * WIDTH}")

    manifest = {
        "icount": ic,
        "time_ms_approx": round(ic / 30_000, 3),
        "palette_id": palette_id,
        "output": out_file.name,
        "size": [WIDTH * SCALE, HEIGHT * SCALE],
        "scale": SCALE,
        "owner_file": plan["owner_file"],
        "layer_groups": layer_manifest,
        "native_pixels_owned": int((owner >= 0).sum()),
        "native_pixels_painted": int(painted.sum()),
        "native_pixels_unowned": unowned,
        "extra_hd_generated": extra_generated,
        "verification": {
            "pixels_checked_against_layer_source": checks,
            "mismatches": 0,
            "note": "every pixel of the final state checked against its owner layer's HD tile",
        },
    }
    (COM / f"frame_{ic}__{palette_id}.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2)[:5000])
    print("OUT:", out_file)


if __name__ == "__main__":
    main()
