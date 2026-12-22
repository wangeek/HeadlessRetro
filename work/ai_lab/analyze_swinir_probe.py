"""Metrics + 2x2 comparison sheets for the SwinIR-S x4 ComfyUI probe."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "work" / "lazy_router"))
from lr import backends as B  # noqa: E402

RES = HERE / "results" / "swinir_probe"
INP = RES / "inputs"
OUT = RES / "outputs"

STEMS = ["sword_frame_7040", "sword_block_d61_176x144", "cmdj2_state0050", "cmdj2_state0307"]


def grad_mag_stats(rgb):
    a = rgb.astype(np.float32)
    l = 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]
    gy, gx = np.gradient(l)
    g = np.hypot(gx, gy)
    return {"mean_grad": round(float(g.mean()), 3),
            "p95_grad": round(float(np.percentile(g, 95)), 3),
            "edge_density_thr12": round(float((g > 12).mean()), 4)}


def box_down_frac(img, f):
    a = img.astype(np.float64)
    h, w = a.shape[0] // f * f, a.shape[1] // f * f
    return a[:h, :w].reshape(h // f, f, w // f, f, 3).mean(axis=(1, 3))


def main():
    meta = json.loads((RES / "swinir_probe.json").read_text(encoding="utf-8"))
    rows = {}
    for stem in STEMS:
        native = Image.open(INP / f"{stem}.png").convert("RGB")
        arrs = {
            "nearest": np.asarray(Image.open(INP / f"{stem}__nearest4.png").convert("RGB")),
            "bicubic": np.asarray(Image.open(INP / f"{stem}__bicubic4.png").convert("RGB")),
            "scalefx": np.asarray(Image.open(INP / f"{stem}__scalefx4.png").convert("RGB")),
            "swinir": np.asarray(Image.open(OUT / f"{stem}__swinir_s_x4.png").convert("RGB")),
        }
        n = np.asarray(native)
        rec = {}
        for name, arr in arrs.items():
            rec[name] = {"size": list(arr.shape[:2]), **grad_mag_stats(arr)}
            if name in ("bicubic", "scalefx", "swinir"):
                d = box_down_frac(arr, 4)
                yy = d.shape[0]
                rec[name]["mean_abs_color_drift_vs_native_boxavg"] = round(
                    float(np.abs(d - n[:yy].astype(np.float64)).mean()), 2)

        # 2x2 comparison sheet: native nearest | bicubic | ScaleFX | SwinIR (each scaled to 640 wide)
        panels = [("native nearest x4", arrs["nearest"]), ("bicubic x4", arrs["bicubic"]),
                  ("ScaleFX 9x->Lanczos4x", arrs["scalefx"]), ("SwinIR-S x4 (ComfyUI)", arrs["swinir"])]
        W0, H0 = native.size
        sw, sh = 640, int(round(640 * H0 / W0))
        sheet = Image.new("RGB", (1280, sh * 2 + 40), (16, 16, 16))
        for i, (label, arr) in enumerate(panels):
            im = Image.fromarray(arr).resize((sw, sh), Image.Resampling.LANCZOS)
            x, y = (i % 2) * 640, (i // 2) * (sh + 20)
            sheet.paste(im, (x, y + 20))
            ImageDraw.Draw(sheet).text((x + 4, y + 3), label, fill=(255, 255, 255))
        sheet.save(RES / f"compare_{stem}.png")
        rows[stem] = rec

    # timing of deterministic local ScaleFX baseline for comparison (same 4 inputs)
    times = {}
    for stem in STEMS:
        rgb = np.asarray(Image.open(INP / f"{stem}.png").convert("RGB"))
        t0 = time.perf_counter(); B.structure_backend(rgb, 4); dt = time.perf_counter() - t0
        times[stem] = round(dt, 3)
    out = {
        "metrics": rows,
        "swinir_client_times_s": {k: v["elapsed_s"] for k, v in meta["inputs"].items()},
        "scalefx_local_times_s": times,
        "determinism": meta["double_run"],
    }
    (RES / "analysis.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2)[:6000])


if __name__ == "__main__":
    main()
