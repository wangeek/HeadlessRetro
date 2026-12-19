"""Paste a catalogued HD block back into a 9x frame at its recorded destination."""
from __future__ import annotations

import bisect
import json
from pathlib import Path

from PIL import Image

from build_memory_assets import (
    read_json_rows,
    read_stream,
    read_palettes,
    SourceContent,
    palette_rgb,
)

HERE = Path(__file__).resolve().parent
OUT = HERE / "sword"
ASSETS = OUT / "memory_assets"
TARGET_IC = 185_699_993


def main():
    rows = read_json_rows(OUT / "sword_v13.jsonl")
    stream, _ = read_stream(OUT / "sword_v13_vram.bin")
    palettes = read_palettes(OUT / "sword_v13_palette.bin")
    cc = SourceContent(OUT / "content")
    pic = [p["icount"] for p in palettes]

    buf = bytearray(320 * 200)
    target_pal = None
    for r in rows:
        ic = r["icount"]
        ev = stream.get(ic)
        if ev:
            for e in ev:
                if e[0] == 1:
                    buf[e[1]] = e[2]
                elif e[0] == 2:
                    _, src, dst, ln, h = e
                    buf[dst : dst + ln] = cc.get(h, ln)
                elif e[0] == 3:
                    _, off, ln, unit, val = e
                    pat = val.to_bytes(4, "little")[:unit]
                    for k in range(ln):
                        buf[off + k] = pat[k % unit]
        if ic == TARGET_IC:
            target_pal = palettes[bisect.bisect_right(pic, ic) - 1]
            break
    assert target_pal is not None
    rgb = palette_rgb(target_pal["raw"], target_pal["dac8"])
    rgba = bytearray(320 * 200 * 4)
    for i, b in enumerate(buf):
        rgba[i * 4 : i * 4 + 3] = rgb[b * 3 : b * 3 + 3]
        rgba[i * 4 + 3] = 255
    native = Image.frombytes("RGBA", (320, 200), bytes(rgba)).convert("RGB")
    background = native.resize((320 * 9, 200 * 9), Image.Resampling.NEAREST)

    # Find the catalogued rect occurrence at this state.
    occ = None
    for line in (ASSETS / "occurrences.jsonl").open(encoding="utf-8"):
        o = json.loads(line)
        if o["icount"] == TARGET_IC and o["shape"] == "rect":
            occ = o
            break
    assert occ is not None and occ["dest_width"] == 176
    hd_path = ASSETS / occ["hd"]
    hd = Image.open(hd_path).convert("RGBA")
    assert hd.size == (occ["dest_width"] * 9, occ["dest_height"] * 9)
    x, y = occ["dest_x"] * 9, occ["dest_y"] * 9
    composed = background.convert("RGBA")
    composed.alpha_composite(hd, (x, y))
    out = ASSETS / "placement_check_185699993.png"
    composed.convert("RGB").save(out)

    # Check: every opaque HD pixel is still exactly the HD pixel in the composite.
    comp = composed.crop((x, y, x + hd.width, y + hd.height))
    cp, hp = comp.load(), hd.load()
    differ = 0
    for yy in range(hd.height):
        for xx in range(hd.width):
            a = hp[xx, yy][3]
            if a and cp[xx, yy][:3] != hp[xx, yy][:3]:
                differ += 1
    report = {
        "variant_id": occ["variant_id"],
        "icount": TARGET_IC,
        "dest_bbox_native": occ["dest_bbox"],
        "hd_scale": 9,
        "hd_path": occ["hd"],
        "composite_path": out.name,
        "composite_size": composed.size,
        "opaque_pixels_checked": sum(1 for yy in range(hd.height) for xx in range(hd.width) if hp[xx, yy][3]),
        "opaque_pixels_mismatched": differ,
    }
    (ASSETS / "placement_check.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
