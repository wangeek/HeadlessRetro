#!/usr/bin/env python3
"""Build cross-style comparison sheets for RICHW avatar interface + moss_knight."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
IN = ROOT / "work" / "upscale_lab_inputs"
WORK = ROOT / "work" / "upscale_lab_styles"
OUT = ROOT / "preview" / "upscale_lab" / "styles"
OUT.mkdir(parents=True, exist_ok=True)

FONTP = r"C:\Windows\Fonts\arial.ttf"


def font(n):
    return ImageFont.truetype(FONTP, n) if Path(FONTP).exists() else ImageFont.load_default()


STYLES = {
    "richw_avatar": {
        "title": "RICHW (大富翁環遊世界) — character-avatar selection screen, 640x350 EGA -> 4x 2560x1400",
        "crop": (380, 240, 1320, 650),   # 4x pixels: first two avatar faces
        "crname": "faces",
        "thumb": (420, 230),
        "crop_thumb": (470, 205),
    },
    "moss_play": {
        "title": "moss_knight (reference game) — play screen, 160x120 -> 4x 640x480",
        "crop": (40, 330, 400, 480),
        "crname": "characters",
        "thumb": (420, 315),
        "crop_thumb": (420, 175),
    },
    "moss_title": {
        "title": "moss_knight — title screen, 160x120 -> 4x 640x480",
        "crop": (80, 20, 560, 240),
        "crname": "title",
        "thumb": (420, 315),
        "crop_thumb": (420, 193),
    },
}


def load_outputs(name: str):
    raw = Image.open(IN / f"{name}_raw.png").convert("RGBA")
    W, H = raw.width * 4, raw.height * 4
    outs = {
        "nearest": raw.resize((W, H), Image.Resampling.NEAREST),
        "scalefx": Image.open(WORK / f"{name}_scalefx4x.png").convert("RGBA"),
        "xbrz": Image.open(WORK / f"{name}_xbrz4x.png").convert("RGBA"),
        "vtracer_after_scalefx": Image.open(WORK / f"{name}_vtracer_sf4x.png").convert("RGBA"),
        "esrgan_anime6b": Image.open(WORK / f"{name}_anime6b4x.png").convert("RGB"),
    }
    for k, v in outs.items():
        assert v.size == (W, H), (name, k, v.size, (W, H))
    return raw, outs


for name, meta in STYLES.items():
    raw, outs = load_outputs(name)
    d = OUT / name
    d.mkdir(exist_ok=True)
    raw.save(d / "raw.png")
    for k, im in outs.items():
        im.save(d / f"{k}.png")

    labels = {
        "nearest": "nearest 4x (baseline)",
        "scalefx": "ScaleFX-rs 9x -> Lanczos 4x",
        "xbrz": "xBRZ 4x",
        "vtracer_after_scalefx": "ScaleFX 4x -> VTracer spline",
        "esrgan_anime6b": "RealESRGAN_x4plus_anime_6B",
    }
    order = list(outs.keys())
    cols = 3
    tw, th = meta["thumb"]
    cw, ch = tw + 16, th + 40
    sheet = Image.new("RGB", (cols * cw + 16, ((len(order) + cols - 1) // cols) * ch + 60), (20, 21, 28))
    dr = ImageDraw.Draw(sheet)
    dr.text((16, 8), meta["title"], font=font(16), fill=(240, 240, 240))
    for i, k in enumerate(order):
        cx = 16 + (i % cols) * cw
        cy = 44 + (i // cols) * ch
        dr.text((cx, cy), labels[k], font=font(14), fill=(255, 220, 140))
        sheet.paste(outs[k].convert("RGB").resize((tw, th), Image.Resampling.LANCZOS), (cx, cy + 20))
    sheet.save(d / "overview.png")

    # crop sheet (1:1 HD pixels)
    box = meta["crop"]
    ct = meta["crop_thumb"]
    cw2, ch2 = ct
    sheet2 = Image.new("RGB", (cols * (cw2 + 16) + 16, ((len(order) + cols - 1) // cols) * (ch2 + 38) + 16), (20, 21, 28))
    dr = ImageDraw.Draw(sheet2)
    for i, k in enumerate(order):
        cx = 16 + (i % cols) * (cw2 + 16)
        cy = 8 + (i // cols) * (ch2 + 38)
        dr.text((cx, cy), labels[k], font=font(15), fill=(255, 220, 140))
        c = outs[k].convert("RGB").crop(box)
        sheet2.paste(c.resize(ct, Image.Resampling.LANCZOS), (cx, cy + 20))
    sheet2.save(d / f"detail_{meta['crname']}.png")
    print(name, "->", d)

print("done")
