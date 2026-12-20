"""Second small sweep after the first A/B showed denoise 0.35 retained the artifacts.

All jobs use the same SDXL base + Tile ControlNet and same seed. The goal is to
find a denoise/CN setting that removes the block grid (raw NN input) or the
ScaleFX-worm pattern, without losing the dirt colour.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_ground_probe as gp

POS2 = (
    "reddish brown dry dirt ground, hand-painted 2D RPG terrain texture, "
    "fine sandy soil, scattered tiny pebbles and small grit, matte dry earth, "
    "natural unevenness, soft painted shading, top-down view, no objects"
)
NEG2 = (
    "worm, intestine, lava, molten, plastic, glossy clay, thick swirls, large veins, "
    "heavy noise, blurry, text, watermark, characters, buildings, grass, objects, "
    "pixelated, blocky, checkerboard, mosaic grid, pixel art, repeating squares"
)

RUNS = [
    # tag, input, denoise, cn_strength
    ("raw_d50_c80", "ground_nn8x_512x312.png", 0.50, 0.80),
    ("raw_d60_c60", "ground_nn8x_512x312.png", 0.60, 0.60),
    ("raw_d70_c40", "ground_nn8x_512x312.png", 0.70, 0.40),
    ("sfx_d60_c40", "ground_scale_512x312.png", 0.60, 0.40),
]


def main():
    gp.POS = POS2
    gp.NEG = NEG2
    out = {}
    for tag, input_image, denoise, cn in RUNS:
        gp.DENOISE = denoise
        gp.CN_STRENGTH = cn
        prefix = "ground_sweep2_" + tag
        out[tag] = gp.run_one(tag, input_image, prefix)
        out[tag].update({"input": input_image, "denoise": denoise, "cn_strength": cn})
    dest = gp.OUT / "ground_sweep2_result.json"
    dest.write_text(
        json.dumps({"seed": gp.SEED, "steps": gp.STEPS, "cfg": gp.CFG,
                    "positive": POS2, "negative": NEG2, "jobs": out},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print("RESULT", dest)


if __name__ == "__main__":
    main()
