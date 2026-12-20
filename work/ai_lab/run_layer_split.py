"""AI layer-split MVP: coarse ground/structure layers from color mask + two AI branches."""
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

OUT = HERE / "results" / "layer_split"
OUT.mkdir(parents=True, exist_ok=True)

STRUCT_POS = (
    "ancient Chinese wuxia 2D game scene, white marble stone archway with carved ornaments "
    "and weathered texture, traditional grey ceramic roof tiles with moss and subtle highlights, "
    "a lone swordsman seen from behind wearing white robes and blue boots, black hair, "
    "sword strapped on back, green bushes, hand-painted 2D RPG art style, "
    "clean crisp edges, detailed materials"
)
STRUCT_NEG = (
    "worm, intestine, lava, molten, plastic, smooth clay, blurry, low quality, jpeg artifacts, "
    "watermark, text, oversaturated, deformed, extra limbs, dirt ground, grass texture, ground"
)


def main():
    gp.OUT = OUT
    gp.POS = s3.POS3
    gp.NEG = s3.NEG3
    gp.DENOISE, gp.CN_STRENGTH, gp.CFG = 0.50, 0.50, 8.5
    ground = gp.run_one("ground_branch", "ground_layer_input_1024x840.png", "layer_split_ground")
    ground.update({"input": "ground_layer_input_1024x840.png", "denoise": 0.50,
                   "cn_strength": 0.50, "cfg": 8.5,
                   "prompt": s3.POS3, "negative": s3.NEG3})

    gp.POS = STRUCT_POS
    gp.NEG = STRUCT_NEG
    gp.DENOISE, gp.CN_STRENGTH, gp.CFG = 0.30, 0.80, 7.5
    struct = gp.run_one("structure_branch", "structure_layer_input_1024x840.png", "layer_split_structure")
    struct.update({"input": "structure_layer_input_1024x840.png", "denoise": 0.30,
                   "cn_strength": 0.80, "cfg": 7.5,
                   "prompt": STRUCT_POS, "negative": STRUCT_NEG})

    # local composite using the original undilated coarse mask
    gfile = OUT / ground["outputs"][0]["filename"]
    sfile = OUT / struct["outputs"][0]["filename"]
    ga = np.array(Image.open(gfile).convert("RGB")).astype(np.float32)
    sa = np.array(Image.open(sfile).convert("RGB")).astype(np.float32)
    mask_small = Image.open(HERE / "inputs/layer_split/ground_mask_176x144.png").convert("L")
    m = mask_small.resize((1024, 840), Image.Resampling.NEAREST)
    mask = np.array(m).astype(np.float32) / 255.0
    # binary and a slight feather option
    comp = (ga * mask[..., None] + sa * (1 - mask[..., None])).astype(np.uint8)
    Image.fromarray(comp).save(OUT / "composite_layer_split_binary.png")
    mf = np.array(m.filter(ImageFilter.GaussianBlur(1.0))).astype(np.float32) / 255.0
    compf = (ga * mf[..., None] + sa * (1 - mf[..., None])).astype(np.uint8)
    Image.fromarray(compf).save(OUT / "composite_layer_split_feather.png")
    # mask preview at same size
    m.save(OUT / "ground_mask_1024x840.png")

    meta = {
        "seed": gp.SEED, "steps": gp.STEPS,
        "ground": ground, "structure": struct,
        "mask": "palette orange threshold + 3x3 closing; no AI semantic model",
    }
    (OUT / "layer_split_result.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print("COMPOSITE", OUT / "composite_layer_split_binary.png")


if __name__ == "__main__":
    main()
