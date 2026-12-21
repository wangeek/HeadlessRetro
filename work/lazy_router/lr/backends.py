"""HD backends for the dual-backend closed loop.

Two backends, both deterministic and CPU-only:

  structure  ScaleFX-rs (9x) -> Lanczos down to the target scale.
             Crisp edges, but it *connects* dither dots into worms.

  texture    masked normalised-convolution de-dither at native resolution,
             then bicubic upscale.  Only pixels the router marked as texture
             contribute to the smoothing kernel, so structure edges never
             bleed into the texture branch and vice versa.

The compositor blends the two with a bilinear-upsampled, slightly feathered
mask.  Nothing here knows which game it is rendering.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
SCALEFX = ROOT / "work/upscale_methods/scalefx-rs/target/release/scalefx-rs.exe"


# ---------------------------------------------------------------- primitives

def gauss_kernel(sigma: float) -> np.ndarray:
    r = max(1, int(np.ceil(3 * sigma)))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    return k / k.sum()


def gauss_blur(a: np.ndarray, sigma: float) -> np.ndarray:
    """Separable gaussian with edge padding; works on (H,W) and (H,W,C)."""
    k = gauss_kernel(sigma)
    r = len(k) // 2
    if a.ndim == 2:
        ap = np.pad(a, ((r, r), (0, 0)), mode="edge")
        t = np.zeros_like(a, dtype=np.float64)
        for i, kv in enumerate(k):
            t += kv * ap[i:i + a.shape[0], :]
        ap = np.pad(t, ((0, 0), (r, r)), mode="edge")
        out = np.zeros_like(a, dtype=np.float64)
        for i, kv in enumerate(k):
            out += kv * ap[:, i:i + a.shape[1]]
        return out
    return np.stack([gauss_blur(a[..., c], sigma) for c in range(a.shape[2])], axis=2)


def upscale(img: np.ndarray, scale: int, resample=Image.Resampling.BICUBIC) -> np.ndarray:
    if img.dtype != np.uint8:
        img = np.clip(img, 0, 255).astype(np.uint8)
    return np.asarray(Image.fromarray(img).resize(
        (img.shape[1] * scale, img.shape[0] * scale), resample))


# ---------------------------------------------------------------- backends

def structure_backend(rgb: np.ndarray, scale: int, workdir: Path | None = None) -> np.ndarray:
    """ScaleFX 9x -> Lanczos to `scale`.  Falls back to nearest if unavailable."""
    if not SCALEFX.exists():
        return upscale(rgb, scale, Image.Resampling.NEAREST)
    with tempfile.TemporaryDirectory(dir=workdir) as td:
        src = Path(td) / "in.png"
        dst = Path(td) / "out.png"
        rgba = np.dstack([rgb, np.full(rgb.shape[:2], 255, np.uint8)])
        Image.fromarray(rgba, "RGBA").save(src)
        proc = subprocess.run([str(SCALEFX), str(src), str(dst)],
                              capture_output=True)
        if proc.returncode != 0 or not dst.exists():
            raise RuntimeError(f"scalefx failed: {proc.stderr[:400]!r}")
        big = np.asarray(Image.open(dst).convert("RGB"))
    if big.shape[1] != rgb.shape[1] * scale:
        big = np.asarray(Image.fromarray(big).resize(
            (rgb.shape[1] * scale, rgb.shape[0] * scale), Image.Resampling.LANCZOS))
    return big


def dedither(rgb: np.ndarray, mask: np.ndarray, sigma: float = 1.0) -> np.ndarray:
    """Normalised convolution restricted to `mask` (float 0..1, native res)."""
    m = mask.astype(np.float64)
    num = gauss_blur(rgb.astype(np.float64) * m[..., None], sigma)
    den = gauss_blur(m, sigma)
    ok = den > 1e-3
    base = np.where(ok[..., None], num / np.maximum(den, 1e-6)[..., None],
                    rgb.astype(np.float64))
    return base


def texture_backend(rgb: np.ndarray, mask: np.ndarray, scale: int, sigma: float = 1.0,
                    grain: float = 0.0, seed: int = 12345) -> np.ndarray:
    """de-dither -> bicubic upscale -> optional fixed-pattern micro grain."""
    base = dedither(rgb, mask, sigma)
    hd = upscale(base, scale, Image.Resampling.BICUBIC).astype(np.float64)
    if grain > 0:
        rng = np.random.default_rng(seed)
        g = rng.normal(0.0, grain, size=hd.shape[:2])
        g = gauss_blur(g, 0.6)
        hd = hd + g[..., None]
    return np.clip(hd, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------- compositor

def composite(structure_hd: np.ndarray, texture_hd: np.ndarray, mask: np.ndarray,
              scale: int, feather: float = 0.6) -> tuple[np.ndarray, np.ndarray]:
    """Blend texture into structure.  Returns (rgb, alpha_native_float)."""
    a = upscale(mask.astype(np.uint8) * 255, scale, Image.Resampling.BILINEAR).astype(np.float64) / 255.0
    if feather > 0:
        a = gauss_blur(a, feather * scale / 2.0)
    a = np.clip(a, 0.0, 1.0)[..., None]
    out = a * texture_hd.astype(np.float64) + (1.0 - a) * structure_hd.astype(np.float64)
    return np.clip(out, 0, 255).astype(np.uint8), a[..., 0]


# ---------------------------------------------------------------- metrics

def _grad_mag(l: np.ndarray) -> np.ndarray:
    gx = np.zeros_like(l)
    gy = np.zeros_like(l)
    gx[:, 1:-1] = (l[:, 2:] - l[:, :-2]) / 2.0
    gy[1:-1, :] = (l[2:, :] - l[:-2, :]) / 2.0
    return np.hypot(gx, gy)


def edge_density(rgb: np.ndarray, mask_hd: np.ndarray, thr: float = 12.0) -> float:
    """Fraction of masked HD pixels carrying a visible edge.

    This is the worm proxy: ScaleFX turns every dither dot into a boundary, so
    a routed texture region that was actually de-dithered must show a much
    lower edge density than the same region rendered by ScaleFX alone.
    """
    g = _grad_mag(rgb.astype(np.float64) @ np.array([0.2126, 0.7152, 0.0722]))
    sel = mask_hd > 0.5
    if not sel.any():
        return 0.0
    return float((g[sel] > thr).mean())


def box_down(img: np.ndarray, scale: int) -> np.ndarray:
    h, w = img.shape[0] // scale * scale, img.shape[1] // scale * scale
    a = img[:h, :w].astype(np.float64)
    return a.reshape(h // scale, scale, w // scale, scale, -1).mean(axis=(1, 3))


def color_drift(hd: np.ndarray, native: np.ndarray, mask: np.ndarray, scale: int,
                block: int = 8) -> float:
    """Mean |HD local colour - native local colour| over fully textured blocks.

    Both sides are averaged over the same block x block native window, and only
    blocks that the mask covers completely are used.  A dither pattern
    therefore does not register as drift, and neither does the fact that the
    de-dither kernel ignores unmasked neighbours.
    """
    h = native.shape[0] // block * block
    w = native.shape[1] // block * block
    if h == 0 or w == 0:
        return 0.0
    d = box_down(hd[:h * scale, :w * scale], block * scale)
    n = box_down(native[:h, :w], block)
    cover = box_down(mask[:h, :w].astype(np.float64), block)
    sel = cover[..., 0] > 0.999
    if not sel.any():
        return 0.0
    return float(np.abs(d[sel] - n[sel]).mean())


def structure_fidelity(dual: np.ndarray, structure_hd: np.ndarray, mask_hd: np.ndarray) -> float:
    """Max abs difference to the pure-structure render outside the texture mask."""
    sel = mask_hd <= 0.02
    if not sel.any():
        return 0.0
    return float(np.abs(dual[sel].astype(np.int16) - structure_hd[sel].astype(np.int16)).max())
