"""Run the same SwinIR-S x4 model with tiled SwinIRRun configurations.

The earlier probe used tile_size=512; inputs are 320x200 / 176x144 so the
node took the "whole image" branch (h <= tile_size and w <= tile_size).
This script runs tile_size 256/overlap64, 128/32 and 64/16 to exercise the
plugin's tile_process() and saves outputs + timings.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import run_swinir_probe as base

RES = base.RES
TDIR = RES / "tiled"
TDIR.mkdir(parents=True, exist_ok=True)
CONFIGS = [(256, 64), (128, 32), (64, 16)]


def workflow_tiled(img_name: str, prefix: str, tile: int, overlap: int):
    wf = base.workflow(img_name, prefix)
    wf["3"]["inputs"]["tile_size"] = tile
    wf["3"]["inputs"]["overlap"] = overlap
    return wf


def main():
    out = {"configs": [{"tile_size": t, "overlap": o} for t, o in CONFIGS], "results": {}}
    for stem in base.INPUTS:
        name = base.upload(base.INP / f"{stem}.png", f"hrc_swinir_{stem}.png")
        out["results"][stem] = {}
        for t, o in CONFIGS:
            tag = f"t{t}_o{o}"
            prefix = f"hrc_swinir_tiled_{stem}_{tag}"
            pid, info, elapsed = base.submit_and_wait(workflow_tiled(name, prefix, t, o))
            imgs = []
            for v in info.get("outputs", {}).values():
                imgs.extend(v.get("images", []))
            data = base.download_image(imgs[0])
            p = TDIR / f"{stem}__swinir_s_x4__{tag}.png"
            p.write_bytes(data)
            out["results"][stem][tag] = {"prompt_id": pid, "elapsed_s": round(elapsed, 3),
                                         "file": p.name, "bytes": len(data)}
            print("SAVED", p.name, round(elapsed, 3), flush=True)
    (TDIR / "tiled_probe.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2)[:2000])


if __name__ == "__main__":
    main()
