#!/usr/bin/env python3
"""Build the labelled baseline-vs-HD comparison sheet used in the README.

Requires the preview tours to exist (preview/play/{nearest,hd}.png). Uses Pillow
only, plus a system sans font when one can be found.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]


def font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for name in ("arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf"):
        for base in (Path(r"C:\Windows\Fonts"), Path("/usr/share/fonts/truetype/dejavu"), Path("/Library/Fonts")):
            p = base / name
            if p.exists():
                try:
                    return ImageFont.truetype(str(p), size)
                except Exception:
                    pass
    return ImageFont.load_default()


def main() -> None:
    play = ROOT / "preview" / "play"
    near = Image.open(play / "nearest.png").convert("RGB")
    hd = Image.open(play / "hd.png").convert("RGB")
    w, h = near.size
    pad = 24
    gap = 24
    top = 74
    bottom = 58
    sheet = Image.new("RGB", (w * 2 + pad * 2 + gap, h + top + bottom), (16, 18, 28))
    d = ImageDraw.Draw(sheet)
    f_title = font(26)
    f_small = font(18)
    d.text((pad, 20), "SAME RAW FRAME  -  RUNTIME COMPOSITE COMPARISON", font=f_title, fill=(244, 244, 244))
    d.text((pad, 54), "160x120 low-res frame, integer 4x output, 80 blocks per frame, 100% hash hits in this scene", font=f_small, fill=(148, 176, 194))

    x2 = pad + w + gap
    d.rounded_rectangle((pad - 1, top - 1, pad + w, top + h), radius=2, outline=(51, 60, 87), width=2)
    sheet.paste(near, (pad, top))
    sheet.paste(hd, (x2, top))
    d.rectangle((x2 - 1, top - 1, x2 + w, top + h), outline=(255, 205, 117), width=2)

    d.text((pad, top + h + 14), "BASELINE: nearest-neighbour 4x of the low-res frame", font=f_small, fill=(148, 176, 194))
    d.text((x2, top + h + 14), "HRC OVERLAY: HD alpha tiles looked up by block hash", font=f_small, fill=(255, 205, 117))
    d.text((pad, top + h + 38), "zero AI at runtime  -  one 16-hex-block stat per tile  -  hot reload on manual edit", font=f_small, fill=(86, 108, 134))
    sheet.save(ROOT / "preview" / "comparison.png", optimize=True)
    print("wrote", ROOT / "preview" / "comparison.png", sheet.size)


if __name__ == "__main__":
    main()
