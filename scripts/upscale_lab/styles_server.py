#!/usr/bin/env python3
"""Second-style passes (server side):
   raw -> xBRZ 4x (C++ reference driver)
   raw -> RealESRGAN_x4plus_anime_6B (spandrel / CUDA)
   scalefx4x -> VTracer spline -> cairosvg (same size)
Inputs: styles/in/{name}_raw.png and {name}_scalefx4x.png
Outputs: styles/out/{name}_xbrz4x.png, _anime6b4x.png, _vtracer_sf4x.png
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image

HERE = Path(__file__).resolve().parent
IN = HERE / "in"
OUT = HERE / "out"
OUT.mkdir(exist_ok=True)
XBZ = HERE.parent / "xbrz" / "xbrz_driver"
MODEL = HERE.parent / "models" / "diffusion_pytorch_model.safetensors"
NAMES = ["moss_play", "moss_title", "richw_avatar"]

res = {}
import cairosvg
import vtracer

try:
    cfg = vtracer.Config(mode="spline", hierarchical="stacked", filter_speckle=4, color_precision=8,
                         layer_difference=16, corner_threshold=60, length_threshold=4.0,
                         max_iterations=10, splice_threshold=45, path_precision=2)
except Exception as e:  # noqa: BLE001
    print("config err", e)
    cfg = None

for name in NAMES:
    raw_im = Image.open(IN / f"{name}_raw.png").convert("RGBA")
    arr = np.asarray(raw_im, dtype=np.uint8).copy()
    h, w = arr.shape[:2]
    print("==", name, w, h, flush=True)
    r = {}
    # xBRZ
    a = arr.copy(); a.tofile("/tmp/in.rgba")
    t = time.time()
    p = subprocess.run([str(XBZ), "/tmp/in.rgba", "/tmp/out.rgba", str(w), str(h), "4"], capture_output=True, text=True)
    print(" xbrz", p.stdout.strip(), p.stderr[:100], round(time.time() - t, 2), flush=True)
    if p.returncode == 0:
        o = np.fromfile("/tmp/out.rgba", dtype=np.uint8).reshape(h * 4, w * 4, 4)
        Image.fromarray(o, "RGBA").save(OUT / f"{name}_xbrz4x.png")
        r["xbrz"] = {"seconds": round(time.time() - t, 2)}
    # VTracer on ScaleFX 4x
    sf = np.asarray(Image.open(IN / f"{name}_scalefx4x.png").convert("RGBA"), dtype=np.uint8)
    sh, sw = sf.shape[:2]
    t = time.time()
    svg = vtracer.convert_pixels(sf.tobytes(), sw, sh, cfg)
    t_svg = time.time() - t
    t = time.time()
    png = cairosvg.svg2png(bytestring=svg.encode("utf-8"), output_width=sw, output_height=sh)
    t_ras = time.time() - t
    (OUT / f"{name}_vtracer_sf4x.png").write_bytes(png)
    print(" vtracer", len(svg), "chars", round(t_svg, 1), "+", round(t_ras, 1), "sec", flush=True)
    r["vtracer_after_scalefx"] = {"svg_chars": len(svg), "seconds_svg": round(t_svg, 2), "seconds_raster": round(t_ras, 2)}
    res[name] = r
    # ESRGAN anime6b
    from spandrel import ModelLoader
    m = ModelLoader().load_from_file(str(MODEL))
    m.eval(); m.to("cuda")
    ten = torch.from_numpy(arr[:, :, :3].astype(np.float32) / 255.0).permute(2, 0, 1).unsqueeze(0).cuda()
    t = time.time()
    with torch.inference_mode():
        out = m(ten).clamp(0, 1)
    t_inf = time.time() - t
    o = out[0].detach().float().cpu().numpy().transpose(1, 2, 0)
    o = (o * 255).round().clip(0, 255).astype(np.uint8)
    Image.fromarray(o, "RGB").save(OUT / f"{name}_anime6b4x.png")
    print(" anime6b", tuple(o.shape), round(t_inf, 2), "s peakGB", round(torch.cuda.max_memory_allocated() / 1024**3, 2), flush=True)
    r["anime6b"] = {"seconds": round(t_inf, 2), "vram_peak_gb": round(torch.cuda.max_memory_allocated() / 1024**3, 2), "shape": list(o.shape)}
    del out, ten, m
    res[name] = r
    (OUT / "styles_results.json").write_text(json.dumps(res, indent=2))

print("DONE", json.dumps(res))
