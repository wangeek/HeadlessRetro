"""Evaluate cheap local texture statistics as a ground/structure router.

Uses the coarse color mask only as a proxy label. For each 16x16 cell (SWORD
block is 11x9 cells) compute local luminance entropy, Laplacian variance,
structure-tensor orientation coherence and edge density. Report separability
(AUC, best threshold accuracy) for interior cells only.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
BLOCK = HERE / "inputs/layer_split/raw_block_176x144.png"
MASK = HERE / "inputs/layer_split/ground_mask_176x144.png"
OUT = HERE / "results" / "router_analysis"
OUT.mkdir(parents=True, exist_ok=True)


def auc(neg, pos):
    # probability that a random ground cell scores higher than a random structure cell
    n = 0.0
    for a in pos:
        for b in neg:
            n += 1.0 if a > b else 0.5 if a == b else 0.0
    return n / (len(neg) * len(pos))


def best_threshold(pos, neg, higher_is_ground):
    vals = sorted(set([*pos, *neg]))
    if len(vals) < 2:
        return None
    candidates = [(vals[i] + vals[i + 1]) / 2 for i in range(len(vals) - 1)]
    best = None
    for th in candidates:
        if higher_is_ground:
            tp = sum(x > th for x in pos); tn = sum(x <= th for x in neg)
        else:
            tp = sum(x < th for x in pos); tn = sum(x >= th for x in neg)
        acc = (tp + tn) / (len(pos) + len(neg))
        if best is None or acc > best[0]:
            best = (acc, th)
    return {"accuracy": round(best[0], 3), "threshold": round(best[1], 3)}


def main():
    rgb = np.array(Image.open(BLOCK).convert("RGB"), dtype=np.float32)
    mask = np.array(Image.open(MASK).convert("L")) > 127
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    # Sobel-ish central gradients
    gy, gx = np.gradient(lum)
    # Laplacian (five-point)
    lap = np.zeros_like(lum)
    lap[1:-1, 1:-1] = (lum[1:-1, 2:] + lum[1:-1, :-2] + lum[2:, 1:-1] + lum[:-2, 1:-1] - 4 * lum[1:-1, 1:-1])

    cells = []
    H, W = lum.shape
    for y in range(0, H, 16):
        for x in range(0, W, 16):
            frac = float(mask[y : y + 16, x : x + 16].mean())
            L = lum[y : y + 16, x : x + 16]
            Gx = gx[y : y + 16, x : x + 16]
            Gy = gy[y : y + 16, x : x + 16]
            Lp = lap[y : y + 16, x : x + 16]
            # luminance histogram entropy (32 bins)
            hist, _ = np.histogram(L, bins=32, range=(0, 255))
            p = hist.astype(np.float64) / hist.sum()
            nz = p[p > 0]
            ent = float(-(nz * np.log2(nz)).sum())
            # structure tensor over the cell
            Jxx = float((Gx * Gx).mean()); Jyy = float((Gy * Gy).mean()); Jxy = float((Gx * Gy).mean())
            tr = Jxx + Jyy
            disc = math.sqrt(max(0.0, (Jxx - Jyy) ** 2 + 4 * Jxy * Jxy))
            l1 = (tr + disc) / 2; l2 = (tr - disc) / 2
            coh = (l1 - l2) / (l1 + l2 + 1e-6)
            gradmag = np.sqrt(Gx * Gx + Gy * Gy)
            cells.append({
                "x": x, "y": y, "ground_frac": round(frac, 3),
                "entropy": round(ent, 3),
                "laplacian_var": round(float(Lp.var()), 3),
                "coherence": round(coh, 4),
                "edge_density_gt12": round(float((gradmag > 12).mean()), 3),
                "mean_grad": round(float(gradmag.mean()), 3),
            })

    gcells = [c for c in cells if c["ground_frac"] >= 0.9]
    scells = [c for c in cells if c["ground_frac"] <= 0.1]
    mixed = len(cells) - len(gcells) - len(scells)
    metrics = ["entropy", "laplacian_var", "coherence", "edge_density_gt12", "mean_grad"]
    out = {
        "cells_total": len(cells), "ground_cells": len(gcells), "structure_cells": len(scells),
        "mixed_cells_excluded": mixed, "metrics": {},
    }
    for m in metrics:
        pos = [c[m] for c in gcells]; neg = [c[m] for c in scells]
        a = auc(neg, pos)
        higher_is_ground = a >= 0.5
        a2 = a if a >= 0.5 else 1 - a
        th = best_threshold(pos, neg, higher_is_ground)
        out["metrics"][m] = {
            "ground_mean": round(float(np.mean(pos)), 3), "ground_std": round(float(np.std(pos)), 3),
            "structure_mean": round(float(np.mean(neg)), 3), "structure_std": round(float(np.std(neg)), 3),
            "auc_ground_vs_structure": round(a, 3),
            "separability_auc": round(a2, 3),
            "direction": "higher=ground" if higher_is_ground else "lower=ground",
            "best_threshold": th,
        }
    # write cell data and a short table
    (OUT / "router_cells.json").write_text(json.dumps(cells, indent=2), encoding="utf-8")
    (OUT / "router_stats.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    # produce a simple heatmap grid for coherence and entropy for eyeballing
    for metric, fname, fmt in [("coherence", "coherence_grid.png", "%.2f"),
                               ("entropy", "entropy_grid.png", "%.1f")]:
        sheet = Image.new("RGB", (11 * 72 + 10, 9 * 72 + 10), (25, 25, 28))
        from PIL import ImageDraw, ImageFont
        try: font = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 16)
        except Exception: font = ImageFont.load_default()
        dr = ImageDraw.Draw(sheet)
        for c in cells:
            cw = 70; cx = 5 + c["x"] // 16 * 72; cy = 5 + c["y"] // 16 * 72
            col = (80, 160, 90) if c["ground_frac"] >= 0.9 else (180, 90, 80) if c["ground_frac"] <= 0.1 else (100, 100, 110)
            dr.rectangle((cx, cy, cx + cw, cy + cw), fill=(int(20 + c["ground_frac"] * 80), 30, 30))
            dr.text((cx + 3, cy + 3), fmt % c[metric], fill=(235, 235, 235), font=font)
        sheet.save(OUT / fname)


if __name__ == "__main__":
    main()
