"""Router v2: contrast-normalized Laplacian variance across all usable rect blocks.

The first raw Laplacian-variance test did not generalize cleanly. Normalizing by
the cell's luminance variance is affine-contrast invariant and may survive
palette/brightness changes. This script evaluates it with:
  - pooled AUC / best threshold on 16x16 pure cells,
  - leave-one-block-out threshold validation,
  - palette variants of the same block.
"""
from __future__ import annotations

import json
import math
import statistics
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
A = ROOT / "work/rustdos_vram_stream/sword/memory_assets"
OUT = Path(__file__).resolve().parent / "results/router_analysis"
OUT.mkdir(parents=True, exist_ok=True)


def auc(pos, neg):
    if not pos or not neg:
        return None
    n = 0.0
    for a in pos:
        for b in neg:
            n += 1.0 if a > b else 0.5 if a == b else 0.0
    return n / (len(pos) * len(neg))


def ground_mask(rgba):
    rgb = rgba[..., :3].astype(np.float64)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    return (rgba[..., 3] > 0) & (r > 105) & (r > g * 1.22) & (g > b * 1.05) & (b < 145) & (r - b > 55)


def features(rgb, gm):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    gy, gx = np.gradient(lum)
    lap = np.zeros_like(lum)
    lap[1:-1, 1:-1] = (
        lum[1:-1, 2:] + lum[1:-1, :-2] + lum[2:, 1:-1] + lum[:-2, 1:-1]
        - 4 * lum[1:-1, 1:-1]
    )
    H, W = lum.shape
    cells = []
    for y in range(0, H - 15, 16):
        for x in range(0, W - 15, 16):
            L = lum[y:y + 16, x:x + 16]
            fr = float(gm[y:y + 16, x:x + 16].mean())
            lumvar = float(L.var()) + 1e-6
            lapvar = float(lap[y:y + 16, x:x + 16].var())
            hist, _ = np.histogram(L, bins=32, range=(0, 255))
            p = hist.astype(float) / hist.sum()
            nz = p[p > 0]
            ent = float(-(nz * np.log2(nz)).sum())
            Gx = gx[y:y + 16, x:x + 16]
            Gy = gy[y:y + 16, x:x + 16]
            Jxx = float((Gx * Gx).mean())
            Jyy = float((Gy * Gy).mean())
            Jxy = float((Gx * Gy).mean())
            tr = Jxx + Jyy
            disc = math.sqrt(max(0.0, (Jxx - Jyy) ** 2 + 4 * Jxy * Jxy))
            coh = ((tr + disc) / 2 - (tr - disc) / 2) / (tr + 1e-6)
            gmag = np.sqrt(Gx * Gx + Gy * Gy)
            cells.append({
                "x": x, "y": y, "ground_frac": fr,
                "lapvar": lapvar, "lumvar": lumvar,
                "lap_norm": lapvar / lumvar,
                "entropy": ent, "coherence": coh,
                "grad_mean": float(gmag.mean()),
                "grad_p75": float(np.percentile(gmag, 75)),
                "hf_frac": float((np.abs(lap[y:y + 16, x:x + 16]) > 25).mean()),
            })
    return cells


