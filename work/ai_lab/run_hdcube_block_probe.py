"""HDcube4Compact vs ScaleFX on a broader CMDJ2 + SWORD block sample.

CMDJ2: all 12 previously-curated representative block variants (6 dialogue/UI,
6 gameplay) rendered from their sticky state palette.

SWORD: 16 non-linear native_rgba blocks, covering full 176x144 scene crops
of different heights, a painted mountain background, sparse HUD/text overlays,
a 16x16 icon and a thin HUD strip.  Linear screen-run variants are excluded
because they have no independent 2-D block crop.

For every block:
  native -> ScaleFX 9x -> Lanczos 4x (existing deterministic baseline)
  native -> HDcube4Compact x4 (ComfyUI, UpscaleModelLoader/ImageUpscaleWithModel)
The same 4x output size is compared; no downsampling after AI.
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "work/lazy_router"))
import run_swinir_probe as sw  # noqa: E402
from lr import backends as B   # noqa: E402

OUT = HERE / "results" / "hdcube_block_probe"
NAT = OUT / "native"
SFX = OUT / "scalefx4"
HD = OUT / "hdcube4compact"
SHEETS = OUT / "sheets"
for d in (OUT, NAT, SFX, HD, SHEETS):
    d.mkdir(parents=True, exist_ok=True)

CMDJ2_BLK = ROOT / "work/cmdj2/planar_block_assets"
CMDJ2_TILE = ROOT / "work/cmdj2/planar_tile_assets"
SWORD = ROOT / "work/rustdos_vram_stream/sword/memory_assets"
SWORD_IDS = [
    # full 176x144 scene crops / fragments
    "mb_d61f4daa2f53", "mb_f5dbf5a4c476", "mb_e2bc21717355", "mb_552f0d5235bc",
    "mb_305c7e6f3e79", "mb_78477a01e3b7", "mb_77dc34e982c7", "mb_009e28b51b14",
    # two more full-height town fragments with other palette states
    "mb_ad198f85a144", "mb_94f0b739dff6",
    # text / HUD overlays (alpha, sparse)
    "mb_eb93c8e616da", "mb_209e1bde81e9", "mb_d559fc4c5243", "mb_f3d838bf2c56",
    "mb_bfb750074f61", "mb_aa401ccb123c",
    # small icon
    "mb_c8a8921d9042",
]


def palette_rgb(p):
    a = np.frombuffer(bytes.fromhex(p["palette_hex"]), dtype=np.uint8).reshape(256, 3).astype(np.int32)
    if not p["dac8"]:
        a = np.minimum(255, a << 2)
    return a.astype(np.uint8), int(p["dac_mask"])


def build_samples():
    out = []
    # CMDJ2: curated sample variants with their first-occurrence palette
    sinfo = json.loads((CMDJ2_BLK / "samples/samples_index.json").read_text(encoding="utf-8"))
    variants = {v["variant_id"]: v for v in map(json.loads, (CMDJ2_BLK / "block_variants.jsonl").open(encoding="utf-8"))}
    palettes = {p["palette_id"]: p for p in map(json.loads, (CMDJ2_TILE / "palettes.jsonl").open(encoding="utf-8"))}
    for group, ids in sinfo["groups"].items():
        for vid in ids:
            r = sinfo["samples"][vid]; b = variants[vid]
            pal, dm = palette_rgb(palettes[r["palette_id"]])
            idx = np.frombuffer(bytes.fromhex(b["index_hex"]), dtype=np.uint8).reshape(b["height"], b["width"])
            rgb = pal[idx.astype(np.int32) & dm].astype(np.uint8)
            key = f"cmdj2_{vid}"
            Image.fromarray(rgb).save(NAT / f"{key}.png")
            out.append({"key": key, "game": "CMDJ2", "group": group, "variant_id": vid,
                        "width": b["width"], "height": b["height"], "palette_id": r["palette_id"],
                        "occurrence_count": r["occurrence_count"], "alpha": False})
    # SWORD: native_rgba (selected first palette occurrence)
    vs = {v["variant_id"]: v for v in map(json.loads, (SWORD / "variants.jsonl").open(encoding="utf-8"))}
    occ = {}
    for l in (SWORD / "occurrences.jsonl").open(encoding="utf-8"):
        o = json.loads(l); occ.setdefault(o["variant_id"], o)
    for vid in SWORD_IDS:
        v = vs[vid]; o = occ[vid]
        if not o.get("hd"):
            raise RuntimeError("no hd path for " + vid)
        src = SWORD / "native_rgba" / f"{vid}__{o['palette_id']}.png"
        if not src.exists():
            # some variant palettes differ from the first occurrence; use its native_rgba for the same palette if present
            cand = list((SWORD / "native_rgba").glob(vid + "__*.png"))
            src = cand[0]
        im = Image.open(src).convert("RGBA")
        rgb = np.asarray(im)[..., :3]
        key = f"sword_{vid}"
        Image.fromarray(rgb).save(NAT / f"{key}.png")
        out.append({"key": key, "game": "SWORD", "group": v["shape"], "variant_id": vid,
                    "width": im.width, "height": im.height, "palette_id": o["palette_id"],
                    "occurrence_count": v["occurrence_count"], "alpha": True})
    return out


def grad_stats(rgb, mask=None):
    a = rgb.astype(np.float32)
    l = 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]
    gy, gx = np.gradient(l); g = np.hypot(gx, gy)
    if mask is not None:
        mm = mask.astype(bool)
        return {"mean_grad": round(float(g[mm].mean()), 3),
                "edge_density_thr12": round(float((g[mm] > 12).mean()), 4),
                "masked_pixels": int(mm.sum())}
    return {"mean_grad": round(float(g.mean()), 3),
            "edge_density_thr12": round(float((g > 12).mean()), 4)}


def workflow(png_name, prefix):
    return {
        "1": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": "HDcube_4xHDCube4Compact.pth"}},
        "2": {"class_type": "LoadImage", "inputs": {"image": png_name}},
        "3": {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["1", 0], "image": ["2", 0]}},
        "4": {"class_type": "SaveImage", "inputs": {"images": ["3", 0], "filename_prefix": prefix}},
    }


def main():
    samples = build_samples()
    res = {"model": "HDcube_4xHDCube4Compact.pth", "baseline": "ScaleFX 9x -> Lanczos 4x",
           "note": "CMDJ2 RGB full; SWORD native_rgba RGB with alpha handled separately for display/mask; 4x outputs",
           "samples": samples, "runs": {}}
    for n, s in enumerate(samples):
        key = s["key"]
        native = np.asarray(Image.open(NAT / f"{key}.png").convert("RGB"))
        # ScaleFX baseline
        if s["game"] == "CMDJ2":
            sfx4 = B.structure_backend(native, 4)
            Image.fromarray(sfx4).save(SFX / f"{key}.png")
            alpha4 = None
        else:
            # use the existing official 9x ScaleFX block render (RGBA)
            hid = s["variant_id"]; o = dict(next(json.loads(l) for l in (SWORD / "occurrences.jsonl").open(encoding="utf-8") if json.loads(l)["variant_id"] == hid))
            hd9 = Image.open(SWORD / o["hd"]).convert("RGBA")
            # 9x -> 4x target
            sfx_w, sfx_h = s["width"] * 4, s["height"] * 4
            r = hd9.resize((sfx_w, sfx_h), Image.Resampling.LANCZOS)
            r.save(SFX / f"{key}.png")
            sfx4 = np.asarray(r)[..., :3]
            alpha4 = np.asarray(r)[..., 3]
        # HDcube via ComfyUI
        name = sw.upload(NAT / f"{key}.png", f"hrc_hdcube_block_{key}.png")
        pid, info, elapsed = sw.submit_and_wait(workflow(name, f"hrc_hdcube_block_{key}"), timeout=600)
        imgs = [im for v in info.get("outputs", {}).values() for im in v.get("images", [])]
        data = sw.download_image(imgs[0])
        dest = HD / f"{key}.png"
        dest.write_bytes(data)
        hd_im = Image.open(dest).convert("RGB")
        if hd_im.size != (s["width"] * 4, s["height"] * 4):
            raise RuntimeError(f"size {key} {hd_im.size}")
        hd4 = np.asarray(hd_im)
        # alpha for SWORD = same method as baseline (lanczos from native mask)
        alpha4_hd = None
        if s["alpha"]:
            rgba = Image.open(SWORD / "native_rgba" / f"{s['variant_id']}__{s['palette_id']}.png").convert("RGBA") if (SWORD / "native_rgba" / f"{s['variant_id']}__{s['palette_id']}.png").exists() else None
            if rgba is None:
                rgba = Image.open(next((SWORD / "native_rgba").glob(s['variant_id'] + "__*.png"))).convert("RGBA")
            alpha4_hd = np.asarray(rgba.getchannel("A").resize(hd_im.size, Image.Resampling.LANCZOS))
            rgba_out = Image.fromarray(np.dstack([hd4, alpha4_hd]), "RGBA"); rgba_out.save(HD / f"{key}__rgba.png")

        # metrics restricted to visible pixels for SWORD
        if s["alpha"]:
            mask_hd = alpha4_hd > 128
            # baseline alpha is land at same target; use its mask for its own metrics, for comparison use both >128 near same
            mask_sfx = alpha4 > 128
        else:
            mask_hd = None; mask_sfx = None
        # colour drift via box average back to native; for SWORD use native-alpha mask
        nat = np.asarray(Image.open(NAT / f"{key}.png").convert("RGB")).astype(np.int16)
        mask_native = None
        if s["alpha"]:
            a0 = np.asarray(Image.open(next((SWORD / "native_rgba").glob(s["variant_id"] + "__*.png"))).convert("RGBA").getchannel("A"))
            mask_native = a0 > 128

        def drift(out_rgb):
            a = np.asarray(Image.fromarray(out_rgb).resize((s["width"], s["height"]), Image.Resampling.BOX)).astype(np.int16)
            d = np.abs(a - nat)
            if mask_native is not None:
                d = d[mask_native]
            return round(float(d.mean()), 3)
        d_hd = drift(hd4)
        d_sfx = drift(sfx4)
        # also direct 4x difference between HD and SFX
        diff = np.abs(hd4.astype(np.int16) - sfx4.astype(np.int16))
        if s["alpha"]:
            m = (alpha4_hd > 128) & (alpha4 > 128)
            diff_use = diff[m]
        else:
            diff_use = diff
        rec = {
            "prompt_id": pid, "elapsed_s": round(elapsed, 3), "file": dest.name,
            "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
            "width": hd_im.width, "height": hd_im.height,
            "grad_hdcube4compact": grad_stats(hd4, mask_hd), "grad_scalefx4": grad_stats(sfx4, mask_sfx),
            "color_drift_vs_native_boxavg_hdcube": d_hd, "color_drift_vs_native_boxavg_scalefx": d_sfx,
            "mean_abs_hdcube_vs_scalefx_4x": round(float(diff_use.mean()), 3),
            "frac_pixels_diff_gt8": round(float((diff_use.max(axis=-1) > 8).mean()), 4),
        }
        res["runs"][key] = rec
        print(f"[{n+1}/{len(samples)}] {key} {s['width']}x{s['height']} hd={rec['elapsed_s']}s "
              f"grad SFX {rec['grad_scalefx4']['mean_grad']} -> HD {rec['grad_hdcube4compact']['mean_grad']} "
              f"drift SFX {d_sfx} HD {d_hd}", flush=True)
        (OUT / "block_probe.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print("DONE")


if __name__ == "__main__":
    main()
