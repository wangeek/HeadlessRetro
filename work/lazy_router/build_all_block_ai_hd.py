"""All-state CMDJ2 block AI8 assets: tile -> ScaleFX2x -> SwinIR-S x4.

Extends build_block_ai_hd.py from the 11 v3.1 route states to ALL 308 states.

Cache identity (block assets):
    spec ("sfx9_to_lanczos2_then_swinir_s_x4_lightweight_img64")
    + variant_id + local colour signature (the actual RGB bytes the block's
      used palette indices map to; independent of unused palette entries)
    -> key sha256(... )[:24].

Baseline layers (owner map value 0, used by 254 states incl. 6 baseline
states) are cached the same way as whole 320x200 frames by
    spec + baseline_ref_state + local colour signature of the baseline index
    frame under the current state palette.
All block and baseline assets go through the same chain:
    native RGB -> ScaleFX 9x -> Lanczos 2x -> ComfyUI SwinIR-S x4 (tile 640)
    -> 8x PNG (native dims * 8), no downsampling.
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
OUT = BLK / "hd_ai8_all"
ASSETS = OUT / "assets"
BASELINES = OUT / "baselines"
STATES = OUT / "states"
for d in (OUT, ASSETS, BASELINES, STATES):
    d.mkdir(parents=True, exist_ok=True)

TS = 8
SCALE = 8
SPEC = "sfx9_to_lanczos2_then_swinir_s_x4_lightweight_img64"
OLD_ROUTE = BLK / "hd_ai8"


def load_pal(p):
    a = np.frombuffer(bytes.fromhex(p["palette_hex"]), dtype=np.uint8).reshape(256, 3).astype(np.int32)
    if not p["dac8"]:
        a = np.minimum(255, a << 2)
    return a.astype(np.uint8), int(p["dac_mask"])


def colour_sig(idx: np.ndarray, pal8: np.ndarray, dac_mask: int, dac8: int) -> str:
    used = np.unique(idx)
    j = used.astype(np.int32) & dac_mask
    rgb = pal8[j]
    h = hashlib.blake2b(digest_size=12)
    h.update(bytes((dac8, dac_mask)))
    for u, r, g, b in zip(used.tolist(), rgb[:, 0].tolist(), rgb[:, 1].tolist(), rgb[:, 2].tolist()):
        h.update(bytes((int(u), int(r), int(g), int(b))))
    return h.hexdigest()


def block_key(vid: str, sig: str) -> str:
    return hashlib.sha256((SPEC + "|block|" + vid + "|" + sig).encode()).hexdigest()[:24]


def baseline_key(br: int, sig: str) -> str:
    return hashlib.sha256((SPEC + "|baseline|" + str(br) + "|" + sig).encode()).hexdigest()[:24]


def main():
    t_start = time.time()
    variants = {b["variant_id"]: b for b in map(json.loads, (BLK / "block_variants.jsonl").open(encoding="utf-8"))}
    occ = [json.loads(l) for l in (BLK / "block_occurrences.jsonl").open(encoding="utf-8")]
    plans = [json.loads(l) for l in (BLK / "render_plan/plans.jsonl").open(encoding="utf-8")]
    palettes = {p["palette_id"]: p for p in map(json.loads, (TILE / "palettes.jsonl").open(encoding="utf-8"))}
    pal_cache = {}

    def get_pal(pid):
        if pid not in pal_cache:
            p = palettes[pid]
            a, m = load_pal(p)
            pal_cache[pid] = (a, m, int(p["dac8"]))
        return pal_cache[pid]

    owners = []
    for p in plans:
        owners.append(np.frombuffer(zlib.decompress((BLK / "render_plan" / p["owner_file"]).read_bytes()),
                                     dtype="<i2").reshape(25, 40))

    # collect unique block colour-signature assets and baseline assets
    block_assets = {}
    pair_sig_cache = {}
    for si, p in enumerate(plans):
        if p["baseline"]:
            continue
        pid = p["palette_id"]
        pal8, dm, d8 = get_pal(pid)
        for ev in sorted(set(int(v) - 1 for v in np.unique(owners[si]) if int(v) > 0)):
            q = occ[ev]; vid = q["variant_id"]
            pk = (vid, pid)
            sig = pair_sig_cache.get(pk)
            if sig is None:
                idx = np.frombuffer(bytes.fromhex(variants[vid]["index_hex"]), dtype=np.uint8)
                sig = colour_sig(idx, pal8, dm, d8)
                pair_sig_cache[pk] = sig
            key = block_key(vid, sig)
            if key not in block_assets:
                block_assets[key] = {"kind": "block", "asset_key": key, "variant_id": vid,
                                     "color_signature": sig, "rep_palette_id": pid}

    # baseline layers for every state whose owner map has owner==0 slots
    base_index_cache = {}
    baseline_assets = {}
    baseline_of_state = {}
    for si, p in enumerate(plans):
        own = owners[si]
        if not (own == 0).any():
            baseline_of_state[si] = None
            continue
        br = int(p["baseline_ref_state"]); pid = p["palette_id"]
        pal8, dm, d8 = get_pal(pid)
        if br not in base_index_cache:
            base_index_cache[br] = np.frombuffer(zlib.decompress((BLK / "render_plan" / f"baselines/{br:04d}.idx.z").read_bytes()),
                                                 dtype=np.uint8).reshape(200, 320)
        sig = colour_sig(base_index_cache[br], pal8, dm, d8)
        key = baseline_key(br, sig)
        baseline_of_state[si] = key
        if key not in baseline_assets:
            baseline_assets[key] = {"kind": "baseline", "asset_key": key,
                                    "baseline_ref_state": br,
                                    "color_signature": sig, "rep_palette_id": pid}

    all_assets = {**block_assets, **baseline_assets}
    print(f"all states: block sig assets {len(block_assets)}, baseline sig assets {len(baseline_assets)}", flush=True)

    idx_path = OUT / "asset_index.jsonl"
    old_index = {}
    if idx_path.exists():
        for line in idx_path.open(encoding="utf-8"):
            if line.strip():
                r = json.loads(line); old_index[r["asset_key"]] = r

    # reuse the earlier 56 route-subset assets where the new colour-signature key matches
    old_route_index_path = OLD_ROUTE / "asset_index_initial.jsonl"
    old_route_by_newkey = {}
    if old_route_index_path.exists():
        for line in old_route_index_path.open(encoding="utf-8"):
            r = json.loads(line)
            pal8, dm, d8 = get_pal(r["palette_id"])
            idx = np.frombuffer(bytes.fromhex(variants[r["variant_id"]]["index_hex"]), dtype=np.uint8)
            sig = colour_sig(idx, pal8, dm, d8)
            nk = block_key(r["variant_id"], sig)
            if nk in block_assets:
                old_route_by_newkey[nk] = r

    records = {}
    gen_new = 0; reused_old = 0; disk_skipped = 0
    for n, (key, meta) in enumerate(all_assets.items()):
        kind = meta["kind"]
        if kind == "block":
            vid = meta["variant_id"]; b = variants[vid]
            fname = f"{vid}__{meta['color_signature'][:16]}__ai8.png"
            dest = ASSETS / fname
            exp_w, exp_h = b["width"] * SCALE, b["height"] * SCALE
            inp_w, inp_h = b["width"] * 2, b["height"] * 2
            native_w, native_h = b["width"], b["height"]
        else:
            br = meta["baseline_ref_state"]
            fname = f"baseline_{br:04d}__{meta['color_signature'][:16]}__ai8.png"
            dest = BASELINES / fname
            exp_w, exp_h = 320 * SCALE, 200 * SCALE
            inp_w, inp_h = 640, 400
            native_w, native_h = 320, 200

        # resume: if index and file already exist and size ok, skip
        if key in old_index and dest.exists():
            try:
                if Image.open(dest).size == (exp_w, exp_h):
                    rec = dict(old_index[key]); rec["used_from_disk_cache"] = True
                    records[key] = rec; disk_skipped += 1
                    continue
            except Exception:
                pass

        # reuse earlier route-subset asset if identical pipeline & key match (block only)
        if kind == "block" and key in old_route_by_newkey and not dest.exists():
            r = old_route_by_newkey[key]
            src = OLD_ROUTE / "assets" / r["asset_file"]
            if src.exists():
                dest.write_bytes(src.read_bytes())
                rec = {
                    "kind": "block", "asset_key": key, "variant_id": vid,
                    "color_signature": meta["color_signature"], "rep_palette_id": meta["rep_palette_id"],
                    "native_width": native_w, "native_height": native_h,
                    "input_width": inp_w, "input_height": inp_h,
                    "asset_width": exp_w, "asset_height": exp_h,
                    "asset_file": fname, "asset_sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
                    "asset_bytes": dest.stat().st_size,
                    "sfx2_seconds": r.get("sfx2_seconds"), "comfy_prompt_id": r.get("comfy_prompt_id"),
                    "comfy_elapsed_s": r.get("comfy_elapsed_s"),
                    "reused_from_route_subset": True, "used_from_disk_cache": False,
                }
                records[key] = rec; reused_old += 1
                print(f"[{n+1}/{len(all_assets)}] REUSE_ROUTE {key}", flush=True)
                continue

        # render via same pipeline
        if kind == "block":
            vid = meta["variant_id"]; b = variants[vid]
            idx = np.frombuffer(bytes.fromhex(b["index_hex"]), dtype=np.uint8).reshape(b["height"], b["width"])
            base_index = idx
        else:
            br = meta["baseline_ref_state"]
            base_index = base_index_cache[br]
        pid = meta["rep_palette_id"]
        pal8, dm, d8 = get_pal(pid)
        rgb = pal8[base_index.astype(np.int32) & dm].astype(np.uint8)

        t0 = time.time()
        sfx2 = B.structure_backend(rgb, 2)
        sfx_s = round(time.time() - t0, 3)
        with tempfile.TemporaryDirectory(dir=OUT) as td:
            inp = Path(td) / f"{key}__sfx2.png"
            Image.fromarray(sfx2).save(inp)
            name = sw.upload(inp, f"hrc_all_ai8_{key}_sfx2.png")
            wf = sw.workflow(name, f"hrc_all_ai8_{key}")
            wf["3"]["inputs"]["tile_size"] = 640
            wf["3"]["inputs"]["overlap"] = 32
            pid_, info, elapsed = sw.submit_and_wait(wf, timeout=1200)
        imgs = []
        for v in info.get("outputs", {}).values():
            imgs.extend(v.get("images", []))
        data = sw.download_image(imgs[0])
        dest.write_bytes(data)
        im = Image.open(dest).convert("RGB")
        if im.size != (exp_w, exp_h):
            raise RuntimeError(f"bad asset size {key}: {im.size} expected {(exp_w, exp_h)}")
        rec = {
            "kind": kind, "asset_key": key,
            "variant_id": meta["variant_id"] if kind == "block" else None,
            "baseline_ref_state": meta.get("baseline_ref_state"),
            "color_signature": meta["color_signature"], "rep_palette_id": pid,
            "native_width": native_w, "native_height": native_h,
            "input_width": inp_w, "input_height": inp_h,
            "asset_width": exp_w, "asset_height": exp_h,
            "asset_file": fname, "asset_sha256": hashlib.sha256(data).hexdigest(), "asset_bytes": len(data),
            "sfx2_seconds": sfx_s, "comfy_prompt_id": pid_, "comfy_elapsed_s": round(elapsed, 3),
            "reused_from_route_subset": False, "used_from_disk_cache": False,
        }
        records[key] = rec; gen_new += 1
        print(f"[{n+1}/{len(all_assets)}] NEW {kind} {key} {native_w}x{native_h} -> {exp_w}x{exp_h} "
              f"sfx={sfx_s}s sw={round(elapsed,2)}s", flush=True)

    # write asset index in deterministic order (kind then key)
    with idx_path.open("w", encoding="utf-8", newline="\n") as f:
        for k in sorted(records):
            f.write(json.dumps(records[k], ensure_ascii=False, separators=(",", ":")) + "\n")

    # ---------------- compose all states from cache ----------------
    from collections import defaultdict
    loaded = {}
    def img_of(key):
        if key not in loaded:
            rec = records[key]
            p = (ASSETS if rec["kind"] == "block" else BASELINES) / rec["asset_file"]
            loaded[key] = np.asarray(Image.open(p).convert("RGB"))
        return loaded[key]

    state_rows = []
    t_comp = time.time()
    for si, p in enumerate(plans):
        t0=time.time()
        own = owners[si]
        pstate = p["palette_id"]; pal8,dm,d8 = get_pal(pstate)
        bkey = baseline_of_state[si]
        if bkey is not None:
            out = img_of(bkey).copy()
        else:
            out = np.zeros((1600, 2560, 3), dtype=np.uint8)
        # block overlay by owner map
        ev_arrays = {}
        for ev in np.unique(own):
            ev = int(ev)
            if ev == 0:
                continue
            q = occ[ev - 1]; vid = q["variant_id"]
            sig = pair_sig_cache[(vid, pstate)]
            ev_arrays[ev - 1] = img_of(block_key(vid, sig))
        owner_flat=own.reshape(-1)
        for slot in range(25*40):
            ov=int(owner_flat[slot])
            if ov==0: continue
            ev=ov-1; q=occ[ev]; arr = ev_arrays[ev]
            y,x = divmod(slot,40); ry=y-q["tile_y"]; rx=x-q["tile_x"]
            out[y*64:(y+1)*64, x*64:(x+1)*64] = arr[ry*64:(ry+1)*64, rx*64:(rx+1)*64]
        sp = STATES / f"state_{si:04d}_ai8.png"
        Image.fromarray(out).save(sp, compress_level=6)
        rec = {"state_index":si, "time_ms_approx":p["time_ms_approx"], "palette_id":pstate,
               "baseline_ref_state":p["baseline_ref_state"], "baseline_key":bkey,
               "block_events": int((np.unique(own)>0).sum()),
               "state_file": f"states/{sp.name}", "sha256":hashlib.sha256(sp.read_bytes()).hexdigest(),
               "bytes":sp.stat().st_size, "compose_ms":round((time.time()-t0)*1000,1)}
        state_rows.append(rec)
        if si%20==0 or si==len(plans)-1: print("STATE",si,rec["compose_ms"],flush=True)
    with (OUT / "state_index.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for r in state_rows: f.write(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n")

    total_wall = round(time.time() - t_start, 1)
    summary = {
        "spec": SPEC, "states": len(plans),
        "block_colour_sig_assets": len(block_assets),
        "baseline_colour_sig_assets": len(baseline_assets),
        "asset_total": len(records),
        "asset_total_bytes": sum(r["asset_bytes"] for r in records.values()),
        "asset_total_pixels": sum(r["asset_width"]*r["asset_height"] for r in records.values()),
        "generation_new_jobs": gen_new, "reused_from_route_subset": reused_old,
        "state_count": len(state_rows),
        "total_script_wall_s": total_wall,
        "compose_wall_s": round(time.time()-t_comp,1),
        "generation_before_compose_wall_s": round(total_wall - (time.time()-t_comp), 1),
    }
    (OUT / "summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
