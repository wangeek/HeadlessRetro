"""Probe whether a larger pure-ground source (134x39 -> 1024x304) helps SDXL."""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_ground_probe as gp
import run_ground_sweep3 as s3

RUNS = [
    # tag, input, denoise, cn, cfg
    ("large_bilin_d50_c50_cfg85", "ground_large_1024x304.png", 0.50, 0.50, 8.5),
    ("large_bilin_d45_c70_cfg75", "ground_large_1024x304.png", 0.45, 0.70, 7.5),
]


def main():
    gp.POS = s3.POS3
    gp.NEG = s3.NEG3
    out = {}
    for tag, input_image, denoise, cn, cfg in RUNS:
        gp.DENOISE, gp.CN_STRENGTH, gp.CFG = denoise, cn, cfg
        r = gp.run_one(tag, input_image, "ground_large_" + tag)
        r.update({"input": input_image, "denoise": denoise, "cn_strength": cn, "cfg": cfg})
        out[tag] = r
    (gp.OUT / "ground_large_result.json").write_text(
        json.dumps({"seed": gp.SEED, "steps": gp.STEPS, "positive": s3.POS3, "negative": s3.NEG3,
                    "jobs": out}, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
