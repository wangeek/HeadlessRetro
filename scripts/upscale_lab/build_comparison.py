#!/usr/bin/env python3
"""Assemble preview/upscale_lab from the experiment outputs + compute simple metrics."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "preview" / "upscale_lab"
OUT.mkdir(parents=True, exist_ok=True)
SRC = ROOT / "work" / "upscale_methods" / "out"
SAM = ROOT / "work" / "sam_worker_test"

FONT = None
for p in (Path(r"C:\Windows\Fonts\arial.ttf"), Path(r"C:\Windows\Fonts\segoeui.ttf")):
    if p.exists():
        FONT = str(p)
        break


def font(size):
    return ImageFont.truetype(FONT, size) if FONT else ImageFont.load_default()


raw = Image.open(ROOT / "preview" / "sword_sam" / "raw.png").convert("RGBA")
W, H = 1280, 800
candidates = {
    "nearest": raw.resize((W, H), Image.Resampling.NEAREST),
    "current_hrc_tile_sam": Image.open(ROOT / "preview" / "sword_sam" / "hd.png").convert("RGBA"),
    "scalefx": Image.open(SRC / "scalefx_4x.png").convert("RGBA"),
    "xbrz": Image.open(SRC / "xbrz_4x.png").convert("RGBA"),
    "vtracer_direct": Image.open(SRC / "vtracer_direct_4x.png").convert("RGBA"),
    "vtracer_after_scalefx": Image.open(SRC / "vtracer_scalefx_4x.png").convert("RGBA"),
    "esrgan_anime6b": Image.open(SRC / "esrgan_anime6b_4x.png").convert("RGBA"),
    "esrgan_nmkd": Image.open(SRC / "esrgan_nmkd_4x.png").convert("RGBA"),
}
for name, im in candidates.items():
    assert im.size == (W, H), (name, im.size)
    im.save(OUT / f"{name}.png")

# ---- matte after upscale (upscale first, then apply a low-res SAM mask at HD size) -----------
# character_mask_1.png = the best big "character" mask (score 0.875) for the exact raw.png.
mask = Image.open(SAM / "character_mask_1.png").convert("L")
assert mask.size == raw.size
# Soft alpha: keep the bicubic result as 0..255 grayscale and use it directly as
# alpha.  Thresholding it to 0/255 (the first version) turned the AA ramp back
# into a hard staircase — that was the visible jaggies on the cutouts.
mask_hd = mask.resize((W, H), Image.Resampling.BICUBIC)
for src_name in ("esrgan_anime6b", "scalefx", "vtracer_after_scalefx"):
    src = candidates[src_name]
    rgba = src.copy()
    rgba.putalpha(mask_hd)
    rgba.save(OUT / f"{src_name}_then_matte_mask1.png")
# simple checkerboard preview of one cutout
cut = Image.open(OUT / "esrgan_anime6b_then_matte_mask1.png").convert("RGBA")
chk = Image.new("RGB", (W, H), (40, 40, 48))
d = ImageDraw.Draw(chk)
for y in range(0, H, 32):
    for x in range(0, W, 32):
        if ((x // 32) + (y // 32)) % 2 == 0:
            d.rectangle((x, y, x + 31, y + 31), fill=(68, 68, 78))
chk.paste(cut, (0, 0), cut)
chk.save(OUT / "anime6b_then_matte_checkerboard.png")

# ---- overview sheet: 3 cols x 3 rows, thumbnails 420x262 ----------------------------
thumb = (420, 263)
cols = 3
cellw, cellh = thumb[0] + 16, thumb[1] + 40
rows = (len(candidates) + cols - 1) // cols
sheet = Image.new("RGB", (cols * cellw + 16, rows * cellh + 16 + 40), (20, 21, 28))
d = ImageDraw.Draw(sheet)
d.text((16, 12), "SWORD raw.png 320x200 -> 4x 1280x800  |  eight upscaling routes  |  no matte for these five+", font=font(18), fill=(240, 240, 240))
labels = {
    "nearest": "1 nearest 4x (baseline)",
    "current_hrc_tile_sam": "2 current hrc: per-tile alpha+smooth (SAM)",
    "scalefx": "3 ScaleFX-rs 9x -> LANCZOS 4x",
    "xbrz": "4 xBRZ 4x (C++ reference)",
    "vtracer_direct": "5 VTracer directly on 1x (bad)",
    "vtracer_after_scalefx": "6 ScaleFX 4x -> VTracer (spline)",
    "esrgan_anime6b": "7 RealESRGAN_x4plus_anime_6B (spandrel)",
    "esrgan_nmkd": "8 4x_NMKD-Superscale (spandrel)",
}
for i, (name, im) in enumerate(candidates.items()):
    cx = 16 + (i % cols) * cellw
    cy = 56 + (i // cols) * cellh
    d.text((cx, cy), labels.get(name, name), font=font(15), fill=(255, 220, 140))
    sheet.paste(im.convert("RGB").resize(thumb, Image.Resampling.LANCZOS), (cx, cy + 22))
sheet.save(OUT / "overview.png")

# ---- detail crops: 1:1 from HD (face + sword) and text; selected four methods ----
picked = ["nearest", "scalefx", "vtracer_after_scalefx", "esrgan_anime6b", "current_hrc_tile_sam"]
crops = {"detail_face_sword": (350, 70, 960, 520), "detail_text": (40, 610, 1240, 795)}
for cname, box in crops.items():
    cw, ch = box[2] - box[0], box[3] - box[1]
    s = Image.new("RGB", (cols * (cw + 16) + 16, ((len(picked) + cols - 1) // cols) * (ch + 42) + 14), (20, 21, 28))
    dd = ImageDraw.Draw(s)
    for i, name in enumerate(picked):
        cx = 16 + (i % cols) * (cw + 16)
        cy = 8 + (i // cols) * (ch + 42)
        dd.text((cx, cy), name, font=font(16), fill=(255, 220, 140))
        s.paste(candidates[name].convert("RGB").crop(box), (cx, cy + 24))
    s.save(OUT / f"{cname}.png")

# ---- simple metrics --------------------------------------------------------
metrics = {}
for name, im in candidates.items():
    rgba = im.convert("RGBA")
    data = rgba.tobytes()
    colors = len(set(data[i:i + 4] for i in range(0, len(data), 4)))
    metrics[name] = {"size": list(im.size), "unique_rgba_colors": colors}
metrics["esrgan_anime6b"]["model"] = "hlky/RealESRGAN_x4plus_anime_6B"
metrics["esrgan_nmkd"]["model"] = "gemasai/4x_NMKD-Superscale-SP_178000_G"
metrics["nearest"]["note"] = "baseline"
(OUT / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
print("wrote", OUT)
print(json.dumps({k: v.get("unique_rgba_colors") for k, v in metrics.items()}))
