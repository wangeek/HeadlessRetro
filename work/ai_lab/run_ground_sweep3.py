"""Third probe: add CFG/prompt variants and a bilinear raw input."""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_ground_probe as gp

POS3 = (
    "close-up texture of dry red-brown dirt soil, top-down hand-painted 2D game background, "
    "finely scattered soil grains, tiny pebbles and grit, matte natural earth, subtle brushwork, "
    "soft warm light, detailed terrain texture"
)
NEG3 = (
    "fire, flames, flowing liquid, orange magma, smoke, swirling clouds, worm, intestine, "
    "lava, plastic, glossy clay, thick veins, repeated ornament, border, frame, "
    "pixelated, blocky, checkerboard, mosaic grid, pixel art, repeating squares, "
    "text, watermark, characters, buildings, grass, objects"
)

RUNS = [
    # tag, input, denoise, cn, cfg
    ("raw_d45_c60_cfg85", "ground_nn8x_512x312.png", 0.45, 0.60, 8.5),
    ("bilin_d50_c50_cfg85", "ground_bilinear_512x312.png", 0.50, 0.50, 8.5),
    ("bilin_d45_c70_cfg75", "ground_bilinear_512x312.png", 0.45, 0.70, 7.5),
]


def main():
    gp.POS = POS3
    gp.NEG = NEG3
    out = {}
    for tag, input_image, denoise, cn, cfg in RUNS:
        gp.DENOISE, gp.CN_STRENGTH, gp.CFG = denoise, cn, cfg
        r = gp.run_one(tag, input_image, "ground_sweep3_" + tag)
        r.update({"input": input_image, "denoise": denoise, "cn_strength": cn, "cfg": cfg})
        out[tag] = r
    (gp.OUT / "ground_sweep3_result.json").write_text(
        json.dumps({"seed": gp.SEED, "steps": gp.STEPS, "positive": POS3, "negative": NEG3, "jobs": out},
                   ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
