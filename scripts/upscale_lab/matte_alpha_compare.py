from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
LAB = ROOT / "preview" / "upscale_lab"
src = Image.open(LAB / "esrgan_anime6b.png").convert("RGB")
W, H = src.size
mask_lr = Image.open(ROOT / "work" / "sam_worker_test" / "character_mask_1.png").convert("L")
mask_soft = mask_lr.resize((W, H), Image.Resampling.BICUBIC)
mask_hard = mask_soft.point(lambda v: 255 if v > 127 else 0)

def on_checker(im):
    bg = Image.new("RGB", (W, H), (40, 40, 48))
    d = ImageDraw.Draw(bg)
    for y in range(0, H, 32):
        for x in range(0, W, 32):
            if ((x // 32) + (y // 32)) % 2 == 0:
                d.rectangle((x, y, x + 31, y + 31), fill=(68, 68, 78))
    bg.paste(im, (0, 0), im)
    return bg

a = src.convert("RGBA")
a.putalpha(mask_soft)
b = src.convert("RGBA")
b.putalpha(mask_hard)
print("soft alpha levels:", len(np.unique(np.asarray(mask_soft))), "partial:", int(((np.asarray(mask_soft) > 0) & (np.asarray(mask_soft) < 255)).sum()))
print("hard alpha levels:", len(np.unique(np.asarray(mask_hard))))
box = (430, 60, 1000, 620)
ca = on_checker(a).crop(box)
cb = on_checker(b).crop(box)
w, h = ca.size
sheet = Image.new("RGB", (w * 2 + 24, h + 40), (20, 21, 28))
d = ImageDraw.Draw(sheet)
try:
    f = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 18)
except Exception:
    f = ImageFont.load_default()
d.text((4, 6), "HARD alpha (BUG: thresholded mask -> 0/255) => stair-step jaggies", font=f, fill=(255, 150, 150))
d.text((w + 20, 6), "FIXED: soft bicubic alpha (no threshold) => 172 levels AA", font=f, fill=(150, 255, 170))
sheet.paste(cb, (0, 36))
sheet.paste(ca, (w + 24, 36))
sheet.save(LAB / "matte_soft_vs_hard.png")
print("wrote", LAB / "matte_soft_vs_hard.png", sheet.size)
