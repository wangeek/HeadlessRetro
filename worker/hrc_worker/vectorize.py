"""Stage 2 of the HD pipeline: upscale the MATTED tile into a clean, smooth RGBA.

This is the always-available native backend (NumPy + Pillow only). It turns the
low-resolution matte into a vector-like contour:

* the 1x alpha matte is upscaled with bicubic interpolation and passed through a
  contrast curve -> a smooth, anti-aliased boundary instead of square pixels;
* colours come from the *bled* low-res foreground map (nearest-neighbour upscale),
  so flat interior fills stay crisp and no background colour can leak in;
* optionally (style="soft") interior colours are bicubic-upscaled as well, giving
  a gradient look, at the cost of a slightly less "pixel-art" feel.

For true Bezier tracing, the optional vtracer backend in backends.py produces an
SVG and rasterises it; it falls back to this implementation when unavailable.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from PIL import Image

__all__ = ["upscale_native", "smooth_alpha", "alpha_coverage"]


@dataclass
class UpscaleResult:
    rgba: np.ndarray
    alpha_coverage: float
    style: str


def smooth_alpha(alpha: np.ndarray, scale: int, sharpness: float = 1.6) -> np.ndarray:
    """Bicubic-upscale a low-res matte and steepen it into a clean AA edge.

    ``sharpness`` is the slope of the contrast curve around alpha = 0.5.
    1.0 keeps a wide soft ramp, larger values approach a hard vector edge while
    keeping ~1 pixel of anti-aliasing at HD resolution.
    """
    if scale < 1:
        raise ValueError("scale must be >= 1")
    a = np.asarray(alpha, dtype=np.float32)
    if a.ndim != 2:
        raise ValueError("alpha matte must be 2-D")
    if not np.isfinite(a).all():
        raise ValueError("alpha matte contains non-finite values")
    a = np.clip(a, 0.0, 1.0)
    h, w = a.shape
    if scale == 1:
        up = a
    else:
        img = Image.fromarray(np.rint(a * 255.0).astype(np.uint8))
        big = img.resize((w * scale, h * scale), resample=Image.Resampling.BICUBIC)
        up = np.asarray(big, dtype=np.float32) / 255.0
    sharpened = np.clip((up - 0.5) * float(sharpness) + 0.5, 0.0, 1.0)
    # Never leave tiny non-zero alpha on pure background pixels: clean alpha
    # channels compress better and avoid a faint halo in the runtime compositor.
    sharpened[sharpened < (0.5 / 255.0)] = 0.0
    sharpened[sharpened > (254.5 / 255.0)] = 1.0
    return sharpened


def alpha_coverage(rgba: np.ndarray, threshold: float = 0.5) -> float:
    """Share of HD pixels whose alpha exceeds ``threshold``."""
    a = np.asarray(rgba)
    if a.ndim == 3 and a.shape[2] == 4:
        a = a[:, :, 3]
    if a.size == 0:
        return 0.0
    return float((a.astype(np.float32) > threshold * 255.0).mean())


def upscale_native(
    rgb: np.ndarray,
    alpha: np.ndarray,
    scale: int,
    style: str = "flat",
    sharpness: float = 1.6,
) -> UpscaleResult:
    """Upscale a matted low-res tile to straight-alpha RGBA8.

    Parameters
    ----------
    rgb:
        HxWx3 uint8, already colour-bled at 1x (see matte.bleed_colours).
    alpha:
        HxW float32 in [0, 1], the low-resolution matte.
    scale:
        Integer HD scale.
    style:
        ``flat`` = crisp nearest-colour fills with a smooth AA outline;
        ``soft`` = bicubic interior colours too.
    """
    rgb_arr = np.asarray(rgb, dtype=np.uint8)
    a = np.asarray(alpha, dtype=np.float32)
    h, w = a.shape
    if rgb_arr.shape[:2] != (h, w) or rgb_arr.ndim != 3 or rgb_arr.shape[2] != 3:
        raise ValueError(f"rgb {rgb_arr.shape} and alpha {a.shape} are inconsistent")
    if scale < 1:
        raise ValueError("scale must be >= 1")

    if style not in ("flat", "soft"):
        raise ValueError(f"unknown style {style!r} (expected 'flat' or 'soft')")

    a_hd = smooth_alpha(a, scale, sharpness=sharpness)

    if scale == 1:
        colour = rgb_arr.copy()
    elif style == "soft":
        img = Image.fromarray(rgb_arr, mode="RGB")
        colour = np.asarray(img.resize((w * scale, h * scale), Image.Resampling.BICUBIC), dtype=np.uint8).copy()
    else:
        colour = np.repeat(np.repeat(rgb_arr, scale, axis=0), scale, axis=1)

    alpha_u8 = np.rint(a_hd * 255.0).astype(np.uint8)
    out = np.dstack([colour, alpha_u8])
    # Fully transparent pixels carry no colour (straight alpha; keeps PNG small).
    out[alpha_u8 == 0] = 0
    return UpscaleResult(rgba=out, alpha_coverage=float((alpha_u8 > 0).mean()), style=style)
