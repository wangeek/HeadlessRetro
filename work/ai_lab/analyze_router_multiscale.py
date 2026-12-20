"""Check whether 8x8 window lap_norm reduces the 16x16 mixed-boundary problem."""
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


def auc(pos, neg):
    if not pos or not neg:
        return None
    # Mann-Whitney AUC with ties counted 0.5 (O(n log n))
    pos_sorted = sorted(pos)
    import bisect
    total = 0.0
    ns = sorted(neg)
    for p in pos_sorted:
        lo = bisect.bisect_left(ns, p)
        eq = bisect.bisect_right(ns, p) - lo
        total += lo + 0.5 * eq
    return total / (len(pos) * len(neg))


def best_threshold(pos, neg):
    """Return (accuracy, threshold) for the rule value > threshold => ground."""
    pairs = sorted([(v, 1) for v in pos] + [(v, 0) for v in neg], key=lambda t: t[0])
    total_pos = len(pos); total_neg = len(neg)
    pos_le = 0; neg_le = 0
    best = (total_pos / (total_pos + total_neg), -1e300)
    # evaluate threshold just above each distinct value group
    i = 0
    while i < len(pairs):
        v = pairs[i][0]
        while i < len(pairs) and pairs[i][0] == v:
            if pairs[i][1] == 1: pos_le += 1
            else: neg_le += 1
            i += 1
        correct = (total_pos - pos_le) + neg_le  # >v are ground, <=v are not
        acc = correct / (total_pos + total_neg)
        if acc > best[0]:
            # candidate threshold just above v; report numeric midpoint to next value if possible
            th = v
            if i < len(pairs):
                th = (v + pairs[i][0]) / 2
            best = (acc, th)
    return best


def labels(rgba):
    rgb = rgba[..., :3].astype(np.float64)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    return (rgba[..., 3] > 0) & (r > 105) & (r > g * 1.22) & (g > b * 1.05) & (b < 145) & (r - b > 55)


def windows(rgb, gm, ws):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    gy, gx = np.gradient(lum)
    lap = np.zeros_like(lum)
    lap[1:-1, 1:-1] = lum[1:-1, 2:] + lum[1:-1, :-2] + lum[2:, 1:-1] + lum[:-2, 1:-1] - 4 * lum[1:-1, 1:-1]
    H, W = lum.shape
    cells = []
    for y in range(0, H - ws + 1, ws):
        for x in range(0, W - ws + 1, ws):
            L = lum[y:y + ws, x:x + ws]
            fr = float(gm[y:y + ws, x:x + ws].mean())
            lv = float(lap[y:y + ws, x:x + ws].var())
            vv = float(L.var()) + 1e-6
            hist, _ = np.histogram(L, bins=16, range=(0, 255))
            p = hist.astype(float) / hist.sum()
            nz = p[p > 0]
            ent = float(-(nz * np.log2(nz)).sum())
            cells.append((fr, lv / vv, ent))
    return cells


def main():
    vs = [json.loads(l) for l in (A / "variants.jsonl").open(encoding="utf-8")]
    out = {}
    for ws in (16, 8, 4):
        allp = []; alln = []; blocks = []
        for v in vs:
            if v["shape"] != "rect" or v["width"] < ws or v["height"] < ws:
                continue
            pid = v["palette_ids"][0]
            rgba = np.array(Image.open(A / "native_rgba" / f"{v['variant_id']}__{pid}.png").convert("RGBA"))
            gm = labels(rgba)
            if gm.mean() < 0.05:
                continue
            cs = windows(rgba[..., :3].astype(np.float64), gm, ws)
            pure = [c for c in cs if c[0] >= .9 or c[0] <= .1]
            if len(pure) < 6 or not any(c[0] >= .9 for c in pure) or not any(c[0] <= .1 for c in pure):
                continue
            pos = [c[1] for c in pure if c[0] >= .9]; neg = [c[1] for c in pure if c[0] <= .1]
            allp += pos; alln += neg
            blocks.append((v["variant_id"], pos, neg))
        # best threshold (higher=ground)
        best = best_threshold(allp, alln)
        per = []
        for vid, pos, neg in blocks:
            # per block accuracy at global threshold
            a = (sum(x > best[1] for x in pos) + sum(x <= best[1] for x in neg)) / (len(pos) + len(neg))
            per.append((vid, round(a, 3)))
        out[str(ws)] = {"blocks": len(blocks), "windows": len(allp) + len(alln),
                        "ground_windows": len(allp), "structure_windows": len(alln),
                        "auc": round(auc(allp, alln), 4), "best_threshold": round(best[1], 4),
                        "best_accuracy": round(best[0], 4),
                        "per_block_accuracy_min_max": [min(x[1] for x in per), max(x[1] for x in per)]}
    (OUT / "router_multiscale.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
