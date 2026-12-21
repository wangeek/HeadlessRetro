"""Lazy route policy: gating -> motion separation -> bimodal self-calibration.

The policy is built from a *scene epoch* (a run of frames that belong to the
same screen) and is pure data: a native-resolution texture mask plus the
statistics that produced it.  Nothing in here is game specific.

Stages
------
1. gate      cells with no local contrast (flat UI / black void) and cells that
             change over time (sprites, cursors, pop-up boxes) are removed from
             calibration and always route to the structure backend.  This is
             what kills the near-zero-variance lap_norm explosions.
2. calibrate Otsu on log(lap_norm) over the surviving cells.  If the
             distribution is not clearly bimodal the whole screen stays on the
             structure backend ("uniform" mode) - no guessing.
3. refine    16x16 decides the class, 8x8 only overrides inside 16x16 cells
             whose own 2x2 children disagree (i.e. on class boundaries).
4. guard     a texture cell must carry its energy at the 1px scale:
             e1/e3 >= guard_ratio.  Dense dithering passes, sparse speckle and
             coherent patterns (glyph tiles, text) do not.
5. despeckle isolated texture cells without 3x3 support are dropped.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import features as F

# --- physical constants (dimensionless or in 0..255 luma units) -------------
FLAT_LUMVAR = 1.0        # below this a cell is a single flat colour
MOTION_THR = 12.0        # per-cell mean abs difference that counts as "moved"
ACTIVITY_THR = 0.34      # fraction of frame pairs in which a cell changed
ETA_MIN = 0.60           # Otsu between-class variance share
RATIO_MIN = 2.0          # hi/lo class mean ratio of lap_norm
MINOR_MIN = 0.08         # smaller class must own at least this share
GUARD_RATIO = 2.5        # e1/e3: 1px energy must dominate 3..7px energy
CONTRAST_MAX = 512.0     # luma variance (0..255 units squared); see RESULTS.md
MIN_VALID = 16           # cells needed before calibrating at all
MIN_TEX_FRAC = 0.05      # below this the gates have removed everything worth routing
SPECKLE_SUPPORT = 5      # of 9 neighbours that must agree


@dataclass
class Policy:
    ready: bool
    mode: str                       # "route" | "uniform"
    reason: str
    ws_coarse: int
    ws_fine: int
    grid: tuple[int, int]
    threshold: float
    threshold_log: float
    eta: float
    class_ratio: float
    minor_frac: float
    n_cells: int
    n_valid: int
    n_flat: int
    n_dynamic: int
    n_guarded: int
    n_refined: int
    tex_frac: float
    guard_ratio: float
    contrast_max: float
    n_high_contrast: int
    space: str = ""
    mask: np.ndarray = field(repr=False, default=None)
    cells: dict = field(repr=False, default_factory=dict)

    def to_json(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if k not in ("mask", "cells")}
        d["grid"] = list(self.grid)
        return d


def otsu(v: np.ndarray, bins: int = 64) -> tuple[float, float, float, float]:
    """Otsu threshold on 1-D values.  Returns (threshold, eta, mu_lo, mu_hi)."""
    hist, edges = np.histogram(v, bins=bins)
    p = hist / max(1, hist.sum())
    mids = (edges[:-1] + edges[1:]) / 2.0
    w0 = np.cumsum(p)
    w1 = 1.0 - w0
    cum = np.cumsum(p * mids)
    total = float((p * mids).sum())
    with np.errstate(divide="ignore", invalid="ignore"):
        mu0 = cum / np.maximum(w0, 1e-12)
        mu1 = (total - cum) / np.maximum(w1, 1e-12)
    sb = w0 * w1 * (mu0 - mu1) ** 2
    k = int(np.argmax(sb))
    var = float(v.var())
    eta = float(sb[k] / var) if var > 0 else 0.0
    return float(edges[k + 1]), eta, float(mu0[k]), float(mu1[k])


def support3(m: np.ndarray) -> np.ndarray:
    """Number of 3x3 neighbours (including self) that are True."""
    p = np.pad(m.astype(np.int32), 1, mode="edge")
    out = np.zeros(m.shape, dtype=np.int32)
    for dy in range(3):
        for dx in range(3):
            out += p[dy:dy + m.shape[0], dx:dx + m.shape[1]]
    return out


def calibrate(v: np.ndarray) -> dict:
    """Self-calibrating two-class split of lap_norm.

    lap_norm is a scale-free ratio, so log space is the natural domain; but a
    long tail of near-zero cells drags a log-space Otsu threshold far into the
    low class (measured: SWORD log-Otsu 2.4 vs the achievable optimum 17.0),
    while a linear-space Otsu is dominated by the high tail and fails when the
    two classes sit close together (measured: CMDJ2 town linear-Otsu 25.9 vs
    optimum 2.2).  So both are computed and the one whose two-class model
    explains more of the variance (higher eta) wins.  No game constant is
    involved in the choice.
    """
    cand = []
    tl, etal, lo_l, hi_l = otsu(np.log(v + 1e-9))
    cand.append({"space": "log", "threshold": float(np.exp(tl)), "eta": etal,
                 "mu_lo": float(np.exp(lo_l)), "mu_hi": float(np.exp(hi_l))})
    tn, etan, lo_n, hi_n = otsu(v)
    cand.append({"space": "linear", "threshold": float(tn), "eta": etan,
                 "mu_lo": float(lo_n), "mu_hi": float(hi_n)})
    best = max(cand, key=lambda c: c["eta"])
    hi = v > best["threshold"]
    best["minor_frac"] = float(min(hi.mean(), (~hi).mean()))
    best["class_ratio"] = float(best["mu_hi"] / max(best["mu_lo"], 1e-9))
    best["alternatives"] = [{k: c[k] for k in ("space", "threshold", "eta")} for c in cand]
    return best


def build_policy(frames_rgb: list[np.ndarray], frames_index: list[np.ndarray] | None = None,
                 ws_coarse: int = 16, ws_fine: int = 8,
                 guard_ratio: float = GUARD_RATIO,
                 contrast_max: float = CONTRAST_MAX) -> Policy:
    if not frames_rgb:
        raise ValueError("no frames")
    h, w = frames_rgb[0].shape[:2]
    # pad once to a multiple of the coarse window so the fine grid is exactly
    # 2x the coarse grid
    ph = (-h) % ws_coarse
    pw = (-w) % ws_coarse
    if ph or pw:
        frames_rgb = [np.pad(f, ((0, ph), (0, pw), (0, 0)), mode="edge") for f in frames_rgb]
        if frames_index:
            frames_index = [np.pad(f, ((0, ph), (0, pw)), mode="edge") for f in frames_index]
    coarse = [F.frame_features(f, ws_coarse) for f in frames_rgb]
    med16 = {k: np.median(np.stack([g[k] for g in coarse]), axis=0) for k in coarse[0]}

    motion_src = frames_index if frames_index else frames_rgb
    maxdiff, activity, global_pairs, npairs = F.motion_stats(motion_src, ws_coarse)

    flat = (med16["lumvar"] < FLAT_LUMVAR) | (med16["ncolors"] <= 1)
    dynamic = (maxdiff > MOTION_THR) | (activity > ACTIVITY_THR)
    valid = ~flat & ~dynamic
    gh, gw = flat.shape

    base = dict(ws_coarse=ws_coarse, ws_fine=ws_fine, n_cells=int(flat.size),
                n_flat=int(flat.sum()), n_dynamic=int(dynamic.sum()),
                n_valid=int(valid.sum()), guard_ratio=guard_ratio,
                contrast_max=contrast_max)

    if int(valid.sum()) < MIN_VALID:
        return Policy(ready=False, mode="uniform",
                      reason=f"only {int(valid.sum())} valid cells after gating",
                      threshold=0.0, threshold_log=0.0, eta=0.0, class_ratio=1.0,
                      minor_frac=0.0, n_guarded=0, n_refined=0, tex_frac=0.0,
                      grid=(gh, gw), space="", n_high_contrast=0,
                      mask=np.zeros((h, w), bool), cells={}, **base)

    v = med16["lap_norm"][valid]
    cal = calibrate(v)
    thr = cal["threshold"]
    eta, ratio, minor = cal["eta"], cal["class_ratio"], cal["minor_frac"]

    d16 = (med16["lap_norm"] > thr) & valid

    fine = [F.frame_features(f, ws_fine) for f in frames_rgb]
    med8 = {k: np.median(np.stack([g[k] for g in fine]), axis=0) for k in fine[0]}
    d8 = med8["lap_norm"] > thr

    # refine only where the 2x2 children of a coarse cell disagree
    kids = d8.reshape(gh, 2, gw, 2)
    unanimous = (kids.all(axis=(1, 3)) | (~kids).all(axis=(1, 3)))
    refined = np.repeat(np.repeat(~unanimous, 2, 0), 2, 1)
    out = np.where(refined, d8, np.repeat(np.repeat(d16, 2, 0), 2, 1))

    ratio8 = med8["e1"] / (med8["e3"] + 1e-6)
    guard_ok = ratio8 >= guard_ratio
    n_before = int(out.sum())
    out = out & guard_ok
    n_guarded = n_before - int(out.sum())

    # De-dither is only safe on low-contrast surfaces (flat-colour stipple /
    # dither).  Detailed high-contrast pixel art and glyph tiles have a much
    # larger luma variance; smoothing them destroys the drawing.
    contrast_ok = med8["lumvar"] <= contrast_max
    n_before = int(out.sum())
    out = out & contrast_ok
    n_high_contrast = n_before - int(out.sum())

    out = out & (support3(out) >= SPECKLE_SUPPORT)

    mask = np.repeat(np.repeat(out, ws_fine, 0), ws_fine, 1)[:h, :w]

    mode = "route"
    reason = f"bimodal lap_norm ({cal['space']} space)"
    if eta < ETA_MIN or ratio < RATIO_MIN or minor < MINOR_MIN:
        mode = "uniform"
        reason = (f"unimodal (eta={eta:.3f} ratio={ratio:.2f} minor={minor:.3f})")
        mask = np.zeros((h, w), bool)
    elif float(mask.mean()) < MIN_TEX_FRAC:
        mode = "uniform"
        reason = (f"too little left after gates (guard<{guard_ratio} dropped "
                  f"{n_guarded}, high-contrast dropped {n_high_contrast}, "
                  f"tex={float(mask.mean()):.3f} < {MIN_TEX_FRAC})")
        mask = np.zeros((h, w), bool)

    return Policy(
        ready=True, mode=mode, reason=reason, threshold=float(thr),
        threshold_log=float(np.log(thr + 1e-9)), eta=float(eta), class_ratio=float(ratio),
        minor_frac=float(minor), n_guarded=n_guarded, n_refined=int(refined.sum()),
        tex_frac=float(mask.mean()), grid=out.shape, space=cal["space"],
        n_high_contrast=n_high_contrast,
        mask=mask,
        cells={"d16": d16, "d8_raw": d8, "final": out, "flat": flat, "dynamic": dynamic,
               "valid": valid, "guard_ratio": ratio8, "lap16": med16["lap_norm"],
               "lumvar8": med8["lumvar"],
               "maxdiff": maxdiff, "activity": activity,
               "global_pairs": np.asarray([global_pairs, npairs]),
               "calibration": cal},
        **base,
    )
