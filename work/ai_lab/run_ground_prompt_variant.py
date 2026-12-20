"""One-prompt follow-up: remove the pebble/shape words that produced roe-like circles."""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_ground_probe as gp

POS = (
    "reddish-brown dry sandy earth ground, very fine soil grain, matte dirt texture, "
    "subtle natural mottling, soft hand-painted 2D game background, top-down view, "
    "continuous fine granular surface, no stones"
)
NEG = (
    "pebbles, stones, rocks, bubbles, circles, beads, roe, fish eggs, scales, "
    "swirls, worms, lava, magma, fire, flames, plastic, smooth clay, glossy, "
    "text, watermark, characters, buildings, grass, objects, border"
)


def main():
    gp.POS, gp.NEG = POS, NEG
    gp.DENOISE, gp.CN_STRENGTH, gp.CFG = 0.50, 0.45, 8.5
    r = gp.run_one("large_finegrain", "ground_large_1024x304.png", "ground_prompt_finegrain")
    r.update({"input": "ground_large_1024x304.png", "denoise": 0.50, "cn_strength": 0.45, "cfg": 8.5})
    (gp.OUT / "ground_prompt_variant_result.json").write_text(
        json.dumps({"seed": gp.SEED, "steps": gp.STEPS, "positive": POS, "negative": NEG, "jobs": r},
                   ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
