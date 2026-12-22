"""Comparison sheets/metrics for ScaleFX2x -> SwinIR x4 -> 8x (no downsample)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
RES = HERE / "results" / "swinir_probe"
INP = RES / "inputs"
OUT = RES / "after_scalefx2"
STEMS = ["sword_frame_7040", "sword_block_d61_176x144", "cmdj2_state0050", "cmdj2_state0307"]


def grad_stats(rgb):
    a = rgb.astype(np.float32)
    l = 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]
    gy, gx = np.gradient(l)
    g = np.hypot(gx, gy)
    return {"mean_grad": round(float(g.mean()), 3),
            "p95_grad": round(float(np.percentile(g, 95)), 3),
            "edge_density_thr12": round(float((g > 12).mean()), 4)}


def main():
    result = json.loads((OUT / "result.json").read_text(encoding="utf-8"))
    rows = {}
    for stem in STEMS:
        native = Image.open(INP / f"{stem}.png").convert("RGB")
        sfx2 = Image.open(INP / f"{stem}__scalefx2.png").convert("RGB")
        out = Image.open(OUT / f"{stem}__swinir_sfx2_x4_x8.png").convert("RGB")
        ref = Image.open(OUT / f"{stem}__sfx2_lanczos4x_ref_x8.png").convert("RGB")
        # for viewing only: native nearest 8x and SFX2 nearest 4x
        n8 = native.resize((native.width * 8, native.height * 8), Image.Resampling.NEAREST)
        s2x4 = sfx2.resize(out.size, Image.Resampling.NEAREST)
        a = np.asarray(out); b = np.asarray(ref)
        d = np.abs(a.astype(np.int16) - b.astype(np.int16))
        rows[stem] = {
            "sizes": {"native": native.size, "sfx2": sfx2.size, "output_x8": out.size},
            "grad": {"sfx2_lanczos_x8_ref": grad_stats(b), "swinir_after_sfx2_x8": grad_stats(a)},
            "vs_ref": {"mean_abs": round(float(d.mean()), 3), "max": int(d.max()),
                       "frac_gt8": round(float((d.max(axis=2) > 8).mean()), 4),
                       "frac_gt16": round(float((d.max(axis=2) > 16).mean()), 4)},
            "client_elapsed_s": result["cases"][stem]["elapsed_s"],
        }
        # 2x2 preview: nearest8 (bicubic for preview downsample), SFX2->nearest4x,
        # SFX2->Lanczos4x (plain interpolation), SFX2->SwinIR x4
        panels = [("native nearest 8x (preview)", n8),
                  ("SFX2 input, nearest 4x (preview)", s2x4),
                  ("SFX2 -> Lanczos 4x (plain 8x ref)", ref),
                  ("SFX2 -> SwinIR-S x4 (final 8x, no down)", out)]
        W, H = 640, 400
        sheet = Image.new("RGB", (W * 2, (H + 20) * 2), (16, 16, 16))
        for i, (label, im) in enumerate(panels):
            # preview resample only; individual full-res files are untouched
            th = im.convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
            x, y = (i % 2) * W, (i // 2) * (H + 20)
            sheet.paste(th, (x, y + 20))
            ImageDraw.Draw(sheet).text((x + 4, y + 3), label, fill=(255, 255, 255))
        sheet.save(RES / f"compare_after_scalefx2_{stem}.png")
    (OUT / "analysis.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(rows, ensure_ascii=False, indent=2)[:4500])


if __name__ == "__main__":
    main()
