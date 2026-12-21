"""Lazy router + dual-backend closed loop on SWORD / CMDJ2 / RICHW.

For every scene epoch of every game:

  1. build the route policy (gate -> motion -> bimodal calibration -> refine
     -> guard -> despeckle);
  2. measure policy stability (how much the decision flips as frames arrive);
  3. for a few epochs per game, render the closed loop:
        nearest  |  pure ScaleFX  |  routed dual backend
     and measure edge density, colour drift and structure fidelity.

The colour proxies are used for *evaluation only*; the policy never sees them.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from lr import backends as B
from lr import epochs as E
from lr import features as F
from lr.policy import build_policy
from lr.sources import Frame, SwordReplay, read_binlog

ROOT = HERE.parents[1]
OUT = HERE / "out"
SCALE = 4
SIGMA = 1.0
GRAIN = 0.0
MAX_RENDER_EPOCHS = 2
MAX_PREFIXES = 8


# ------------------------------------------------------------------ proxies
def sword_proxy(rgb):
    r, g, b = [rgb[..., i].astype(int) for i in range(3)]
    return (r > 105) & (r > g * 1.22) & (g > b * 1.05) & (b < 145) & (r - b > 55)


def cmdj2_proxy(rgb):
    r, g, b = [rgb[..., i].astype(int) for i in range(3)]
    return (r > g) & (g > b) & (r > 70) & (g > 50) & (r - b > 20)


# ------------------------------------------------------------------ helpers
def mask_metrics(pred: np.ndarray, truth: np.ndarray) -> dict:
    inter = int((pred & truth).sum())
    union = int((pred | truth).sum())
    return {"pixel_accuracy": round(float((pred == truth).mean()), 4),
            "iou": round(inter / union, 4) if union else 0.0,
            "pred_frac": round(float(pred.mean()), 4),
            "truth_frac": round(float(truth.mean()), 4)}


def auc(pos, neg) -> float:
    if not pos or not neg:
        return float("nan")
    ns = sorted(neg)
    tot = 0.0
    import bisect
    for p in pos:
        lo = bisect.bisect_left(ns, p)
        eq = bisect.bisect_right(ns, p) - lo
        tot += lo + 0.5 * eq
    return tot / (len(pos) * len(neg))


def best_threshold(pos, neg):
    """Best achievable accuracy of a single lap_norm threshold on these cells."""
    pairs = sorted([(v, 1) for v in pos] + [(v, 0) for v in neg])
    tp, tn = len(pos), len(neg)
    pl = nl = 0
    best = (0.0, 0.0)
    i = 0
    while i < len(pairs):
        v = pairs[i][0]
        while i < len(pairs) and pairs[i][0] == v:
            if pairs[i][1] == 1:
                pl += 1
            else:
                nl += 1
            i += 1
        acc = ((tp - pl) + nl) / (tp + tn)
        if acc > best[0]:
            best = (acc, v)
    return best


def proxy_ceiling(pol, truth_native, ws_coarse=16):
    """How separable is the colour proxy by lap_norm at all?

    Reported next to the policy accuracy so a weak proxy is visible as a weak
    proxy instead of looking like a router failure.
    """
    lab = F.cell_mean(truth_native.astype(np.float64), ws_coarse) >= 0.5
    if "lap16" not in pol.cells:
        return {"auc_lap_norm": None, "best_threshold": None,
                "best_threshold_accuracy": None, "n_pos": 0, "n_neg": 0,
                "policy_cell_accuracy": None}
    v = pol.cells["lap16"]
    pos = list(v[lab])
    neg = list(v[~lab])
    acc, thr = best_threshold(pos, neg)
    return {"auc_lap_norm": round(auc(pos, neg), 4),
            "best_threshold": round(float(thr), 3),
            "best_threshold_accuracy": round(float(acc), 4),
            "policy_cell_accuracy": round(float((pol.cells["d16"] == lab).mean()), 4),
            "n_pos": len(pos), "n_neg": len(neg)}


def stability(epoch, ws_fine=8):
    """How much does the decision flip as more frames of the epoch arrive?"""
    flips = []
    prev = None
    idx = [f.index for f in epoch if f.index is not None]
    idx = idx if len(idx) == len(epoch) else None
    n = len(epoch)
    lens = sorted({2, max(2, n // 4), max(2, n // 2), max(2, (3 * n) // 4), n})
    lens = [x for x in lens if x <= n][:MAX_PREFIXES]
    for ln in lens:
        p = build_policy([f.rgb for f in epoch[:ln]],
                         idx[:ln] if idx else None, ws_fine=ws_fine)
        cur = p.cells.get("final") if p.cells else None
        if cur is None:
            continue
        if prev is not None and prev.shape == cur.shape:
            flips.append(float((prev != cur).mean()))
        prev = cur
    return {"prefix_lengths": lens, "flip_rate_per_step": [round(x, 4) for x in flips],
            "mean_flip_rate": round(float(np.mean(flips)), 4) if flips else None}


def best_crop(mask: np.ndarray, size=(120, 70)):
    """Pick the native crop with the highest texture coverage."""
    h, w = mask.shape
    ch, cw = min(size[1], h), min(size[0], w)
    best, arg = -1, (0, 0)
    for y in range(0, h - ch + 1, 8):
        for x in range(0, w - cw + 1, 8):
            s = float(mask[y:y + ch, x:x + cw].mean())
            if s > best:
                best, arg = s, (y, x)
    return arg[0], arg[1], ch, cw, best


def sheet(native, sfx, dual, dual_ng, path: Path, crop):
    y, x, ch, cw, cov = crop
    s = SCALE
    native_hd = B.upscale(native, s, Image.Resampling.NEAREST)
    tiles = []
    for img, label in ((native_hd, "native (nearest)"), (sfx, "structure only (ScaleFX)"),
                       (dual, "routed dual backend"),
                       (dual_ng, "routed, guard disabled")):
        t = Image.fromarray(img[y * s:(y + ch) * s, x * s:(x + cw) * s])
        canvas = Image.new("RGB", (t.width, t.height + 16), (16, 16, 16))
        canvas.paste(t, (0, 16))
        ImageDraw.Draw(canvas).text((4, 2), label, fill=(255, 255, 255))
        tiles.append(canvas)
    w = sum(t.width for t in tiles) + 8 * (len(tiles) - 1)
    out = Image.new("RGB", (w, tiles[0].height), (16, 16, 16))
    xo = 0
    for t in tiles:
        out.paste(t, (xo, 0))
        xo += t.width + 8
    out.save(path)


def overlay(native, mask, path: Path):
    base = Image.fromarray(native).resize(
        (native.shape[1] * SCALE, native.shape[0] * SCALE), Image.Resampling.NEAREST).convert("RGBA")
    m = Image.fromarray((mask * 255).astype(np.uint8)).resize(base.size, Image.Resampling.NEAREST)
    tint = Image.new("RGBA", base.size, (0, 200, 80, 90))
    Image.composite(tint, base, m.point(lambda v: v // 2)).convert("RGB").save(path)


def gates_overlay(native, pol, path: Path):
    """flat = blue, dynamic = red, routed texture = green, untouched = grey."""
    h, w = native.shape[:2]
    flat = np.repeat(np.repeat(pol.cells["flat"], pol.ws_coarse, 0), pol.ws_coarse, 1)[:h, :w]
    dyn = np.repeat(np.repeat(pol.cells["dynamic"], pol.ws_coarse, 0), pol.ws_coarse, 1)[:h, :w]
    rgb = np.zeros((h, w, 3), np.uint8)
    rgb[...] = (70, 70, 70)
    rgb[flat] = (60, 90, 220)
    rgb[dyn] = (220, 70, 60)
    rgb[pol.mask] = (60, 200, 90)
    Image.fromarray(rgb).resize((w * 2, h * 2), Image.Resampling.NEAREST).save(path)


# ------------------------------------------------------------------ per game
def run_game(name: str, frames: list[Frame], proxy=None, force_epochs: list[int] | None = None):
    out = OUT / name
    out.mkdir(parents=True, exist_ok=True)
    eps = E.segment(frames)
    records = []
    render_ids = set(force_epochs if force_epochs is not None else
                     list(range(min(MAX_RENDER_EPOCHS, len(eps)))))
    if force_epochs is None and len(eps) > MAX_RENDER_EPOCHS:
        render_ids.add(int(np.argmax([len(e) for e in eps])))
    for k, ep in enumerate(eps):
        idx = [f.index for f in ep if f.index is not None]
        idx = idx if len(idx) == len(ep) else None
        pol = build_policy([f.rgb for f in ep], idx)
        rec = {"epoch": k, "frames": len(ep), "ms_first": ep[0].ms, "ms_last": ep[-1].ms,
               "native": list(ep[0].rgb.shape[:2]), "policy": pol.to_json()}
        rec["stability"] = stability(ep)
        if proxy is not None:
            truth = proxy(ep[-1].rgb)
            rec["proxy_eval"] = mask_metrics(pol.mask, truth)
            rec["proxy_ceiling"] = proxy_ceiling(pol, truth)
        if k in render_ids:
            native = ep[-1].rgb
            pol_ng = build_policy([f.rgb for f in ep], idx, guard_ratio=0.0)
            t0 = time.time()
            sfx = B.structure_backend(native, SCALE)
            tex = B.texture_backend(native, pol.mask, SCALE, sigma=SIGMA, grain=GRAIN)
            dual, alpha = B.composite(sfx, tex, pol.mask, SCALE)
            tex_ng = B.texture_backend(native, pol_ng.mask, SCALE, sigma=SIGMA, grain=GRAIN)
            dual_ng, alpha_ng = B.composite(sfx, tex_ng, pol_ng.mask, SCALE)
            rec["render"] = {
                "seconds": round(time.time() - t0, 2),
                "guarded": {
                    "tex_frac": round(float(pol.mask.mean()), 4),
                    "edge_density": round(B.edge_density(dual, alpha), 4),
                    "edge_density_structure_same_region": round(B.edge_density(sfx, alpha), 4),
                    "color_drift": round(B.color_drift(dual, native, pol.mask, SCALE), 3),
                    "structure_fidelity_maxdiff": round(B.structure_fidelity(dual, sfx, alpha), 3),
                },
                "guard_disabled": {
                    "tex_frac": round(float(pol_ng.mask.mean()), 4),
                    "edge_density": round(B.edge_density(dual_ng, alpha_ng), 4),
                    "edge_density_structure_same_region": round(B.edge_density(sfx, alpha_ng), 4),
                    "color_drift": round(B.color_drift(dual_ng, native, pol_ng.mask, SCALE), 3),
                },
                "structure_only": {
                    "edge_density_whole": round(B.edge_density(sfx, np.ones(alpha.shape)), 4),
                    "color_drift_whole": round(B.color_drift(sfx, native, np.ones(pol.mask.shape, bool), SCALE), 3),
                },
            }
            crop = best_crop(pol_ng.mask if pol_ng.mask.any() else np.ones_like(pol.mask))
            Image.fromarray(dual).save(out / f"epoch{k}_dual.png")
            Image.fromarray(dual_ng).save(out / f"epoch{k}_dual_noguard.png")
            Image.fromarray(sfx).save(out / f"epoch{k}_structure.png")
            Image.fromarray((pol.mask * 255).astype(np.uint8)).save(out / f"epoch{k}_mask.png")
            overlay(native, pol.mask, out / f"epoch{k}_overlay.png")
            if pol.cells:
                gates_overlay(native, pol, out / f"epoch{k}_gates.png")
            sheet(native, sfx, dual, dual_ng, out / f"epoch{k}_sheet.png", crop)
            rec["render"]["crop"] = {"y": int(crop[0]), "x": int(crop[1]),
                                     "h": int(crop[2]), "w": int(crop[3]),
                                     "texture_coverage": round(crop[4], 3)}
        records.append(rec)
        print(f"  [{name}] epoch {k}: {len(ep)} frames {ep[0].ms}-{ep[-1].ms}ms "
              f"mode={pol.mode} ({pol.reason}) thr={pol.threshold:.3f} eta={pol.eta:.3f} "
              f"ratio={pol.class_ratio:.2f} tex={pol.tex_frac:.3f}"
              + (f" proxy={rec['proxy_eval']['pixel_accuracy']}" if proxy else ""))
    (out / "epochs.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    return records


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    summary = {}

    print("SWORD (native mode-13h replay)")
    sr = SwordReplay(ROOT / "work/rustdos_vram_stream/sword")
    sword = sr.frames(180_000_000, 405_000_000, max_frames=120)
    summary["sword"] = run_game("sword", sword, sword_proxy)

    print("CMDJ2 (planar VGA display frames)")
    cmdj2 = read_binlog(ROOT / "work/cmdj2/lazy_capture/hrc_frames.bin")
    cmdj2 = [f for f in cmdj2 if f.rgb.shape[:2] == (200, 320)]
    summary["cmdj2"] = run_game("cmdj2", cmdj2, cmdj2_proxy, force_epochs=[2, 3])

    print("RICHW (EGA 640x350 display frames)")
    richw = read_binlog(ROOT / "work/richw/ega_capture/richw_frames.bin")
    richw = [f for f in richw if f.rgb.shape[0] == 350]
    summary["richw"] = run_game("richw", richw, None, force_epochs=[0])

    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote", OUT / "summary.json")


if __name__ == "__main__":
    main()
