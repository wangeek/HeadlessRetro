"""Batch-compose every unique state in the render plan, including early baseline states.

For states with unowned pixels (window started mid-scene), the baseline is the
full 320x200 frame reconstructed from the stream up to that state, upscaled 9x
by the same HD backend. Owned pixels are then overlaid from their block/sequence
HD layer by the final-owner mask. States with unowned_pixels==0 need no baseline.

Everything remains layered:
  render_plan/   final-owner maps
  screen_sequences/ + memory_assets/   HD source data
  compositions/  outputs and per-state manifests
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
import time
import zlib
from pathlib import Path

import numpy as np
from PIL import Image

from build_memory_assets import (
    read_json_rows,
    read_stream,
    read_palettes,
    SourceContent,
    palette_rgb,
)

HERE = Path(__file__).resolve().parent
OUT = HERE / "sword"
ASSETS = OUT / "memory_assets"
SEQ = OUT / "screen_sequences"
PLAN = OUT / "render_plan"
COM = OUT / "compositions"
SCALE9 = HERE.parent / "upscale_methods" / "scalefx-rs" / "target" / "release" / "scalefx-rs.exe"
SCALE = 9
W, H = 320, 200


def load_jsonl(p):
    return [json.loads(l) for l in p.open(encoding="utf-8") if l.strip()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", type=int, default=None,
                    help="optional icount filter for a smoke test")
    args = ap.parse_args()
    only = set(args.only) if args.only else None

    plans = load_jsonl(PLAN / "plans.jsonl")
    plan_by_ic = {p["icount"]: p for p in plans}
    variants = {v["variant_id"]: v for v in load_jsonl(ASSETS / "variants.jsonl")}
    occurrences = {o["occurrence_index"]: o for o in load_jsonl(ASSETS / "occurrences.jsonl")}
    palettes = read_palettes(OUT / "sword_v13_palette.bin")
    pal_by_id = {p["id"]: p for p in palettes}
    rows = read_json_rows(OUT / "sword_v13.jsonl")
    stream, _ = read_stream(OUT / "sword_v13_vram.bin")
    content = SourceContent(OUT / "content")

    seqs = {s["sequence_id"]: s for s in load_jsonl(SEQ / "sequences.jsonl")}
    seq_membership = {
        m["occurrence_index"]: m["sequence_id"] for m in load_jsonl(SEQ / "membership.jsonl")
    }
    seq_hd = {}
    for s in seqs.values():
        for pid, rel in s["hd"].items():
            seq_hd[(s["sequence_id"], pid)] = rel

    extra_path = ASSETS / "hd_renders_extra.jsonl"
    extras = load_jsonl(extra_path) if extra_path.exists() else []
    extra_seen = {r["render_id"] for r in extras}
    merged = {}
    for r in load_jsonl(ASSETS / "hd_renders.jsonl") + extras:
        merged[(r["variant_id"], r["palette_id"])] = r

    COM.mkdir(parents=True, exist_ok=True)
    baseline_native = COM / "baselines" / "native"
    baseline_hd = COM / "baselines" / "hd9"
    baseline_native.mkdir(parents=True, exist_ok=True)
    baseline_hd.mkdir(parents=True, exist_ok=True)

    def ensure_block_hd(vid, pid):
        key = (vid, pid)
        row = merged.get(key)
        if row is not None and (ASSETS / row["path"]).exists():
            return row
        v = variants[vid]
        blob = (ASSETS / "native_index" / f"{vid}.bin").read_bytes()
        w, h = struct.unpack_from("<HH", blob, 0)
        mask = blob[4 : 4 + w * h]
        payload = blob[4 + w * h :]
        pal = pal_by_id[pid]
        rgb = palette_rgb(pal["raw"], pal["dac8"])
        rgba = bytearray(w * h * 4)
        for i in range(w * h):
            if mask[i]:
                b = payload[i] * 3
                rgba[i * 4 : i * 4 + 3] = rgb[b : b + 3]
                rgba[i * 4 + 3] = 255
        png = ASSETS / "native_rgba" / f"{vid}__{pid}.png"
        hd = ASSETS / "hd9" / f"{vid}__{pid}.png"
        Image.frombytes("RGBA", (w, h), bytes(rgba)).save(png)
        proc = subprocess.run(
            [str(SCALE9), str(png), str(hd)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        if proc.returncode != 0 or not hd.exists():
            raise RuntimeError(f"ScaleFX failed for {vid}/{pid}: {proc.stderr[:300]!r}")
        rid = f"sfx9__{vid}__{pid}"
        row = {
            "render_id": rid,
            "variant_id": vid,
            "palette_id": pid,
            "backend_id": "scalefx_rs_9x",
            "backend_family": "scalefx",
            "scale": 9,
            "params": {},
            "path": f"hd9/{vid}__{pid}.png",
            "width": w * SCALE,
            "height": h * SCALE,
            "bytes": hd.stat().st_size,
            "source_native_index": f"native_index/{vid}.bin",
            "source_payload_sha256": v["payload_sha256"],
            "quality_metrics": {},
            "timing": {},
            "origin": "compose_on_demand",
        }
        merged[key] = row
        if rid not in extra_seen:
            extra_seen.add(rid)
            extras.append(row)
            with extra_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row

    def ensure_baseline(rgb_arr):
        key = hashlib.sha256(rgb_arr.tobytes()).hexdigest()[:16]
        native = baseline_native / f"{key}.png"
        hd = baseline_hd / f"{key}.png"
        if not hd.exists():
            Image.fromarray(rgb_arr, "RGB").save(native)
            proc = subprocess.run(
                [str(SCALE9), str(native), str(hd)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            if proc.returncode != 0 or not hd.exists():
                raise RuntimeError(f"ScaleFX baseline failed for {key}: {proc.stderr[:300]!r}")
        return key, native, hd

    def rgb_lut(pid):
        pal = pal_by_id[pid]
        rgb = palette_rgb(pal["raw"], pal["dac8"])
        return np.frombuffer(rgb, dtype=np.uint8).reshape(256, 3)

    def compose_state(plan, buf):
        ic = plan["icount"]
        pid = plan["palette_id"]
        raw = zlib.decompress((PLAN / plan["owner_file"]).read_bytes())
        owner = np.frombuffer(raw, dtype="<i2").astype(np.int32).reshape(H, W) - 1
        if int((owner < 0).sum()) != plan["unowned_pixels"]:
            raise ValueError(f"owner/unowned mismatch at {ic}")

        layer_manifest = []
        baseline_info = None

        if plan["unowned_pixels"] > 0:
            lut = rgb_lut(pid)
            rgb = lut[np.frombuffer(buf, dtype=np.uint8).reshape(H, W)]
            bkey, native, hd = ensure_baseline(rgb)
            base_arr = np.array(Image.open(hd).convert("RGB"))
            if base_arr.shape != (H * SCALE, W * SCALE, 3):
                raise ValueError("baseline HD size mismatch")
            canvas = base_arr.copy()
            painted = owner < 0
            baseline_info = {
                "baseline_key": bkey,
                "baseline_hd": str(hd.relative_to(OUT)).replace("\\", "/"),
                "unowned_pixels": int((owner < 0).sum()),
            }
        else:
            canvas = np.zeros((H * SCALE, W * SCALE, 3), dtype=np.uint8)
            painted = np.zeros((H, W), dtype=bool)

        # linear background sequence(s)
        occ_to_seq = {}
        for b in plan["visible_blocks"]:
            if b["shape"] == "linear":
                sid = seq_membership.get(b["occurrence_index"])
                if sid is None:
                    raise ValueError(f"linear occurrence {b['occurrence_index']} has no sequence")
                occ_to_seq[b["occurrence_index"]] = sid
        by_sid = {}
        for oi, sid in occ_to_seq.items():
            by_sid.setdefault(sid, []).append(oi)
        for sid, ids in sorted(by_sid.items()):
            rel = seq_hd.get((sid, pid))
            if rel is None:
                raise ValueError(f"no sequence HD for {sid}/{pid}")
            vpix = sum(
                b["visible_pixels"]
                for b in plan["visible_blocks"]
                if b["occurrence_index"] in set(ids)
            )
            mask = np.isin(owner, np.array(ids, dtype=np.int32))
            if int(mask.sum()) != vpix:
                raise ValueError("linear visible count disagreement")
            arr = np.array(Image.open(SEQ / rel).convert("RGB"))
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

        # block layers
        for b in sorted(plan["visible_blocks"], key=lambda x: x["occurrence_index"]):
            if b["shape"] == "linear":
                continue
            oi = b["occurrence_index"]
            occ = occurrences[oi]
            mask = owner == oi
            if int(mask.sum()) != b["visible_pixels"]:
                raise ValueError(
                    f"{ic}: occurrence {oi} visible count disagreement "
                    f"{int(mask.sum())} != {b['visible_pixels']}"
                )
            if not mask.any():
                continue
            if b["shape"] not in ("rect", "write8"):
                raise ValueError(f"unknown shape {b['shape']}")
            x0, y0 = occ["dest_x"], occ["dest_y"]
            w, h = occ["dest_width"], occ["dest_height"]
            row = ensure_block_hd(occ["variant_id"], pid)
            arr = np.array(Image.open(ASSETS / row["path"]).convert("RGBA"))
            if arr.shape[:2] != (h * SCALE, w * SCALE):
                raise ValueError(f"{ic}: HD size mismatch for {occ['variant_id']}")
            sub_mask = mask[y0 : y0 + h, x0 : x0 + w]
            mask9 = np.repeat(np.repeat(sub_mask, SCALE, axis=0), SCALE, axis=1)
            patch = arr[: h * SCALE, : w * SCALE, :3]
            canvas[y0 * SCALE : (y0 + h) * SCALE, x0 * SCALE : (x0 + w) * SCALE][mask9] = patch[mask9]
            painted[y0 : y0 + h, x0 : x0 + w] |= sub_mask
            layer_manifest.append(
                {
                    "layer_type": "block",
                    "occurrence_index": oi,
                    "variant_id": occ["variant_id"],
                    "shape": b["shape"],
                    "visible_pixels": b["visible_pixels"],
                    "hd": f"memory_assets/{row['path']}",
                    "hd_origin": row.get("origin", "catalog_default"),
                }
            )

        if int(painted.sum()) != H * W:
            raise ValueError(f"{ic}: painted {int(painted.sum())} native pixels, expected {H * W}")
        if int((owner < 0).sum()) and baseline_info is None:
            raise ValueError(f"{ic}: unowned pixels without baseline")

        out_file = COM / f"frame_{ic}__{pid}.png"
        Image.fromarray(canvas).save(out_file)

        # Re-open and verify owned pixels against layer source + unowned against baseline.
        result = np.array(Image.open(out_file).convert("RGB"))
        check_count = 0
        for layer in layer_manifest:
            if layer["layer_type"] == "block":
                oi = layer["occurrence_index"]
                occ = occurrences[oi]
                x0, y0 = occ["dest_x"], occ["dest_y"]
                w, h = occ["dest_width"], occ["dest_height"]
                rel = layer["hd"].split("memory_assets/", 1)[1]
                arr = np.array(Image.open(ASSETS / rel).convert("RGBA"))
                sub = (owner == oi)[y0 : y0 + h, x0 : x0 + w]
                m9 = np.repeat(np.repeat(sub, SCALE, axis=0), SCALE, axis=1)
                got = result[y0 * SCALE : (y0 + h) * SCALE, x0 * SCALE : (x0 + w) * SCALE][m9]
                want = arr[: h * SCALE, : w * SCALE, :3][m9]
                if not np.array_equal(got, want):
                    raise ValueError(f"{ic}: verification failed for occurrence {oi}")
                check_count += int(sub.sum())
            else:
                ids = layer["occurrence_indices"]
                mask = np.isin(owner, np.array(ids, dtype=np.int32))
                arr = np.array(Image.open(OUT / layer["hd"]).convert("RGB"))
                m9 = np.repeat(np.repeat(mask, SCALE, axis=0), SCALE, axis=1)
                if not np.array_equal(result[m9], arr[m9]):
                    raise ValueError(f"{ic}: sequence verification failed")
                check_count += int(mask.sum())
        baseline_checked = 0
        if baseline_info is not None:
            bmask = owner < 0
            if bmask.any():
                b9 = np.repeat(np.repeat(bmask, SCALE, axis=0), SCALE, axis=1)
                b = np.array(Image.open(OUT / baseline_info["baseline_hd"]).convert("RGB"))
                if not np.array_equal(result[b9], b[b9]):
                    raise ValueError(f"{ic}: baseline verification failed")
                baseline_checked = int(bmask.sum())
                check_count += baseline_checked
        if check_count != H * W:
            raise ValueError(f"{ic}: verification count {check_count} != {H * W}")

        manifest = {
            "icount": ic,
            "time_ms_approx": round(ic / 30_000, 3),
            "palette_id": pid,
            "state_index": plan["state_index"],
            "output": out_file.name,
            "size": [W * SCALE, H * SCALE],
            "scale": SCALE,
            "owner_file": plan["owner_file"],
            "layer_groups": layer_manifest,
            "baseline": baseline_info,
            "native_pixels_owned": int((owner >= 0).sum()),
            "native_pixels_painted": int(painted.sum()),
            "native_pixels_unowned": int((owner < 0).sum()),
            "extra_hd_generated": [],
            "verification": {
                "pixels_checked_against_layer_source": check_count,
                "baseline_pixels_checked": baseline_checked,
                "mismatches": 0,
            },
        }
        (COM / f"frame_{ic}__{pid}.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return {
            "icount": ic,
            "file": out_file.name,
            "manifest": out_file.with_suffix(".json").name,
            "palette_id": pid,
            "layer_count": len(layer_manifest),
            "baseline_key": baseline_info["baseline_key"] if baseline_info else None,
            "unowned_pixels": int((owner < 0).sum()),
        }

    # Replay the stream from the very beginning of the downloaded log, applying
    # all VRAM writes before each state. Only states that have a plan are composed.
    all_ics = sorted(set(stream) | set(plan_by_ic))
    buf = bytearray(W * H)
    done = []
    skipped_ics = []
    t0 = time.time()
    for k, ic in enumerate(all_ics):
        ev = stream.get(ic)
        if ev:
            for e in ev:
                if e[0] == 1:
                    buf[e[1]] = e[2]
                elif e[0] == 2:
                    _, src, dst, ln, h = e
                    buf[dst : dst + ln] = content.get(h, ln)
                elif e[0] == 3:
                    _, off, ln, unit, val = e
                    pat = val.to_bytes(4, "little")[:unit]
                    for q in range(ln):
                        buf[off + q] = pat[q % unit]
        plan = plan_by_ic.get(ic)
        if plan is None:
            continue
        if only is not None and ic not in only:
            continue
        item = compose_state(plan, buf)
        done.append(item)
        if len(done) % 10 == 0 or (only is not None):
            print("composed", len(done), "ic", ic, "elapsed", round(time.time() - t0, 1), flush=True)

    # An index of outputs, and a batch summary. The latter is rewritten even for
    # --only runs, so record what this invocation actually composed.
    with (COM / "batch_index.jsonl").open("w", encoding="utf-8") as f:
        for d in done:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    summary = {
        "states_composed": len(done),
        "complete_states": sum(1 for d in done if d["unowned_pixels"] == 0),
        "baseline_states": sum(1 for d in done if d["unowned_pixels"] > 0),
        "baseline_hd_files_available": len(list(baseline_hd.glob("*.png"))),
        "icounts": [d["icount"] for d in done],
        "note": "Run without --only for the full 330-state batch. Baseline states use ScaleFX on the full reconstructed native frame; owned pixels are overlaid from their owner layer HD.",
    }
    (COM / "batch_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2)[:3000])


if __name__ == "__main__":
    main()
