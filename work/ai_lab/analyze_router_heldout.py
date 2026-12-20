"""Held-out block and palette generalization check for texture router metrics."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
A = ROOT / "work/rustdos_vram_stream/sword/memory_assets"
OUT = Path(__file__).resolve().parent / "results/router_analysis"
OUT.mkdir(parents=True, exist_ok=True)
THRESH_LAP = 2250.288
THRESH_ENT = 3.095


def auc(neg, pos):
    n = 0.0
    for a in pos:
        for b in neg:
            n += 1.0 if a > b else 0.5 if a == b else 0.0
    return n / (len(neg) * len(pos))


def metrics(rgb: np.ndarray):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    gy, gx = np.gradient(lum)
    lap = np.zeros_like(lum)
    lap[1:-1, 1:-1] = lum[1:-1, 2:] + lum[1:-1, :-2] + lum[2:, 1:-1] + lum[:-2, 1:-1] - 4 * lum[1:-1, 1:-1]
    cells = []
    H, W = lum.shape
    for y in range(0, H, 16):
        for x in range(0, W, 16):
            L = lum[y:y+16, x:x+16]
            hist, _ = np.histogram(L, bins=32, range=(0, 255))
            p = hist.astype(float) / hist.sum(); nz = p[p > 0]
            ent = float(-(nz * np.log2(nz)).sum())
            Gx = gx[y:y+16, x:x+16]; Gy = gy[y:y+16, x:x+16]
            Jxx = float((Gx*Gx).mean()); Jyy = float((Gy*Gy).mean()); Jxy = float((Gx*Gy).mean())
            tr = Jxx + Jyy; disc = math.sqrt(max(0.0, (Jxx-Jyy)**2 + 4*Jxy*Jxy))
            coh = ((tr+disc)/2 - (tr-disc)/2) / (tr + 1e-6)
            cells.append({"x": x, "y": y, "entropy": ent, "laplacian_var": float(lap[y:y+16, x:x+16].var()),
                          "coherence": coh})
    return cells


def main():
    variants = [json.loads(l) for l in (A / "variants.jsonl").open(encoding="utf-8")]
    targets = [v for v in variants if v["shape"] == "rect" and v["width"] == 176 and v["height"] == 144]
    targets.sort(key=lambda v: -v["occurrence_count"])
    per_block = []
    all_pure = []
    for v in targets:
        pid = v["palette_ids"][0]
        im = Image.open(A / "native_rgba" / f"{v['variant_id']}__{pid}.png").convert("RGBA")
        a = np.array(im)
        rgb = a[..., :3].astype(np.float64); r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
        gm = (a[..., 3] > 0) & (r > 105) & (r > g * 1.22) & (g > b * 1.05) & (b < 145) & (r - b > 55)
        cells = metrics(rgb)
        labels = []
        for c in cells:
            x, y = c["x"], c["y"]
            c["ground_frac"] = float(gm[y:y+16, x:x+16].mean())
        pure = [c for c in cells if c["ground_frac"] >= 0.9 or c["ground_frac"] <= 0.1]
        # fixed in-sample threshold -> held-out block
        if pure:
            truth = np.array([c["ground_frac"] >= 0.5 for c in pure])
            pred_lap = np.array([c["laplacian_var"] > THRESH_LAP for c in pure])
            pred_ent = np.array([c["entropy"] < THRESH_ENT for c in pure])
            pos = [c["laplacian_var"] for c in pure if c["ground_frac"] >= 0.9]
            neg = [c["laplacian_var"] for c in pure if c["ground_frac"] <= 0.1]
            block_res = {
                "variant_id": v["variant_id"], "palette_id": pid,
                "ground_ratio": round(float(gm.mean()), 3),
                "cells": len(cells), "pure_cells": len(pure),
                "pure_ground_cells": int(sum(c["ground_frac"] >= 0.9 for c in pure)),
                "pure_struct_cells": int(sum(c["ground_frac"] <= 0.1 for c in pure)),
                "lapvar_accuracy_fixed_threshold": round(float((pred_lap == truth).mean()), 3) if len(pure) else None,
                "entropy_accuracy_fixed_threshold": round(float((pred_ent == truth).mean()), 3) if len(pure) else None,
                "lapvar_auc": round(auc(neg, pos), 3) if pos and neg else None,
            }
            per_block.append(block_res)
            all_pure.extend([(c, v["variant_id"]) for c in pure])
        else:
            per_block.append({"variant_id": v["variant_id"], "ground_ratio": round(float(gm.mean()), 3),
                              "pure_cells": 0})
    # pooled over all pure cells from held-out blocks (includes first block)
    pos = [c["laplacian_var"] for c, _ in all_pure if c["ground_frac"] >= 0.9]
    neg = [c["laplacian_var"] for c, _ in all_pure if c["ground_frac"] <= 0.1]
    pooled_auc = auc(neg, pos) if pos and neg else None
    out = {"thresholds": {"laplacian_var": THRESH_LAP, "entropy": THRESH_ENT},
           "blocks": per_block, "pooled_pure_cells": len(all_pure),
           "pooled_lapvar_auc": round(pooled_auc, 3) if pooled_auc is not None else None}
    (OUT / "router_heldout.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
