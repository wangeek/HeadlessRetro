"""SUPERSEDED NEGATIVE CONTROL — see run_swinir_after_scalefx2.py.
SwinIR-S x4 applied to the ScaleFX 4x image, then downsampled back to 4x
(this made the AI stage nearly an identity; do not use as the HD pipeline).

Previous probes fed raw 320x200 (or a 176x144 block) into SwinIR and got
grain/speckle.  This script follows the earlier SDXL ground-probe idea:
Stage 1: deterministic ScaleFX 9x -> Lanczos 4x (existing *__scalefx4.png)
Stage 2: SwinIR-S x4 runs on that 4x image in tiled mode (tile_size=512,
         overlap=32).  Direct 1280x800 OOM'd on the 8GB 4060 in the
         self-attention of the largest window batch; 512x512 tiles fit.
Stage 3: the 16x result is Lanczos-downsampled back to the 4x target size
         for viewing/comparison against ScaleFX and raw-input SwinIR.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
from PIL import Image

import run_swinir_probe as base

RES = base.RES
INP = base.INP
OUT = RES / "after_scalefx"
OUT.mkdir(parents=True, exist_ok=True)


def workflow_scalefx_input(img_name: str, prefix: str):
    wf = base.workflow(img_name, prefix)
    wf["3"]["inputs"]["tile_size"] = 512
    wf["3"]["inputs"]["overlap"] = 32
    return wf


def main():
    res = {"config": {"model": base.MODEL, "input": "existing ScaleFX 9x->Lanczos4x image",
                      "swinir_tile_size": 512, "swinir_overlap": 32,
                      "note": "direct 1280x800 SwinIR OOM (8GB RTX 4060); tiled 512/32 succeeded"},
           "cases": {}}
    for stem in base.INPUTS:
        sfx_path = INP / f"{stem}__scalefx4.png"
        name = base.upload(sfx_path, f"hrc_swinir_after_sfx_{stem}.png")
        pid, info, elapsed = base.submit_and_wait(
            workflow_scalefx_input(name, f"hrc_swinir_after_sfx_{stem}"), timeout=1200)
        imgs = []
        for v in info.get("outputs", {}).values():
            imgs.extend(v.get("images", []))
        data = base.download_image(imgs[0])
        big = OUT / f"{stem}__swinir_after_scalefx_x16.png"
        big.write_bytes(data)
        im = Image.open(big).convert("RGB")
        target = Image.open(sfx_path).convert("RGB")
        down = im.resize(target.size, Image.Resampling.LANCZOS)
        downp = OUT / f"{stem}__swinir_after_scalefx_down4.png"
        down.save(downp)
        # metrics vs scalefx and raw-input swinir (same 4x size)
        s = np.asarray(target).astype(np.int16)
        d = np.asarray(down).astype(np.int16)
        raw_sw = np.asarray(Image.open(RES / "outputs" / f"{stem}__swinir_s_x4.png").convert("RGB")).astype(np.int16)
        rec = {"prompt_id": pid, "elapsed_s": round(elapsed, 3),
               "big_size": list(im.size), "down_size": list(down.size),
               "big_file": big.name, "down_file": downp.name,
               "mean_abs_diff_vs_scalefx": round(float(np.abs(d - s).mean()), 3),
               "mean_abs_diff_vs_raw_swinir": round(float(np.abs(d - raw_sw).mean()), 3)}
        res["cases"][stem] = rec
        print("SAVED", big.name, "->", downp.name, rec, flush=True)
    (OUT / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2)[:3000])


if __name__ == "__main__":
    main()
