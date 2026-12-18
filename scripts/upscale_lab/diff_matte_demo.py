#!/usr/bin/env python3
"""Demo: deterministic frame-difference matte (no AI) on real SWORD frames."""
import sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "worker"))
from hrc_worker.matte import diff_alpha

frames = ROOT / "captures" / "sword_idle"
a = Image.open(frames / "frame_0000.png").convert("RGBA")
b = Image.open(frames / "frame_0211.png").convert("RGBA")
alpha = diff_alpha(np.asarray(b), np.asarray(a), tolerance=8)
print("changed pixels", int(alpha.sum()), "of", alpha.size)
rgba = np.asarray(b).copy()
rgba[:, :, 3] = (alpha * 255).astype(np.uint8)
cut = Image.fromarray(rgba, "RGBA")
# checker background to show transparency
W, H = b.size
chk = Image.new("RGB", (W, H), (40, 40, 48))
d = ImageDraw.Draw(chk)
for y in range(0, H, 20):
    for x in range(0, W, 20):
        if ((x // 20) + (y // 20)) % 2 == 0:
            d.rectangle((x, y, x + 19, y + 19), fill=(70, 70, 80))
chk.paste(cut, (0, 0), cut)
mask_img = Image.fromarray((alpha * 255).astype(np.uint8))
# scale up 2x for visibility
sheet = Image.new("RGB", (W * 2 * 3 + 32, H * 2 + 34), (20, 21, 28))
dd = ImageDraw.Draw(sheet)
try:
    f = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 16)
except Exception:
    f = ImageFont.load_default()
for i, (label, im) in enumerate([("frame 211 (changed frame)", b), ("deterministic diff alpha (no AI)", mask_img.convert("RGB")), ("cutout on checker", chk)]):
    dd.text((i * (W * 2 + 8) + 4, 4), label, font=f, fill=(255, 220, 140))
    sheet.paste(im.convert("RGB").resize((W * 2, H * 2), Image.Resampling.NEAREST), (i * (W * 2 + 8), 28))
out = ROOT / "preview" / "upscale_lab" / "diff_matte_demo.png"
sheet.save(out)
print("saved", out)
