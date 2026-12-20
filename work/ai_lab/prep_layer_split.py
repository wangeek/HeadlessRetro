"""Coarse, non-semantic layer split for the SWORD town block.

Uses the already observed palette-based orange threshold (same rule as the
previous ground prep scripts) plus morphology. No AI classifier and no mask
model. The layer images are for separate Tile-ControlNet branches; the
composite uses the original binary ground mask.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
FRAME = ROOT / "work/rustdos_vram_stream/sword/compositions/frame_185699993__pal_04d54d919768.png"
NATIVE_RGBA = ROOT / "work/rustdos_vram_stream/sword/memory_assets/native_rgba/mb_d61f4daa2f53__pal_04d54d919768.png"
OUT = Path(__file__).resolve().parent / "inputs" / "layer_split"
OUT.mkdir(parents=True, exist_ok=True)

BX, BY, BW, BH = 23, 5, 176, 144
W, H = 1024, 840
GRAY = 128


def dilate(mask: np.ndarray, radius: int) -> np.ndarray:
    img = Image.fromarray((mask.astype(np.uint8) * 255))
    return np.array(img.filter(ImageFilter.MaxFilter(2 * radius + 1))) > 127


def erode(mask: np.ndarray, radius: int) -> np.ndarray:
    img = Image.fromarray((mask.astype(np.uint8) * 255))
    return np.array(img.filter(ImageFilter.MinFilter(2 * radius + 1))) > 127


def main():
    frame = Image.open(FRAME).convert("RGB")
    crop_hd = frame.crop((BX * 9, BY * 9, (BX + BW) * 9, (BY + BH) * 9))
    crop_hd.save(OUT / "sfx_block_1584x1296.png")
    # native-scale raw: downsample this complete block crop (fills the 12
    # transparent block holes from the overlay that was actually on screen).
    raw = crop_hd.resize((BW, BH), Image.Resampling.BOX)
    raw.save(OUT / "raw_block_176x144.png")

    a = np.array(raw).astype(np.int32)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    ground = (r > 105) & (r > g * 1.22) & (g > b * 1.05) & (b < 145) & (r - b > 55)

    # Fill only tiny single-pixel holes in the ground mask with closing; avoid
    # bridging across the large structure holes.
    tmp = Image.fromarray((ground * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(3)).filter(
        ImageFilter.MinFilter(3)
    )
    ground = np.array(tmp) > 127
    ground_img = Image.fromarray((ground * 255).astype(np.uint8))
    ground_img.save(OUT / "ground_mask_176x144.png")

    # Layer inputs at diffusion-friendly size. Include a small ring of context
    # from the other side for Tile conditioning; the final composite uses the
    # original undilated mask.
    raw_big = raw.resize((W, H), Image.Resampling.BILINEAR)
    sfx_big = crop_hd.resize((W, H), Image.Resampling.LANCZOS)
    raw_big.save(OUT / "raw_bilinear_1024x840.png")
    sfx_big.save(OUT / "sfx_lanczos_1024x840.png")

    gbig = ground_img.resize((W, H), Image.Resampling.NEAREST)
    gmask = np.array(gbig) > 127
    gctx = dilate(gmask, 8)
    sctx = dilate(~gmask, 8)

    raw_arr = np.array(raw_big).copy()
    raw_arr[~gctx] = GRAY
    Image.fromarray(raw_arr).save(OUT / "ground_layer_input_1024x840.png")

    sfx_arr = np.array(sfx_big).copy()
    sfx_arr[~sctx] = GRAY
    Image.fromarray(sfx_arr).save(OUT / "structure_layer_input_1024x840.png")

    # Preview: original, mask, ground-only input, structure-only input.
    sheet = Image.new("RGB", (W * 2 + 30, H * 2 + 30), (25, 25, 25))
    sheet.paste(raw.resize((W, H), Image.Resampling.NEAREST), (0, 0))
    sheet.paste(gbig.convert("RGB"), (W + 30, 0))
    sheet.paste(Image.fromarray(raw_arr), (0, H + 30))
    sheet.paste(Image.fromarray(sfx_arr), (W + 30, H + 30))
    sheet.save(OUT / "layer_inputs_preview.png")

    # Quantify what fraction the coarse mask separates and test a coarse
    # texture-statistic routing on 16x16 cells (informational; not applied yet).
    lin = (0.2126 * r + 0.7152 * g + 0.0722 * b).astype(np.float32)
    gy, gx = np.gradient(lin)
    grad = np.sqrt(gx * gx + gy * gy)
    cells = []
    for y in range(0, BH, 16):
        for x in range(0, BW, 16):
            gm = ground[y : y + 16, x : x + 16]
            gg = grad[y : y + 16, x : x + 16]
            cells.append({"x": x, "y": y, "ground": float(gm.mean()),
                          "grad_mean": float(gg.mean()),
                          "grad_p90": float(np.percentile(gg, 90))})
    grad_ground = [c["grad_mean"] for c in cells if c["ground"] > 0.8]
    grad_struct = [c["grad_mean"] for c in cells if c["ground"] < 0.2]
    print(f"ground_ratio {ground.mean():.3f} cells {len(cells)}")
    print(f"grad_mean ground_mean={np.mean(grad_ground):.2f} struct_mean={np.mean(grad_struct):.2f}")
    (OUT / "layer_split_stats.json").write_text(
        __import__("json").dumps({"ground_ratio": float(ground.mean()),
                                  "cells": cells}, indent=2), encoding="utf-8")
    print("saved", OUT)


if __name__ == "__main__":
    main()
