"""Repeatedly advance CMDJ2 dialogue with Enter and screenshot each step.

Used while exploring: run a few presses, look at the contact sheet, repeat or
switch to arrow keys / Esc depending on what the screen shows.
"""
from __future__ import annotations

import argparse

from PIL import Image

import play_session as ps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start-ms", type=int, required=True)
    ap.add_argument("--step-ms", type=int, default=300)
    ap.add_argument("--count", type=int, default=8)
    ap.add_argument("--key", default="enter")
    ap.add_argument("--prefix", default="dlg")
    args = ap.parse_args()

    t = args.start_ms
    paths = []
    for i in range(args.count):
        ps.request("POST", "/api/input/key?wait=false", {"key": args.key})
        t += args.step_ms
        ps.resume_to(t)
        png = ps.request("GET", "/api/screenshot")
        p = ps.OUT / f"shot_{args.prefix}_{i:02d}_t{t}.png"
        p.write_bytes(png)
        paths.append(p)
        print(i, t, len(png), flush=True)
    # contact sheet: 4 columns, scaled to 320x200 tiles
    cols = 4
    rows = (len(paths) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * 320, rows * 200), (20, 20, 20))
    for i, p in enumerate(paths):
        im = Image.open(p).convert("RGB").resize((320, 200), Image.Resampling.NEAREST)
        sheet.paste(im, ((i % cols) * 320, (i // cols) * 200))
    out = ps.OUT / f"sheet_{args.prefix}_t{t}.png"
    sheet.save(out)
    print("sheet", out)


if __name__ == "__main__":
    main()