def main():
    variants = [json.loads(l) for l in (A / "variants.jsonl").open(encoding="utf-8")]
    blocks = []
    for v in variants:
        if v["shape"] != "rect" or v["width"] < 16 or v["height"] < 16:
            continue
        pid = v["palette_ids"][0]
        rgba = np.array(Image.open(A / "native_rgba" / f"{v['variant_id']}__{pid}.png").convert("RGBA"))
        gm = ground_mask(rgba)
        if gm.mean() < 0.05:
            continue
        cells = features(rgba[..., :3].astype(np.float64), gm)
        pure = [c for c in cells if c["ground_frac"] >= 0.9 or c["ground_frac"] <= 0.1]
        if len(pure) < 6 or not any(c["ground_frac"] >= 0.9 for c in pure) or not any(c["ground_frac"] <= 0.1 for c in pure):
            continue
        blocks.append({"variant_id": v["variant_id"], "width": v["width"], "height": v["height"],
                       "palette_id": pid, "ground_ratio": round(float(gm.mean()), 3),
                       "cells": pure})

    allcells = [(b["variant_id"], c) for b in blocks for c in b["cells"]]
    metrics = ["lap_norm", "lapvar", "entropy", "coherence", "grad_mean", "grad_p75", "hf_frac"]
    result = {"blocks": len(blocks), "pure_cells": len(allcells), "metrics": {}}
    for m in metrics:
        pos = [c[m] for _, c in allcells if c["ground_frac"] >= 0.9]
        neg = [c[m] for _, c in allcells if c["ground_frac"] <= 0.1]
        a = auc(pos, neg)
        hi = a >= 0.5
        # best pooled threshold, scanning midpoints
        vals = sorted(set(pos + neg))
        best = (0.0, None)
        ordered_cells = [c for _, c in allcells]
        for i in range(len(vals) - 1):
            th = (vals[i] + vals[i + 1]) / 2
            acc = sum(
                (c[m] > th if hi else c[m] < th) == (c["ground_frac"] >= 0.9)
                for c in ordered_cells
            ) / len(ordered_cells)
            if acc > best[0]:
                best = (acc, th)
        # per-block AUC
        block_aucs = []
        for b in blocks:
            p = [c[m] for c in b["cells"] if c["ground_frac"] >= 0.9]
            n = [c[m] for c in b["cells"] if c["ground_frac"] <= 0.1]
            a_bl = auc(p, n)
            block_aucs.append(a_bl if hi else 1 - a_bl)
        # leave-one-block-out threshold validation
        loo_total = 0; loo_correct = 0; loo_miss = 0
        for i, b in enumerate(blocks):
            trainpos = [c[m] for j, bb in enumerate(blocks) if j != i for c in bb["cells"] if c["ground_frac"] >= 0.9]
            trainneg = [c[m] for j, bb in enumerate(blocks) if j != i for c in bb["cells"] if c["ground_frac"] <= 0.1]
            trvals = sorted(set(trainpos + trainneg))
            if len(trvals) < 2:
                continue
            # pick in-sample best on train; cap candidate midpoints to keep it fast
            cand = [(trvals[j] + trvals[j + 1]) / 2 for j in range(len(trvals) - 1)]
            if len(cand) > 400:
                cand = cand[:: max(1, len(cand) // 400)]
            best_tr = (0.0, None)
            for th in cand:
                corr = 0
                for c in [x for bb in blocks[:i] + blocks[i + 1:] for x in bb["cells"]]:
                    pr = c[m] > th if hi else c[m] < th
                    corr += pr == (c["ground_frac"] >= 0.9)
                acc = corr / max(1, len(trainpos) + len(trainneg))
                if acc > best_tr[0]:
                    best_tr = (acc, th)
            th = best_tr[1]
            for c in b["cells"]:
                pr = c[m] > th if hi else c[m] < th
                loo_total += 1
                loo_correct += pr == (c["ground_frac"] >= 0.9)
        block_aucs = [x for x in block_aucs if x is not None]
        result["metrics"][m] = {
            "auc_ground": round(a, 4),
            "direction": "higher=ground" if hi else "lower=ground",
            "best_threshold_pooled": round(best[1], 4) if best[1] is not None else None,
            "accuracy_pooled": round(best[0], 4),
            "per_block_auc_min_median_max": [round(min(block_aucs), 3), round(statistics.median(block_aucs), 3), round(max(block_aucs), 3)] if block_aucs else None,
            "loo_threshold_accuracy": round(loo_correct / loo_total, 4) if loo_total else None,
            "loo_cells": loo_total,
        }

    # palette robustness for variants with multiple palettes: use geometry label from the
    # first palette and evaluate lap_norm on each palette.
    palette_checks = []
    lap_th = result["metrics"]["lap_norm"]["best_threshold_pooled"]
    for v in variants:
        if v["shape"] != "rect" or len(v["palette_ids"]) < 2 or v["width"] < 16 or v["height"] < 16:
            continue
        basepid = v["palette_ids"][0]
        base = np.array(Image.open(A / "native_rgba" / f"{v['variant_id']}__{basepid}.png").convert("RGBA"))
        gm = ground_mask(base)
        if gm.mean() < 0.05:
            continue
        # cell ground-fraction truth from base geometry; alpha may differ per palette
        for pid in v["palette_ids"]:
            rgba = np.array(Image.open(A / "native_rgba" / f"{v['variant_id']}__{pid}.png").convert("RGBA"))
            cells = features(rgba[..., :3].astype(np.float64), gm)
            pure = [c for c in cells if c["ground_frac"] >= 0.9 or c["ground_frac"] <= 0.1]
            correct = sum((c["lap_norm"] > lap_th) == (c["ground_frac"] >= 0.9) for c in pure)
            palette_checks.append({
                "variant_id": v["variant_id"], "palette_id": pid,
                "pure_cells": len(pure), "accuracy_fixed_threshold": round(correct / len(pure), 3) if pure else None,
            })
    result["palette_robustness"] = palette_checks
    (OUT / "router_v2_stats.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    # write cells for inspection
    (OUT / "router_v2_cells.json").write_text(json.dumps([{"variant_id": b["variant_id"], "cells": b["cells"]} for b in blocks], indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "palette_robustness"}, ensure_ascii=False, indent=2))
    print("palette checks", len(palette_checks), "accuracy range", 
          min(x["accuracy_fixed_threshold"] for x in palette_checks if x["accuracy_fixed_threshold"] is not None),
          max(x["accuracy_fixed_threshold"] for x in palette_checks if x["accuracy_fixed_threshold"] is not None))


if __name__ == "__main__":
    main()
