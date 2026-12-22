"""Render the v3.1 dual-backend HD output from the block render plan.

Inputs:
  work/cmdj2/planar_block_assets/   (block variants, occurrences, owner maps)
  work/cmdj2/planar_block_assets/route_table/  (v3.1 per-state 25x40 route grids)
  work/cmdj2/planar_tile_assets/palettes.jsonl
  work/cmdj2/plane_capture/hrc_planes.bin  (truth RGB only for validation)

What it does, per route state (v3.1 route epochs 22/23/25 => states 282-287,
303-307):
  * every visible block occurrence is rendered as its own HD block:
        structure = ScaleFX 9x -> Lanczos 4x   (lr.backends.structure_backend)
        texture   = masked de-dither -> bicubic  (lr.backends.texture_backend)
        dual      = feathered mask composite
    using the block variant's index payload and the state's palette.
  * a state HD image is assembled strictly from the render plan:
    owner map tile -> (block occurrence, relative tile in that block).
  * for comparison the old full-frame v3.1 route render is also computed on
    the same state; we report pixel differences (to expose boundary context).

Outputs:
  hd/states/state_NNNN_hd.png            block-plan composed HD (1280x800)
  hd/states/state_NNNN_fullframe.png     full-frame v3.1 route reference
  hd/comparison_NNNN.png                 native | structure-only | full-frame | block-plan
  hd/block_hd_renders.jsonl              per state/block HD cache entries
  hd/states.jsonl                        per state metrics
  hd/summary.json
"""
from __future__ import annotations

import hashlib
import json
import sys
import zlib
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from lr import backends as B
from lr.policy import build_policy
from run_plane_diff import read_snapshots
from lr.sources import Frame
from lr import epochs as E

ROOT = HERE.parents[1]
BLK = ROOT / "work/cmdj2/planar_block_assets"
TILE = ROOT / "work/cmdj2/planar_tile_assets"
CAP = ROOT / "work/cmdj2/plane_capture/hrc_planes.bin"
HD = BLK / "hd"
TS = 8
SCALE = 4
SIGMA = 1.0
FEATHER = 0.6
GH, GW = 25, 40


def rgb_palette(p):
    pal = np.frombuffer(bytes.fromhex(p["palette_hex"]), dtype=np.uint8).reshape(256, 3).astype(np.int32)
    if not p["dac8"]:
        pal = np.minimum(255, pal << 2)
    return pal.astype(np.uint8), int(p["dac_mask"])


