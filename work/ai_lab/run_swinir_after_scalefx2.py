"""Corrected pipeline: ScaleFX 2x -> SwinIR-S x4 -> 8x output (no downsample).

Stage 1: native 320x200 (or 176x144 block) -> existing deterministic ScaleFX
         9x -> Lanczos 2x -> 640x400 (or 352x288).
Stage 2: SwinIR-S x4 (lightweight official weight) on that 2x image.
         tile_size=640 (>=input width) uses the direct branch; no OOM at 640x400.
Result: 2560x1600 (8x native) for full frames / 1408x1152 for the block.
No downsampling after AI; this is the final 8x output.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

import run_swinir_probe as base

RES = base.RES
INP = base.INP
OUT = RES / "after_scalefx2"
OUT.mkdir(parents=True, exist_ok=True)


def workflow_sfx2_input(img_name: str, prefix: str):
    wf = base.workflow(img_name, prefix)
    wf["3"]["inputs"]["tile_size"] = 640
    wf["3"]["inputs"]["overlap"] = 32
    return wf


def main():
    res = {"config": {"model": base.MODEL,
                      "input": "ScaleFX 9x -> Lanczos 2x (generated in inputs/<stem>__scalefx2.png)",
                      "swinir_scale": 4, "swinir_tile_size": 640, "swinir_overlap": 32,
                      "final_scale_vs_native": 8, "post_downsample": None},
           "cases": {}}
    for stem in base.INPUTS:
        sfx2 = INP / f"{stem}__scalefx2.png"
        name = base.upload(sfx2, f"hrc_swinir_after_sfx2_{stem}.png")
        pid, info, elapsed = base.submit_and_wait(
            workflow_sfx2_input(name, f"hrc_swinir_after_sfx2_{stem}"), timeout=1200)
        imgs = []
        for v in info.get("outputs", {}).values():
            imgs.extend(v.get("images", []))
        data = base.download_image(imgs[0])
        out = OUT / f"{stem}__swinir_sfx2_x4_x8.png"
        out.write_bytes(data)
        im = Image.open(out).convert("RGB")
        # plain interpolated reference at same 8x target (no downsampling of output)
        sfx2im = Image.open(sfx2).convert("RGB")
        ref = sfx2im.resize(im.size, Image.Resampling.LANCZOS)
        refp = OUT / f"{stem}__sfx2_lanczos4x_ref_x8.png"
        ref.save(refp)
        a = np.asarray(im).astype(np.int16); b = np.asarray(ref).astype(np.int16)
        rec = {
            "prompt_id": pid, "elapsed_s": round(elapsed, 3),
            "input_size": list(sfx2im.size), "output_size": list(im.size),
            "output_file": out.name, "ref_file": refp.name,
            "mean_abs_diff_vs_sfx2_lanczos_x8": round(float(np.abs(a - b).mean()), 3),
            "frac_pixels_diff_gt8": round(float((np.abs(a - b).max(axis=2) > 8).mean()), 4),
        }
        res["cases"][stem] = rec
        print("SAVED", out.name, rec, flush=True)
    (OUT / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2)[:2500])


if __name__ == "__main__":
    main()
