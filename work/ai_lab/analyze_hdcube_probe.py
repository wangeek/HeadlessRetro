"""Analyze direct HDcube probe vs existing 4x baselines on the same inputs."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
RES = HERE / "results" / "hdcube_probe"
SW = HERE / "results" / "swinir_probe"
STEMS = ["sword_frame_7040", "sword_block_d61_176x144", "cmdj2_state0050", "cmdj2_state0307"]
MODELS = ["hdcube4compact", "hdcube4digitalcompact", "hdcube4digitalA", "hdcube4digitalB", "hdcube3"]


def gs(rgb):
    a = rgb.astype(np.float32)
    l = 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]
    gy, gx = np.gradient(l)
    g = np.hypot(gx, gy)
    return {"mean_grad": round(float(g.mean()), 3),
            "p95_grad": round(float(np.percentile(g, 95)), 3),
            "edge_density_thr12": round(float((g > 12).mean()), 4)}


def main():
    rows = {}
    for stem in STEMS:
        native = np.asarray(Image.open(SW / "inputs" / f"{stem}.png").convert("RGB"))
        h, w = native.shape[:2]
        nearest = np.asarray(Image.open(SW / "inputs" / f"{stem}__nearest4.png").convert("RGB"))
        bicubic = np.asarray(Image.open(SW / "inputs" / f"{stem}__bicubic4.png").convert("RGB"))
        sfx = np.asarray(Image.open(SW / "inputs" / f"{stem}__scalefx4.png").convert("RGB"))
        swin = np.asarray(Image.open(SW / "outputs" / f"{stem}__swinir_s_x4.png").convert("RGB"))
        rec = {"baselines": {"nearest": gs(nearest), "bicubic": gs(bicubic),
                             "scalefx": gs(sfx), "raw_swinir": gs(swin)}, "models": {}}
        panels = [("nearest4", nearest), ("bicubic4", bicubic), ("ScaleFX 4x", sfx),
                  ("raw SwinIR-S x4", swin)]
        for m in MODELS:
            a = np.asarray(Image.open(RES / "outputs" / f"{stem}__{m}.png").convert("RGB"))
            down = np.asarray(Image.fromarray(a).resize((w, h), Image.Resampling.BOX)).astype(np.int16)
            rec["models"][m] = {"grad": gs(a), "mean_abs_color_drift_vs_native_boxavg": round(float(np.abs(down - native.astype(np.int16)).mean()), 3)}
            panels.append((m, a))
        rows[stem] = rec

        # contact sheet (3 cols x 3 rows): native baselines + 5 HDcube models
        cols, cw, ch, lab = 3, 426, 266, 17
        rows_n = (len(panels) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * cw, rows_n * (ch + lab)), (16, 16, 16))
        for i, (name, arr) in enumerate(panels):
            th = Image.fromarray(arr).resize((cw, ch), Image.Resampling.LANCZOS)
            x, y = (i % cols) * cw, (i // cols) * (ch + lab)
            sheet.paste(th, (x, y + lab))
            ImageDraw.Draw(sheet).text((x + 4, y + 2), name, fill=(255, 255, 255))
        sheet.save(RES / f"compare_models_{stem}.png")
    (RES / "analysis.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    for stem, r in rows.items():
        print("==", stem)
        for k, v in r["baselines"].items():
            print(f"  {k:14s} grad {v['mean_grad']:6.2f} edge {v['edge_density_thr12']:.4f}")
        for k, v in r["models"].items():
            print(f"  {k:22s} grad {v['grad']['mean_grad']:6.2f} edge {v['grad']['edge_density_thr12']:.4f} drift {v['mean_abs_color_drift_vs_native_boxavg']}")


if __name__ == "__main__":
    main()
