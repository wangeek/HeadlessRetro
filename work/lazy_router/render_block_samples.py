"""Render a spread of typical merged CMDJ2 block variants to PNG + index sheets.

Uses the occurrence's own palette to turn palette-index block pixels into RGB.
Writes:
  work/cmdj2/planar_block_assets/samples/samples_index.json
  .../samples/<variant_id>_x4.png
  .../samples/overview_dialogue_ui.png
  .../samples/overview_gameplay.png
  .../samples/mb8_fc8a2c2d5bdccbaa__occurrences.png
  .../samples/mb8_7a8f8e5d547e8539__occurrences.png
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BLK = ROOT / "work/cmdj2/planar_block_assets"
TILE = ROOT / "work/cmdj2/planar_tile_assets"
OUT = BLK / "samples"

GROUP_DIALOGUE = [
    "mb8_fc8a2c2d5bdccbaa",
    "mb8_aedb21d708b17de6",
    "mb8_ae46436e0afb5640",
    "mb8_acd41d47311ab118",
    "mb8_4d8504328fd3bed8",
    "mb8_fdb7666a29110cab",
]
GROUP_GAMEPLAY = [
    "mb8_7a8f8e5d547e8539",
    "mb8_70f18a2ddbb8f417",
    "mb8_5e506b092e0217d2",
    "mb8_158262acc87baefc",
    "mb8_ae21a9bee2aa5689",
    "mb8_87e4ccebd9c038ca",
]


def load():
    vs = {b["variant_id"]: b for b in map(json.loads, (BLK / "block_variants.jsonl").open(encoding="utf-8"))}
    occ = [json.loads(l) for l in (BLK / "block_occurrences.jsonl").open(encoding="utf-8")]
    by = {}
    for o in occ:
        by.setdefault(o["variant_id"], []).append(o)
    pals = {p["palette_id"]: p for p in map(json.loads, (TILE / "palettes.jsonl").open(encoding="utf-8"))}
    return vs, by, pals


def rgb_of(v, occurrence, pals):
    idx = np.frombuffer(bytes.fromhex(v["index_hex"]), dtype=np.uint8).reshape(v["height"], v["width"])
    p = pals[occurrence["palette_id"]]
    pal = np.frombuffer(bytes.fromhex(p["palette_hex"]), dtype=np.uint8).reshape(256, 3).astype(np.int32)
    if not p["dac8"]:
        pal = np.minimum(255, pal << 2)
    return pal[idx.astype(np.int32) & p["dac_mask"]].astype(np.uint8)


def label_strip(width, text, height=18):
    img = Image.new("RGB", (width, height), (16, 16, 16))
    ImageDraw.Draw(img).text((4, 3), text, fill=(235, 235, 235))
    return img


def overview(group, path, cols=2):
    vs, by, pals = load()
    items = [(bid, vs[bid], by[bid][0]) for bid in group]
    cell_w = 660
    # compute each row panel
    panels = []
    for bid, v, oc in items:
        rgb = rgb_of(v, oc, pals)
        # scale to a readable size: up to 2x, fit cell width 640
        s = min(2, max(1, 640 // max(v["width"], 1)))
        im = Image.fromarray(rgb).resize((v["width"] * s, v["height"] * s), Image.Resampling.NEAREST)
        p = Image.new("RGB", (cell_w, im.height + 34), (30, 30, 30))
        p.paste(im, (0, 34))
        txt = f"{bid}  {v['width']}x{v['height']}px  occ={v['occurrence_count']}  t={oc['time_ms_approx']:.0f}ms"
        p.paste(label_strip(cell_w, txt), (0, 0))
        panels.append(p)
    rows = (len(panels) + cols - 1) // cols
    row_h = [max(panels[r * cols + c].height for c in range(cols) if r * cols + c < len(panels)) for r in range(rows)]
    sheet = Image.new("RGB", (cols * cell_w, sum(row_h)), (16, 16, 16))
    y = 0
    for r in range(rows):
        for c in range(cols):
            i = r * cols + c
            if i < len(panels):
                sheet.paste(panels[i], (c * cell_w, y))
        y += row_h[r]
    sheet.save(path)
    return sheet.size


def occurrences_sheet(bid, path, maxn=4):
    vs, by, pals = load()
    v = vs[bid]
    rows = by[bid][:maxn]
    # stack, 2x nearest
    outw = v["width"] * 2
    ims = []
    for oc in rows:
        rgb = rgb_of(v, oc, pals)
        im = Image.fromarray(rgb).resize((v["width"] * 2, v["height"] * 2), Image.Resampling.NEAREST)
        c = Image.new("RGB", (outw, im.height + 18), (30, 30, 30))
        c.paste(im, (0, 18))
        c.paste(label_strip(outw, f"occurrence t={oc['time_ms_approx']:.0f}ms  palette={oc['palette_id']}  state={oc['state_index']}"), (0, 0))
        ims.append(c)
    sh = Image.new("RGB", (outw, sum(i.height for i in ims)), (16, 16, 16))
    y = 0
    for im in ims:
        sh.paste(im, (0, y)); y += im.height
    sh.save(path)
    return sh.size


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    vs, by, pals = load()
    index = {"groups": {}, "samples": {}}
    for gname, group in (("dialogue_ui", GROUP_DIALOGUE), ("gameplay", GROUP_GAMEPLAY)):
        index["groups"][gname] = group
        for bid in group:
            v = vs[bid]
            oc = by[bid][0]
            rgb = rgb_of(v, oc, pals)
            p = OUT / f"{bid}_x4.png"
            Image.fromarray(rgb).resize((v["width"] * 4, v["height"] * 4), Image.Resampling.NEAREST).save(p)
            index["samples"][bid] = {
                "group": gname,
                "variant_id": bid,
                "width": v["width"], "height": v["height"],
                "tile_width": v["tile_width"], "tile_height": v["tile_height"],
                "occurrence_count": v["occurrence_count"],
                "state_count": v["state_count"],
                "first_ms": oc["time_ms_approx"],
                "palette_id": oc["palette_id"],
                "first_occurrence": oc,
                "image": p.name,
            }
    for pth, group in ((OUT / "overview_dialogue_ui.png", GROUP_DIALOGUE),
                       (OUT / "overview_gameplay.png", GROUP_GAMEPLAY)):
        print(pth.name, overview(group, pth))
    for bid, name in (
        ("mb8_fc8a2c2d5bdccbaa", "mb8_fc8a2c2d5bdccbaa__occurrences.png"),
        ("mb8_7a8f8e5d547e8539", "mb8_7a8f8e5d547e8539__occurrences.png"),
    ):
        print(name, occurrences_sheet(bid, OUT / name))
    (OUT / "samples_index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
