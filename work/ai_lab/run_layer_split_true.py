"""Re-run layer-split AI branches with the corrected true-native mb_d61 inputs."""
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

OUT = HERE / "results" / "layer_split_true"
OUT.mkdir(parents=True, exist_ok=True)


def main():
    gp.OUT = OUT
    gp.POS, gp.NEG = s3.POS3, s3.NEG3
    gp.DENOISE, gp.CN_STRENGTH, gp.CFG = 0.48, 0.50, 8.0
    g = gp.run_one("ground_true", "true_ground_layer_1024x840.png", "true_layer_ground")
    g.update({"input": "true_ground_layer_1024x840.png", "denoise": 0.48, "cn_strength": 0.50, "cfg": 8.0})

    gp.POS, gp.NEG = ls.STRUCT_POS, ls.STRUCT_NEG
    gp.DENOISE, gp.CN_STRENGTH, gp.CFG = 0.30, 0.80, 7.5
    s = gp.run_one("structure_true", "true_structure_layer_1024x840.png", "true_layer_structure")
    s.update({"input": "true_structure_layer_1024x840.png", "denoise": 0.30, "cn_strength": 0.80, "cfg": 7.5})

    ga = np.array(Image.open(OUT / g["outputs"][0]["filename"]).convert("RGB")).astype(np.float32)
    sa = np.array(Image.open(OUT / s["outputs"][0]["filename"]).convert("RGB")).astype(np.float32)
    m = Image.open(HERE / "inputs/layer_split_true/ground_mask_176x144.png").convert("L").resize((1024, 840), Image.Resampling.NEAREST)
    mask = np.array(m) > 127
    Image.fromarray((ga * mask[..., None] + sa * (~mask)[..., None]).astype(np.uint8)).save(OUT / "composite_true_binary.png")
    mf = np.array(m.filter(ImageFilter.GaussianBlur(1.0))).astype(np.float32) / 255.0
    Image.fromarray((ga * mf[..., None] + sa * (1 - mf[..., None])).astype(np.uint8)).save(OUT / "composite_true_feather.png")
    (OUT / "true_layer_result.json").write_text(
        json.dumps({"seed": gp.SEED, "steps": gp.STEPS, "ground": g, "structure": s}, ensure_ascii=False, indent=2),
        encoding="utf-8")


if __name__ == "__main__":
    main()