def main():
    (HD / "states").mkdir(parents=True, exist_ok=True)

    # -------- load ----------------------------------------------------
    bvars = {}
    for l in (BLK / "block_variants.jsonl").open(encoding="utf-8"):
        b = json.loads(l); bvars[b["variant_id"]] = b
    payload = {}
    for bid, b in bvars.items():
        payload[bid] = np.frombuffer(bytes.fromhex(b["index_hex"]), dtype=np.uint8).reshape(b["height"], b["width"])
    occ = [json.loads(l) for l in (BLK / "block_occurrences.jsonl").open(encoding="utf-8")]
    plans = [json.loads(l) for l in (BLK / "render_plan/plans.jsonl").open(encoding="utf-8")]
    rstates = [json.loads(l) for l in (BLK / "route_table/states.jsonl").open(encoding="utf-8")]
    palettes = {p["palette_id"]: p for p in map(json.loads, (TILE / "palettes.jsonl").open(encoding="utf-8"))}
    snaps = read_snapshots(CAP)

    def owner_of(si):
        return np.frombuffer(zlib.decompress((BLK / "render_plan" / plans[si]["owner_file"]).read_bytes()),
                             dtype="<i2").reshape(GH, GW)

    def route_of(si):
        raw = zlib.decompress((BLK / "route_table" / rstates[si]["route_grid_file"]).read_bytes())
        return np.frombuffer(raw, dtype=np.uint8).reshape(GH, GW).astype(bool)

    route_states = [int(r["state_index"]) for r in rstates if r["mode"] == "route"]
    print("route states", route_states)

    renders = []
    state_rows = []
    cache = {}
    for si in route_states:
        t0 = __import__("time").time()
        plan = plans[si]
        owner = owner_of(si)
        route = route_of(si)
        state_pal = palettes[plan["palette_id"]]
        rgb_pal, dac_mask = rgb_palette(state_pal)
        # events visible in this state (owner != 0; in route states all slots owned)
        vis_events = sorted(set(int(v) - 1 for v in np.unique(owner) if int(v) > 0))
        if int((owner == 0).sum()):
            raise RuntimeError(f"route state {si} has {int((owner == 0).sum())} baseline-owned slots; not handled")

        # HD block per visible occurrence, using this state's palette + route mask
        hd_by_event = {}
        for ev in vis_events:
            q = occ[ev]
            bid = q["variant_id"]
            v = bvars[bid]
            idx = payload[bid]
            rgb = rgb_pal[idx.astype(np.int32) & dac_mask]
            ty0, tx0 = q["tile_y"], q["tile_x"]
            th, tw = q["tile_height"], q["tile_width"]
            m = route[ty0:ty0 + th, tx0:tx0 + tw]
            mpix = np.repeat(np.repeat(m, 8, 0), 8, 1)
            mask_sha = hashlib.sha256(m.tobytes()).hexdigest()[:16]
            key = hashlib.sha256(
                b"block_hd_v1|" + bid.encode() + b"|" + plan["palette_id"].encode() + b"|" +
                mask_sha.encode() + b"|" + f"sfx{SCALE}_dedither{SIGMA}_feather{FEATHER}".encode()
            ).hexdigest()[:24]
            was_hit = key in cache
            if key in cache:
                sfx, tex, dual, alpha = cache[key]
            else:
                sfx = B.structure_backend(rgb, SCALE)
                if mpix.any():
                    tex = B.texture_backend(rgb, mpix, SCALE, sigma=SIGMA)
                    dual, alpha = B.composite(sfx, tex, mpix, SCALE, feather=FEATHER)
                    backend = "sfx4+dedither1_v31_dual"
                else:
                    tex, alpha = None, np.zeros(sfx.shape[:2], dtype=np.float32)
                    dual = sfx
                    backend = "sfx4_structure"
                cache[key] = (sfx, tex, dual, alpha)
            hd_by_event[ev] = dual
            renders.append({
                "hd_key": key,
                "state_index": si,
                "event_index": ev,
                "variant_id": bid,
                "palette_id": plan["palette_id"],
                "route_mask_sha": mask_sha,
                "route_texture_slots": int(m.sum()),
                "route_tile_slots": int(m.size),
                "width_px": int(v["width"]), "height_px": int(v["height"]),
                "scale": SCALE,
                "backend": backend,
                "cache_hit_in_this_run": was_hit,
            })

        # compose state HD strictly from the owner map + block HD tiles
        H, W = 200 * SCALE, 320 * SCALE
        out = np.zeros((H, W, 3), dtype=np.uint8)
        owner_flat = owner.reshape(-1)
        for slot in range(GH * GW):
            ov = int(owner_flat[slot])
            if ov == 0:
                continue
            y, x = divmod(slot, GW)
            ev = ov - 1
            q = occ[ev]
            ry, rx = y - q["tile_y"], x - q["tile_x"]
            hd = hd_by_event[ev]
            out[y * TS * SCALE:(y + 1) * TS * SCALE, x * TS * SCALE:(x + 1) * TS * SCALE] = \
                hd[ry * TS * SCALE:(ry + 1) * TS * SCALE, rx * TS * SCALE:(rx + 1) * TS * SCALE]

        # full-frame v3.1 reference on the same state
        full_native = np.asarray(Image.fromarray(snaps[si]["rgb"])) # 320x200x3
        full_mask = np.repeat(np.repeat(route, 8, 0), 8, 1)
        fsfx = B.structure_backend(full_native, SCALE)
        ftex = B.texture_backend(full_native, full_mask, SCALE, sigma=SIGMA)
        fdual, falpha = B.composite(fsfx, ftex, full_mask, SCALE, feather=FEATHER)

        diff = np.abs(out.astype(np.int16) - fdual.astype(np.int16)).max(axis=2)
        metrics = {
            "state_index": si,
            "epoch_index": rstates[si]["epoch_index"],
            "time_ms_approx": plan["time_ms_approx"],
            "palette_id": plan["palette_id"],
            "visible_events": len(vis_events),
            "hd_keys_unique_in_state": len({r["hd_key"] for r in renders if r["state_index"] == si}),
            "route_texture_slots": int(route.sum()),
            "diff_vs_fullframe_route": {
                "mean_abs_per_channel": round(float(diff.mean()), 3),
                "fraction_pixels_diff_gt8": round(float((diff > 8).mean()), 4),
                "fraction_pixels_diff_gt16": round(float((diff > 16).mean()), 4),
                "max": int(diff.max()),
            },
            "edge_density_block_hd": round(float(B.edge_density(out, np.ones(out.shape[:2], dtype=np.float32))), 4),
            "edge_density_fullframe": round(float(B.edge_density(fdual, np.ones(out.shape[:2], dtype=np.float32))), 4),
            "seconds": round(__import__("time").time() - t0, 1),
        }
        state_rows.append(metrics)

        Image.fromarray(out).save(HD / "states" / f"state_{si:04d}_hd.png")
        Image.fromarray(fdual).save(HD / "states" / f"state_{si:04d}_fullframe.png")
        # 4-panel comparison: native (x4 nearest) | structure-only | full-frame v3.1 | block-plan HD
        nat = np.asarray(Image.fromarray(snaps[si]["rgb"]).resize((1280, 800), Image.Resampling.NEAREST))
        panels = []
        for img, label in ((nat, "native nearest x4"), (fsfx, "ScaleFX structure only"),
                           (fdual, "v3.1 route, full frame"), (out, "v3.1 route, via block plan")):
            p = Image.fromarray(img).copy()
            c = Image.new("RGB", (1280, 820), (16, 16, 16))
            c.paste(p, (0, 20))
            ImageDraw.Draw(c).text((4, 3), label, fill=(255, 255, 255))
            panels.append(c)
        # downscale panels to 640x410 for a 2x2 comparison sheet
        sheet = Image.new("RGB", (1280, 820), (16, 16, 16))
        for i, p in enumerate(panels):
            small = p.resize((640, 410), Image.Resampling.LANCZOS)
            sheet.paste(small, ((i % 2) * 640, (i // 2) * 410))
        sheet.save(HD / f"comparison_{si:04d}.png")
        print("state", si, "events", len(vis_events), "diff", metrics["diff_vs_fullframe_route"], "sec", metrics["seconds"], flush=True)

    (HD / "block_hd_renders.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in renders) + "\n",
        encoding="utf-8")
    (HD / "states.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in state_rows) + "\n",
        encoding="utf-8")

    # cache stats: all HD requests in this run
    all_keys = [r["hd_key"] for r in renders]
    hd_summary = {
        "route_states": route_states,
        "route_epochs": sorted({rstates[s]["epoch_index"] for s in route_states}),
        "hd_block_requests_state_event": len(renders),
        "hd_unique_keys": len(set(all_keys)),
        "hd_cache_hits_in_run": len(all_keys) - len(set(all_keys)),
        "cache_key": "sha256(block_hd_v1|variant_id|palette_id|route_mask_sha|backend params)[:24]",
        "backend": {"structure": "ScaleFX 9x -> Lanczos 4x", "texture": "masked normalised-convolution de-dither, sigma=1.0 -> bicubic 4x",
                    "composite": "feathered (0.6) bilinear mask", "scale": SCALE},
        "state_diff_vs_fullframe_route": {str(r["state_index"]): r["diff_vs_fullframe_route"] for r in state_rows},
        "notes": [
            "Every state in the route epochs has 0 baseline-owned slots, so block HD composition covers all 1000 slots.",
            "Block-local ScaleFX/de-dither does not see neighbouring blocks; this is intentional for the asset-plan path and is why we compare with the full-frame v3.1 output.",
        ],
    }
    (HD / "summary.json").write_text(json.dumps(hd_summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(hd_summary, ensure_ascii=False, indent=2)[:2500])


if __name__ == "__main__":
    main()
