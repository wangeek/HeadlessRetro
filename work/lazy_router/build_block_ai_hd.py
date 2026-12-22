"""Tile/block AI HD asset pipeline: tile -> ScaleFX x2 -> SwinIR-S x4.

For the 11 v3.1 route states of the CMDJ2 planar block plan:
  * each visible block occurrence uses the state palette -> native block RGB
  * block RGB -> deterministic ScaleFX 9x -> Lanczos 2x  (640x384 max here)
  * SFX2 image -> ComfyUI SwinIR-S x4 lightweight model -> final 8x block asset
  * assets are cached by (variant_id, palette_id) + fixed pipeline spec
  * state frames 2560x1600 are assembled from cached block assets via the
    owner map: slot -> block occurrence -> relative tile in that block asset.

No downsampling.  The asset is the final 8x output (native block size x8).
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import time
import zlib
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "work/ai_lab"))

from lr import backends as B          # noqa: E402
import run_swinir_probe as sw          # noqa: E402

BLK = ROOT / "work/cmdj2/planar_block_assets"
TILE = ROOT / "work/cmdj2/planar_tile_assets"
OUT = BLK / "hd_ai8"
ASSETS = OUT / "assets"
STATES = OUT / "states"
OUT.mkdir(parents=True, exist_ok=True)
ASSETS.mkdir(exist_ok=True)
STATES.mkdir(exist_ok=True)

TS = 8
SCALE = 8
SPEC = "sfx9_to_lanczos2_then_swinir_s_x4_lightweight_img64"


def key_of(vid: str, pid: str) -> str:
    h = hashlib.sha256((SPEC + "|" + vid + "|" + pid).encode()).hexdigest()[:24]
    return h


def palette_rgb(p: dict):
    pal = np.frombuffer(bytes.fromhex(p["palette_hex"]), dtype=np.uint8).reshape(256, 3).astype(np.int32)
    if not p["dac8"]:
        pal = np.minimum(255, pal << 2)
    return pal.astype(np.uint8), int(p["dac_mask"])


def main():
    t_start = time.time()
    variants = {b["variant_id"]: b for b in map(json.loads, (BLK / "block_variants.jsonl").open(encoding="utf-8"))}
    occ = [json.loads(l) for l in (BLK / "block_occurrences.jsonl").open(encoding="utf-8")]
    plans = [json.loads(l) for l in (BLK / "render_plan/plans.jsonl").open(encoding="utf-8")]
    rstates = [json.loads(l) for l in (BLK / "route_table/states.jsonl").open(encoding="utf-8")]
    palettes = {p["palette_id"]: p for p in map(json.loads, (TILE / "palettes.jsonl").open(encoding="utf-8"))}
    route_states = [r["state_index"] for r in rstates if r["mode"] == "route"]

    # visible events per route state (owner maps)
    owners = {}
    visible = {}
    pair_order = []
    seen_pairs = {}
    for si in route_states:
        owner = np.frombuffer(zlib.decompress((BLK / "render_plan" / plans[si]["owner_file"]).read_bytes()),
                              dtype="<i2").reshape(25, 40)
        owners[si] = owner
        if (owner == 0).any():
            raise RuntimeError(f"route state {si} has {int((owner == 0).sum())} baseline-owned slots")
        evs = sorted(set(int(v) - 1 for v in np.unique(owner) if int(v) > 0))
        visible[si] = evs
        for ev in evs:
            q = occ[ev]
            pair = (q["variant_id"], plans[si]["palette_id"])
            if pair not in seen_pairs:
                seen_pairs[pair] = len(pair_order)
                pair_order.append(pair)

    print(f"route states {len(route_states)}; visible state-events {sum(len(v) for v in visible.values())}; "
          f"unique (variant,palette) pairs {len(pair_order)}", flush=True)

    asset_records = {}
    idx_path = OUT / "asset_index.jsonl"
    asset_index = {}
    if idx_path.exists():
        for line in idx_path.open(encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                asset_index[r["cache_key"]] = r

    # ---- Stage 1+2: create assets uniquely (cache by key) ----------------
    for n, (vid, pid) in enumerate(pair_order):
        key = key_of(vid, pid)
        b = variants[vid]
        asset_file = ASSETS / f"{vid}__{pid}__ai8.png"
        existing = asset_records.get(key)
        # disk cache: exists + valid size -> reuse, no ComfyUI call
        if asset_file.exists() and key in asset_index:
            im = Image.open(asset_file)
            if im.size == (b["width"] * SCALE, b["height"] * SCALE):
                rec = dict(asset_index[key]); rec["used_from_disk_cache"] = True
                asset_records[key] = rec
                print(f"[{n+1}/{len(pair_order)}] CACHE {key} {vid} {pid}", flush=True)
                continue

        # block index payload -> RGB using the state palette
        pal, mask = palette_rgb(palettes[pid])
        idx = np.frombuffer(bytes.fromhex(b["index_hex"]), dtype=np.uint8).reshape(b["height"], b["width"])
        rgb = pal[idx.astype(np.int32) & mask].astype(np.uint8)

        # Stage 1: deterministic ScaleFX 9x -> Lanczos 2x
        t0 = time.time()
        sfx2 = B.structure_backend(rgb, 2)
        sfx_s = round(time.time() - t0, 3)

        # Stage 2: SwinIR-S x4 in ComfyUI on the 2x input
        with tempfile.TemporaryDirectory(dir=OUT) as td:
            inp = Path(td) / f"{key}__sfx2.png"
            Image.fromarray(sfx2).save(inp)
            name = sw.upload(inp, f"hrc_cmdj2_ai8_{key}_sfx2.png")
            wf = sw.workflow(name, f"hrc_cmdj2_ai8_{key}")
            wf["3"]["inputs"]["tile_size"] = 640      # inputs <=640x384 here => direct branch
            wf["3"]["inputs"]["overlap"] = 32
            pid_, info, elapsed = sw.submit_and_wait(wf, timeout=1200)
        imgs = []
        for v in info.get("outputs", {}).values():
            imgs.extend(v.get("images", []))
        data = sw.download_image(imgs[0])
        asset_file.write_bytes(data)
        im = Image.open(asset_file).convert("RGB")
        if im.size != (b["width"] * SCALE, b["height"] * SCALE):
            raise RuntimeError(f"bad asset size {vid} {pid}: {im.size} vs expected {(b['width']*SCALE,b['height']*SCALE)}")
        # PS: the palette->RGB conversion above yields native indexing identical to
        # the earlier block HD renders; no route/de-dither branch in this AI chain.
        rec = {
            "cache_key": key, "spec": SPEC,
            "variant_id": vid, "palette_id": pid,
            "native_width": b["width"], "native_height": b["height"],
            "sfx2_width": int(sfx2.shape[1]), "sfx2_height": int(sfx2.shape[0]),
            "asset_width": im.width, "asset_height": im.height,
            "asset_file": asset_file.name,
            "asset_sha256": hashlib.sha256(data).hexdigest(),
            "asset_bytes": len(data),
            "sfx2_seconds": sfx_s,
            "comfy_prompt_id": pid_, "comfy_elapsed_s": round(elapsed, 3),
            "used_from_disk_cache": False,
        }
        asset_records[key] = rec
        asset_index[key] = rec
        print(f"[{n+1}/{len(pair_order)}] NEW {key} {vid} {pid} {b['width']}x{b['height']} -> {im.width}x{im.height} "
              f"sfx2={sfx_s}s sw={round(elapsed,2)}s", flush=True)

    # write asset index (sorted pair order)
    with idx_path.open("w", encoding="utf-8", newline="\n") as f:
        for vid, pid in pair_order:
            f.write(json.dumps(asset_records[key_of(vid, pid)], ensure_ascii=False, separators=(",", ":")) + "\n")

    # ---- Stage 3: compose states from cache via owner map ---------------
    state_rows = []
    global_seen_asset_keys = set()
    for si in route_states:
        t0 = time.time()
        owner = owners[si]
        pstate = plans[si]["palette_id"]
        # per event asset image
        ev_img = {}
        cached_hits = 0
        used_keys = set()
        new_keys_here = 0
        for ev in visible[si]:
            q = occ[ev]
            key = key_of(q["variant_id"], pstate)
            if key not in ev_img:
                ev = Image.open(ASSETS / asset_records[key]["asset_file"]).convert("RGB")
                ev_img[key] = np.asarray(ev)
                used_keys.add(key)
        for key in used_keys:
            if key in global_seen_asset_keys:
                cached_hits += 1
            else:
                global_seen_asset_keys.add(key)
                new_keys_here += 1
        out = np.zeros((200 * SCALE, 320 * SCALE, 3), dtype=np.uint8)
        for slot in range(25 * 40):
            ov = int(owner.reshape(-1)[slot])
            if ov == 0:
                continue
            y, x = divmod(slot, 40)
            ev = ov - 1
            q = occ[ev]
            key = key_of(q["variant_id"], pstate)
            ry = y - q["tile_y"]; rx = x - q["tile_x"]
            tile = ev_img[key][ry * TS * SCALE:(ry + 1) * TS * SCALE, rx * TS * SCALE:(rx + 1) * TS * SCALE]
            out[y * TS * SCALE:(y + 1) * TS * SCALE, x * TS * SCALE:(x + 1) * TS * SCALE] = tile
        sp = STATES / f"state_{si:04d}_hd8.png"
        Image.fromarray(out).save(sp, compress_level=6)
        row = {
            "state_index": si,
            "time_ms_approx": plans[si]["time_ms_approx"],
            "palette_id": pstate,
            "visible_block_events": len(visible[si]),
            "unique_asset_keys_used": len(used_keys),
            "first_used_assets_this_state": new_keys_here,
            "cache_hits_from_earlier_states": cached_hits,
            "state_file": f"states/{sp.name}",
            "state_sha256": hashlib.sha256(sp.read_bytes()).hexdigest(),
            "state_bytes": sp.stat().st_size,
            "compose_ms": round((time.time() - t0) * 1000, 1),
        }
        state_rows.append(row)
        print("STATE", si, sp.name, out.shape, "assets", len(used_keys), "compose_ms", row["compose_ms"], flush=True)

    with (OUT / "state_index.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for r in state_rows:
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")

    summary = {
        "pipeline": SPEC,
        "route_states": route_states,
        "state_event_requests": sum(len(v) for v in visible.values()),
        "unique_assets": len(asset_records),
        "comfy_jobs_new": sum(1 for r in asset_records.values() if not r.get("used_from_disk_cache", False)),
        "comfy_jobs_from_disk_cache": sum(1 for r in asset_records.values() if r.get("used_from_disk_cache", False)),
        "new_asset_comfy_seconds_sum": round(sum(r.get("comfy_elapsed_s", 0) for r in asset_records.values() if not r.get("used_from_disk_cache", False)), 2),
        "new_asset_sfx2_seconds_sum": round(sum(r.get("sfx2_seconds", 0) for r in asset_records.values() if not r.get("used_from_disk_cache", False)), 2),
        "asset_pixels_total": sum(r["asset_width"] * r["asset_height"] for r in asset_records.values()),
        "asset_bytes_total": sum(r["asset_bytes"] for r in asset_records.values()),
        "state_event_request_cache_hits_from_earlier_states": sum(r["cache_hits_from_earlier_states"] for r in state_rows),
        "state_count": len(state_rows),
        "chrono_wall_seconds": round(time.time() - t_start, 1),
        "asset_key": "sha256(spec|variant_id|palette_id)[:24], spec=sfx9->lanczos2->SwinIR-S x4 (img64, tile640)",
        "caveats": {"route_policy_applied": False,
                     "note": "AI chain replaces the block-local 4x dual backend; v3.1 route is not mixed into AI assets."},
    }
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
