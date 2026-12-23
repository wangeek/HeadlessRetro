"""Build contact sheets for HDcube block probe: native nearest4 | ScaleFX4 | HDcube4Compact4."""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
OUT = HERE / "results" / "hdcube_block_probe"
SHEETS = OUT / "sheets"
SHEETS.mkdir(parents=True, exist_ok=True)


def checker(size):
    im = Image.new("RGB", size, (80, 80, 80)); d = ImageDraw.Draw(im)
    for y in range(0, size[1], 8):
        for x in range(0, size[0], 8):
            if (x // 8 + y // 8) % 2:
                d.rectangle([x, y, x + 7, y + 7], fill=(112, 112, 112))
    return im


def panel(key, game, path, is_alpha, target_w=400):
    im = (path if isinstance(path, Image.Image) else Image.open(path)).convert("RGBA" if is_alpha else "RGB")
    if is_alpha:
        bg = checker(im.size).convert("RGBA"); bg.alpha_composite(im); im = bg.convert("RGB")
    im = im.convert("RGB")
    w, h = im.size
    nh = max(1, round(target_w * h / w))
    return im.resize((target_w, nh), Image.Resampling.LANCZOS)


def sheet(rows, outname, panel_w=400):
    """rows: list of (title, native, sfx, hd) PIL images all same dims for a row."""
    lab = 18; rowgap = 6
    heights = [20 + r[1].height + rowgap for r in rows]
    total_h = sum(heights); sw = panel_w * 3
    s = Image.new("RGB", (sw, total_h), (16, 16, 16)); d = ImageDraw.Draw(s)
    y = 0
    for title, n, a, b in rows:
        d.text((4, y + 2), f"{title}   |  left=native nearest4  centre=ScaleFX4  right=HDcube4Compact4", fill=(255, 255, 255))
        y += lab
        for i, im in enumerate((n, a, b)):
            s.paste(im, (i * panel_w, y))
        y += n.height + rowgap
    s.save(SHEETS / outname)
    print(outname, s.size)


def main():
    data = json.loads((OUT / "block_probe.json").read_text(encoding="utf-8"))
    rows_cmd = []; rows_town = []; rows_other = []
    for s in data["samples"]:
        k = s["key"]; a = s["alpha"]
        n4 = Image.open(OUT / "native" / f"{k}.png").convert("RGB").resize((s["width"] * 4, s["height"] * 4), Image.Resampling.NEAREST)
        sfx = Image.open(OUT / "scalefx4" / f"{k}.png")
        hd = Image.open(OUT / "hdcube4compact" / (f"{k}__rgba.png" if a else f"{k}.png"))
        if a:
            # all three inputs become RGBA; native-nearest uses the same 4x alpha for display only
            n4 = Image.merge("RGBA", (*n4.split(), sfx.getchannel("A")))
            sfx = sfx.convert("RGBA"); hd = hd.convert("RGBA")
        title = f"{k} {s['width']}x{s['height']} {s['group']}"
        if s["game"] == "CMDJ2":
            rows_cmd.append((title, n4, sfx, hd))
        elif s["variant_id"] in ("mb_d61f4daa2f53", "mb_f5dbf5a4c476", "mb_e2bc21717355", "mb_552f0d5235bc",
                                 "mb_305c7e6f3e79", "mb_78477a01e3b7", "mb_77dc34e982c7", "mb_009e28b51b14",
                                 "mb_ad198f85a144", "mb_94f0b739dff6"):
            rows_town.append((title, n4, sfx, hd))
        else:
            rows_other.append((title, n4, sfx, hd))
    for name, src, out in (("cmdj2", rows_cmd, "cmdj2_blocks.png"), ("town", rows_town, "sword_town_blocks.png"), ("other", rows_other, "sword_overlay_blocks.png")):
        # resize all panels to 400 wide for the sheet
        rs = []
        for t, n, a, b in src:
            rs.append((t, panel("", "", n, n.mode == "RGBA"), panel("", "", a, a.mode == "RGBA"), panel("", "", b, b.mode == "RGBA")))
        sheet(rs, out, 400)
    # a couple of full-res side-by-side uses for detail inspection
    for k in ("cmdj2_mb8_fc8a2c2d5bdccbaa", "cmdj2_mb8_ae46436e0afb5640", "sword_mb_eb93c8e616da", "sword_mb_d61f4daa2f53"):
        s = next(x for x in data["samples"] if x["key"] == k); a = s["alpha"]
        sfx = Image.open(OUT / "scalefx4" / f"{k}.png").convert("RGBA" if a else "RGB")
        hd = Image.open(OUT / "hdcube4compact" / (f"{k}__rgba.png" if a else f"{k}.png")).convert("RGBA" if a else "RGB")
        n4 = Image.open(OUT / "native" / f"{k}.png").convert("RGB").resize(sfx.size, Image.Resampling.NEAREST)
        # keep side-by-side at native 4x resolution on dark background
        W = sfx.width; H = sfx.height
        out = Image.new("RGB", (W * 3, H + 18), (16, 16, 16))
        for i, im in enumerate((n4, sfx, hd)):
            if a:
                bg = Image.new("RGBA", im.size, (85, 85, 85, 255)); bg.alpha_composite(im.convert("RGBA")); im = bg.convert("RGB")
            out.paste(im.convert("RGB"), (i * W, 18))
        d = ImageDraw.Draw(out); d.text((4, 2), "native nearest4 | ScaleFX4 | HDcube4Compact4", fill="white")
        out.save(OUT / f"full_{k}.png"); print("full", k, out.size)


if __name__ == "__main__":
    main()
