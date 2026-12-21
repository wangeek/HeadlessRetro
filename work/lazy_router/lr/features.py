"""Physical-layer cell features for the lazy router.

Nothing in here knows what a "ground" or a "wall" is.  Every value is a
per-cell statistic of the native frame:

    lap_norm   var(Laplacian(luma)) / var(luma)      contrast-normalised 1px energy
    lumvar     var(luma)                              local contrast
    ncolors    distinct RGB colours in the cell        palette usage
    e1         mean |luma - 4-neighbour luma|          1px band energy
    e3         mean |box3(luma) - box7(luma)|          3..7px band energy

plus temporal statistics over a scene epoch (motion / stability).
"""
from __future__ import annotations

import numpy as np

LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float64)


def luma(rgb: np.ndarray) -> np.ndarray:
    return rgb.astype(np.float64) @ LUMA


def laplacian(l: np.ndarray) -> np.ndarray:
    out = np.zeros_like(l)
    out[1:-1, 1:-1] = (l[1:-1, 2:] + l[1:-1, :-2] + l[2:, 1:-1] + l[:-2, 1:-1]
                       - 4.0 * l[1:-1, 1:-1])
    return out


def box(l: np.ndarray, k: int) -> np.ndarray:
    """k x k box blur with edge padding."""
    p = k // 2
    lp = np.pad(l, p, mode="edge")
    c = np.cumsum(np.cumsum(lp, axis=0), axis=1)
    c = np.pad(c, ((1, 0), (1, 0)))
    h, w = l.shape
    return (c[k:k + h, k:k + w] - c[0:h, k:k + w] - c[k:k + h, 0:w] + c[0:h, 0:w]) / float(k * k)


def pad_to(a: np.ndarray, ws: int) -> tuple[np.ndarray, tuple[int, int]]:
    """Edge-pad (H, W[, C]) up to a multiple of ws.  Returns (padded, (H, W))."""
    h, w = a.shape[:2]
    ph = (-h) % ws
    pw = (-w) % ws
    if ph or pw:
        pad = [(0, ph), (0, pw)] + [(0, 0)] * (a.ndim - 2)
        a = np.pad(a, pad, mode="edge")
    return a, (h, w)


def cells(a: np.ndarray, ws: int) -> np.ndarray:
    """(H, W) -> (H/ws, W/ws, ws*ws).  Edge-pads to a multiple of ws."""
    a, _ = pad_to(a, ws)
    h, w = a.shape
    return a.reshape(h // ws, ws, w // ws, ws).swapaxes(1, 2).reshape(h // ws, w // ws, ws * ws)


def cell_mean(a: np.ndarray, ws: int) -> np.ndarray:
    return cells(a, ws).mean(axis=2)


def cell_var(a: np.ndarray, ws: int) -> np.ndarray:
    return cells(a, ws).var(axis=2)


def color_count(rgb: np.ndarray, ws: int) -> np.ndarray:
    code = (rgb[..., 0].astype(np.int32) << 16) | (rgb[..., 1].astype(np.int32) << 8) | rgb[..., 2].astype(np.int32)
    s = np.sort(cells(code, ws), axis=2)
    return (np.diff(s, axis=2) != 0).sum(axis=2) + 1


def band_energy(l: np.ndarray, ws: int) -> tuple[np.ndarray, np.ndarray]:
    d1 = np.zeros_like(l)
    c = l[1:-1, 1:-1]
    d1[1:-1, 1:-1] = (np.abs(l[1:-1, 2:] - c) + np.abs(l[1:-1, :-2] - c)
                      + np.abs(l[2:, 1:-1] - c) + np.abs(l[:-2, 1:-1] - c)) / 4.0
    e1 = cell_mean(d1, ws)
    e3 = cell_mean(np.abs(box(l, 3) - box(l, 7)), ws)
    return e1, e3


def frame_features(rgb: np.ndarray, ws: int) -> dict[str, np.ndarray]:
    """All per-cell features of one native frame, on a ws-aligned grid."""
    p, _ = pad_to(rgb, ws)
    l = luma(p)
    lap = laplacian(l)
    lumvar = cell_var(l, ws)
    lapvar = cell_var(lap, ws)
    e1, e3 = band_energy(l, ws)
    return {
        "lap_norm": lapvar / (lumvar + 1e-6),
        "lumvar": lumvar,
        "lapvar": lapvar,
        "ncolors": color_count(p, ws),
        "e1": e1,
        "e3": e3,
    }


def diff_grid(a: np.ndarray, b: np.ndarray, ws: int) -> np.ndarray:
    """Per-cell mean absolute difference between two native frames."""
    pa, _ = pad_to(a, ws)
    pb, _ = pad_to(b, ws)
    if pa.ndim == 3:
        d = np.abs(pa.astype(np.int16) - pb.astype(np.int16)).mean(axis=2)
    else:
        d = np.abs(pa.astype(np.int16) - pb.astype(np.int16)).astype(np.float64)
    return cell_mean(d, ws)


def motion_stats(frames: list[np.ndarray], ws: int, changed_thr: float = 4.0,
                 global_frac: float = 0.7, global_spread: float = 0.5):
    """Temporal activity per cell over a scene epoch.

    Returns (maxdiff, activity, global_pairs, n_pairs) where

      maxdiff   max over frame pairs of the per-cell mean abs difference
      activity  fraction of frame pairs in which the cell changed at all
      global_pairs  number of pairs classified as a *global* change
                    (palette fade / full-screen redraw): those pairs are
                    excluded from maxdiff/activity so that a fade does not
                    make the whole screen look "dynamic".
    """
    if len(frames) < 2:
        if not frames:
            raise ValueError("motion_stats needs at least one frame")
        z = np.zeros_like(diff_grid(frames[0], frames[0], ws))
        return z, z, 0, 0
    mx = None
    act = None
    npairs = 0
    global_pairs = 0
    for a, b in zip(frames[:-1], frames[1:]):
        c = diff_grid(a, b, ws)
        ch = c > changed_thr
        frac = float(ch.mean())
        spread = 0.0
        if frac > 0:
            v = c[ch]
            spread = float(v.std() / (v.mean() + 1e-6))
        npairs += 1
        if frac >= global_frac and spread <= global_spread:
            global_pairs += 1
            continue
        mx = c if mx is None else np.maximum(mx, c)
        act = ch.astype(np.float64) if act is None else act + ch
    if mx is None:
        mx = np.zeros_like(c)
        act = np.zeros_like(c)
    return mx, act / max(1, npairs - global_pairs), global_pairs, npairs
