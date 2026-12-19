"""Make a small preview sheet for the most frequent rectangular memory blocks."""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "sword" / "memory_assets"


def load_jsonl(path):
    return [json.loads(l) for l in path.open(encoding="utf-8") if l.strip()]


def main():
    variants = load_jsonl(ASSETS / "variants.jsonl")
    occurrences = load_jsonl(ASSETS / "occurrences.jsonl")
    first_palette = {}
    for o in occurrences:
        first_palette.setdefault(o["variant_id"], o["palette_id"])
    rects = [v for v in variants if v["shape"] == "rect"]
    rects.sort(key=lambda v: (-v["occurrence_count"], -(v["width"] * v["height"]), v["variant_id"]))
    top = rects[:6]
    scale = 2
    cols, rows = 3, 2
    tile_w, tile_h = 176 * scale, 144 * scale
    pad, label_h = 14, 34
    W = cols * (tile_w + pad) + pad
    H = rows * (tile_h + label_h + pad) + pad
    sheet = Image.new("RGB", (W, H), (28, 30, 34))
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 18)
    except Exception:
        font = ImageFont.load_default()
    for i, v in enumerate(top):
        x = pad + (i % cols) * (tile_w + pad)
        y = pad + (i // cols) * (tile_h + label_h + pad)
        pid = first_palette[v["variant_id"]]
        native_path = ASSETS / "native_rgba" / f"{v['variant_id']}__{pid}.png"
        im = Image.open(native_path).convert("RGBA")
        # checkerboard for transparent holes
        bg = Image.new("RGB", (v["width"], v["height"]), (55, 55, 60))
        bg.paste(im, (0, 0), im)
        bg = bg.resize((v["width"] * scale, v["height"] * scale), Image.Resampling.NEAREST)
        sheet.paste(bg, (x, y))
        label = f"{v['variant_id']}  {v['width']}x{v['height']}  x{v['occurrence_count']}"
        draw.text((x, y + tile_h + 4), label, fill=(235, 235, 235), font=font)
    out = ASSETS / "contact_sheet_top.png"
    sheet.save(out)
    print(out, sheet.size)
    for v in top:
        print(v["variant_id"], v["width"], v["height"], v["occurrence_count"], first_palette[v["variant_id"]])


if __name__ == "__main__":
    main()
