#!/usr/bin/env python3
"""VTracer comparison runs on the GPU server.

Inputs (uploaded next to this script):
  raw.png            320x200 SWORD frame (from preview/sword_sam/raw.png)
  scalefx_x3.png     2880x1800 ScaleFX-rs output (9x)
Outputs in out/:
  vtracer_direct_4x.png       raw (1x) -> vtracer -> SVG -> raster 4x
  scalefx_4x.png              ScaleFX 9x -> LANCZOS to 4x (reference for the pre-smooth route)
  vtracer_scalefx_4x.png      ScaleFX_4x -> vtracer -> SVG -> raster at same size
  vtracer_direct_1x.png       raw -> vtracer -> SVG -> raster at 1x (to see the raw trace noise)
Logs: timings and SVG sizes printed.
"""
from __future__ import annotations

import base64
import io
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
OUT.mkdir(exist_ok=True)

import numpy as np
from PIL import Image


def load(name):
    im = Image.open(HERE / name).convert("RGBA")
    return np.asarray(im), im.size


def get_config():
    try:
        import vtracer

        cfg = vtracer.Config(
            mode="spline",
            hierarchical="stacked",
            filter_speckle=4,
            color_precision=8,
            layer_difference=16,
            corner_threshold=60,
            length_threshold=4.0,
            max_iterations=10,
            splice_threshold=45,
            path_precision=2,
        )
        return cfg
    except Exception as exc:  # noqa: BLE001
        print("Config not accepted, using default:", repr(exc))
        return None


def rasterize(svg: str, out_w: int, out_h: int, out_file: Path) -> int:
    import cairosvg

    t0 = time.perf_counter()
    png = cairosvg.svg2png(bytestring=svg.encode("utf-8"), output_width=out_w, output_height=out_h)
    ms = (time.perf_counter() - t0) * 1000
    out_file.write_bytes(png)
    im = Image.open(io.BytesIO(png))
    print(f"  rasterize {out_file.name}: {im.size} {im.mode}, {len(png)} bytes, {ms:.0f}ms")
    return len(svg)


def run_vtracer(arr, size, out_w, out_h, out_file, cfg):
    import vtracer

    t0 = time.perf_counter()
    rgba = np.ascontiguousarray(arr, dtype=np.uint8)
    w, h = size
    svg = vtracer.convert_pixels(rgba.tobytes(), w, h, cfg)
    ms = (time.perf_counter() - t0) * 1000
    print(f"vtracer {w}x{h} -> SVG: {len(svg)} chars, {ms:.0f}ms; target {out_w}x{out_h}")
    (OUT / (out_file.stem + ".svg")).write_text(svg, encoding="utf-8")
    rasterize(svg, out_w, out_h, out_file)


def main():
    import vtracer
    print("vtracer module", getattr(vtracer, "__version__", "?"))
    cfg = get_config()

    arr, size = load("raw.png")
    print("raw", size, arr.shape)
    # 1) direct
    run_vtracer(arr, size, 1280, 800, OUT / "vtracer_direct_4x.png", cfg)
    run_vtracer(arr, size, 320, 200, OUT / "vtracer_direct_1x.png", cfg)

    # 2) ScaleFX 9x -> 4x
    if (HERE / "scalefx_x3.png").exists():
        sf = Image.open(HERE / "scalefx_x3.png").convert("RGBA")
        print("scalefx input", sf.size)
        t0 = time.perf_counter()
        sf4 = sf.resize((1280, 800), Image.Resampling.LANCZOS)
        sf4.save(OUT / "scalefx_4x.png")
        print("scalefx 9x -> 4x LANCZOS", round(time.perf_counter() - t0, 2), "s")
        run_vtracer(np.asarray(sf4), (1280, 800), 1280, 800, OUT / "vtracer_scalefx_4x.png", cfg)
    # 3) also vtracer on ScaleFX 9x directly at 9x (un-downsampled)
    if (HERE / "scalefx_x3.png").exists():
        sf = Image.open(HERE / "scalefx_x3.png").convert("RGBA")
        run_vtracer(np.asarray(sf), sf.size, 2880, 1800, OUT / "vtracer_scalefx_9x.png", cfg)


if __name__ == "__main__":
    main()
