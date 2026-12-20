"""Correct layer-split inputs from the actual native mb_d61f4daa2f53 block.

The earlier layer_split inputs were accidentally made by downscaling the 9x
composed frame (which is effectively ScaleFX-smoothed) and labeled as raw.
This script uses the real 176x144 native_rgba of the top variant and its own
hd9 ScaleFX block; mask holes are filled only via neighbouring native pixels.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
A = ROOT / "work/rustdos_vram_stream/sword/memory_assets"
OUT = Path(__file__).resolve().parent / "inputs" / "layer_split_true"
OUT.mkdir(parents=True, exist_ok=True)
VID, PID = "mb_d61f4daa2f53", "pal_04d54d919768"
W, H = 1024, 840
GRAY = 128


def fill_holes(rgb: np.ndarray, valid: np.ndarray) -> np.ndarray:
    out = rgb.astype(np.float32).copy()
    known = valid.copy()
    Hh, Ww = known.shape
    for _ in range(20):
        if known.all():
            break
        ys, xs = np.where(~known)
        for y, x in zip(ys, xs):
            neigh = []
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
                yy, xx = y + dy, x + dx
                if 0 <= yy < Hh and 0 <= xx < Ww and known[yy, xx]:
                    neigh.append(out[yy, xx])
            if neigh:
                out[y, x] = np.mean(neigh, axis=0)
                known[y, x] = True
    return np.clip(out, 0, 255).astype(np.uint8)


def dilate(mask, r):
    return np.array(Image.fromarray(mask.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(2 * r + 1))) > 127


def erode(mask, r):
    return np.array(Image.fromarray(mask.astype(np.uint8) * 255).filter(ImageFilter.MinFilter(2 * r + 1))) > 127


def main():
    rgba = np.array(Image.open(A / "native_rgba" / f"{VID}__{PID}.png").convert("RGBA"))
    rgb = rgba[..., :3]
    valid = rgba[..., 3] > 0
    r, g, b = rgb[..., 0].astype(np.int32), rgb[..., 1].astype(np.int32), rgb[..., 2].astype(np.int32)
    gm = valid & (r > 105) & (r > g * 1.22) & (g > b * 1.05) & (b < 145) & (r - b > 55)
    # close small ground holes without bridging structure
    gm = np.array(Image.fromarray(gm.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))) > 127

    raw_rgb = fill_holes(rgb, valid)
    Image.fromarray(raw_rgb).save(OUT / "raw_block_176x144.png")
    Image.fromarray((gm * 255).astype(np.uint8)).save(OUT / "ground_mask_176x144.png")

    # hd9 ScaleFX block, fill transparent holes from raw-derived background.
    hd = Image.open(A / "hd9" / f"{VID}__{PID}.png").convert("RGBA")
    raw_up = Image.fromarray(raw_rgb).resize(hd.size, Image.Resampling.BILINEAR)
    base = raw_up.copy()
    base.paste(hd, (0, 0), hd.split()[3])
    base.save(OUT / "sfx_block_1584x1296.png")

    raw_big = Image.fromarray(raw_rgb).resize((W, H), Image.Resampling.BILINEAR)
    sfx_big = base.resize((W, H), Image.Resampling.LANCZOS)
    raw_big.save(OUT / "raw_bilinear_1024x840.png")
    sfx_big.save(OUT / "sfx_lanczos_1024x840.png")

    gbig = Image.fromarray((gm * 255).astype(np.uint8)).resize((W, H), Image.Resampling.NEAREST)
    gmask = np.array(gbig) > 127
    gctx = dilate(gmask, 8)
    sctx = dilate(~gmask, 8)
    raw_arr = np.array(raw_big).copy(); raw_arr[~gctx] = GRAY
    Image.fromarray(raw_arr).save(OUT / "ground_layer_input_1024x840.png")
    sfx_arr = np.array(sfx_big).copy(); sfx_arr[~sctx] = GRAY
    Image.fromarray(sfx_arr).save(OUT / "structure_layer_input_1024x840.png")

    sheet = Image.new("RGB", (W * 2 + 30, H * 2 + 30), (25, 25, 25))
    sheet.paste(raw_big, (0, 0)); sheet.paste(gbig.convert("RGB"), (W + 30, 0))
    sheet.paste(Image.fromarray(raw_arr), (0, H + 30)); sheet.paste(Image.fromarray(sfx_arr), (W + 30, H + 30))
    sheet.save(OUT / "layer_inputs_preview.png")
    print("ground_ratio", float(gm.mean()), "saved", OUT)


if __name__ == "__main__":
    main()
