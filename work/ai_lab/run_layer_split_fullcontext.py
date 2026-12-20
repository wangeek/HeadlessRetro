"""Compare full-context branch inputs vs gray-masked branch inputs.

Same prompts/parameters as run_layer_split.py, but both branch inputs are the
whole scene (raw for ground branch, ScaleFX for structure branch). We only use
the ground mask at the final composition; this tests whether the gray holes in
the masked inputs caused the boundary halos.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_ground_probe as gp
import run_ground_sweep3 as s3
import run_layer_split as ls

OUT = HERE / "results" / "layer_split_fullcontext"
OUT.mkdir(parents=True, exist_ok=True)


def main():
    gp.OUT = OUT
    # full raw block, same ground prompt/params as the masked ground branch
    gp.POS, gp.NEG = s3.POS3, s3.NEG3
    gp.DENOISE, gp.CN_STRENGTH, gp.CFG = 0.50, 0.50, 8.5
    ground = gp.run_one("ground_fullcontext", "raw_bilinear_1024x840.png", "fullctx_ground")
    ground.update({"input": "raw_bilinear_1024x840.png", "denoise": 0.50,
                   "cn_strength": 0.50, "cfg": 8.5})

    gp.POS, gp.NEG = ls.STRUCT_POS, ls.STRUCT_NEG
    gp.DENOISE, gp.CN_STRENGTH, gp.CFG = 0.30, 0.80, 7.5
    struct = gp.run_one("structure_fullcontext", "sfx_lanczos_1024x840.png", "fullctx_structure")
    struct.update({"input": "sfx_lanczos_1024x840.png", "denoise": 0.30,
                   "cn_strength": 0.80, "cfg": 7.5})

    ga = np.array(Image.open(OUT / ground["outputs"][0]["filename"]).convert("RGB")).astype(np.float32)
    sa = np.array(Image.open(OUT / struct["outputs"][0]["filename"]).convert("RGB")).astype(np.float32)
    m = Image.open(HERE / "inputs/layer_split/ground_mask_176x144.png").convert("L").resize((1024, 840), Image.Resampling.NEAREST)
    mask = np.array(m).astype(np.float32) / 255.0
    comp = (ga * mask[..., None] + sa * (1 - mask[..., None])).astype(np.uint8)
    Image.fromarray(comp).save(OUT / "composite_fullcontext_binary.png")
    mf = np.array(m.filter(ImageFilter.GaussianBlur(1.0))).astype(np.float32) / 255.0
    Image.fromarray((ga * mf[..., None] + sa * (1 - mf[..., None])).astype(np.uint8)).save(
        OUT / "composite_fullcontext_feather.png")
    (OUT / "fullcontext_result.json").write_text(
        json.dumps({"seed": gp.SEED, "steps": gp.STEPS, "ground_branch": ground,
                    "structure_branch": struct}, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
