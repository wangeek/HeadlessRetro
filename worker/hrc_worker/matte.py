"""Stage 1 of the HD pipeline: matte extraction at the ORIGINAL low resolution.

Order is the whole point of HeadlessRetro:

    low-res pixels  ->  foreground/background split  ->  alpha matte (at 1x)
                    ->  upscale the MATTE + bleed colours  ->  smooth HD RGBA

We never upscale the raw composite and cut afterwards, so background colour can
never bleed into the sprite edge (the classic coloured halo).

The default heuristic is dependency-free (NumPy only):

1. If the raw PNG already carries transparency (e.g. an artist supplied a cut-out),
   use its alpha channel as the matte.
2. Otherwise look at the tile border. The most common border colour is the
   *background seed*. If it covers at least ``min_border_share`` of the border
   (default 22%), flood-fill every 4-connected pixel within ``tolerance`` of the
   seed colour starting from matching border pixels. Those pixels are background.
3. Everything not reached is foreground. Floors, walls and other "full" tiles
   (no dominant border colour) simply stay fully opaque.
4. Colours under transparent pixels are replaced by the nearest foreground colour
   (iterative dilation at 1x). When the matte is later upscaled, semi-transparent
   edge pixels therefore always carry a foreground colour.

For semantic masks (e.g. "the knight", including parts that touch the tile
border) plug the optional SAM 3.1 backend in front of stage 2: see backends.py.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any

import numpy as np

__all__ = [
    "MatteResult",
    "extract_matte",
    "bleed_colours",
    "median_background",
    "diff_alpha",
    "feather_alpha",
]


@dataclass
class MatteResult:
    """Output of stage 1.

    Attributes
    ----------
    rgb:
        HxWx3 uint8 foreground colours. Every transparent pixel has been filled
        with the nearest foreground colour (edge decontamination at 1x).
    alpha:
        HxW float32 in [0, 1] at the ORIGINAL low resolution (binary in practice).
    has_matte:
        True when a background region was actually removed.
    method:
        Which branch produced the matte.
    background_fraction:
        Share of low-res pixels with alpha == 0.
    """

    rgb: np.ndarray
    alpha: np.ndarray
    has_matte: bool
    method: str
    background_fraction: float

    def to_rgba(self) -> np.ndarray:
        out = np.empty((*self.alpha.shape, 4), dtype=np.uint8)
        out[:, :, :3] = self.rgb
        out[:, :, 3] = np.clip(np.rint(self.alpha * 255.0), 0, 255).astype(np.uint8)
        out[self.alpha <= 0] = 0
        return out


def _as_rgba(image: Any) -> np.ndarray:
    """Accept HxWx3 / HxWx4 uint8 arrays (anything Pillow-readable is converted
    in pipeline.py before it gets here)."""
    arr = np.asarray(image)
    if arr.ndim != 3 or arr.shape[2] not in (3, 4):
        raise ValueError(f"expected HxWx3 or HxWx4 image array, got shape {arr.shape}")
    if arr.shape[2] == 3:
        arr = np.dstack([arr, np.full(arr.shape[:2], 255, dtype=np.uint8)])
    if arr.dtype != np.uint8:
        if arr.dtype.kind in "iu":
            arr = np.clip(arr, 0, 255).astype(np.uint8)
        else:
            raise ValueError(f"unsupported image dtype {arr.dtype}")
    return np.ascontiguousarray(arr)


def bleed_colours(rgb: np.ndarray, mask: np.ndarray, max_iterations: int | None = None) -> np.ndarray:
    """Fill pixels outside ``mask`` with the colour of the nearest masked pixel.

    Pure NumPy, 4-neighbour iterative dilation at the low resolution. Returns a
    new uint8 array (or an all-zero array if ``mask`` is empty).
    """
    out = np.array(rgb, dtype=np.uint8, copy=True)
    known = np.array(mask, dtype=bool, copy=True)
    h, w = known.shape
    if not known.any():
        return np.zeros_like(out)
    if known.all():
        return out
    if max_iterations is None:
        max_iterations = h + w
    for _ in range(max_iterations):
        if known.all():
            break
        new_known = known.copy()
        new_out = out.copy()
        # Order matters only for ties; deterministic left, right, up, down.
        for dy, dx in ((0, -1), (0, 1), (-1, 0), (1, 0)):
            shifted_known = np.zeros_like(known)
            shifted_out = np.zeros_like(out)
            ys_dst = slice(max(dy, 0), h + min(dy, 0))
            ys_src = slice(max(-dy, 0), h - max(dy, 0))
            xs_dst = slice(max(dx, 0), w + min(dx, 0))
            xs_src = slice(max(-dx, 0), w - max(dx, 0))
            shifted_known[ys_dst, xs_dst] = known[ys_src, xs_src]
            shifted_out[ys_dst, xs_dst] = out[ys_src, xs_src]
            fill = (~known) & (~new_known) & shifted_known
            if fill.any():
                new_out[fill] = shifted_out[fill]
                new_known |= fill
        if np.array_equal(new_known, known):
            break
        known, out = new_known, new_out
    return out


def median_background(frames: Any, max_frames: int = 32) -> np.ndarray:
    """Temporal-median background for a deterministic frame-difference matte.

    Pass a sequence of same-size HxWx3/HxWx4 uint8 frames. For a static camera and a
    moving sprite this is the clean plate: each pixel takes its per-channel median,
    which removes anything that moves or changes. No AI, no model.

    This is the zero-dependency classical route (the first 80% of DOS sprites):
    pair with :func:`diff_alpha` on the frame of interest.
    """
    arrs = [np.asarray(f) for f in list(frames)[:max_frames]]
    if not arrs:
        raise ValueError("median_background needs at least one frame")
    h, w = arrs[0].shape[:2]
    stack = np.stack([a[:, :, :3] for a in arrs]).astype(np.int16)
    if stack.shape[1:3] != (h, w):
        raise ValueError("all frames must have the same size")
    return np.median(stack, axis=0).round().astype(np.uint8)


def diff_alpha(frame: Any, background: Any, tolerance: int = 8) -> np.ndarray:
    """Alpha = 255 where the frame differs from the background (XOR-like pixel diff).

    Returns a HxW float32 matte in {0,1} at the ORIGINAL low resolution — a crisp,
    deterministic hard edge. Feed it through the same alpha upscale / feather stage.
    """
    a = np.asarray(frame)
    b = np.asarray(background)
    if a.shape[:2] != b.shape[:2]:
        raise ValueError(f"frame {a.shape[:2]} and background {b.shape[:2]} differ")
    diff = np.abs(a[:, :, :3].astype(np.int16) - b[:, :, :3].astype(np.int16)).max(axis=2)
    return (diff > int(tolerance)).astype(np.float32)


def feather_alpha(alpha: np.ndarray, sigma: float = 0.8) -> np.ndarray:
    """Softly feather an alpha matte with a Gaussian (Pillow, radius in HD pixels).

    Optional post-step for AI or diff mattes that come out binary. It smooths the
    staircase at the edge; keep sigma small (0.5–1.5) or the shape starts to bleed.
    """
    from PIL import Image as _Image, ImageFilter

    arr = np.clip(np.asarray(alpha, dtype=np.float32), 0.0, 1.0)
    img = _Image.fromarray(np.rint(arr * 255.0).astype(np.uint8))
    blurred = img.filter(ImageFilter.GaussianBlur(radius=float(sigma)))
    return np.asarray(blurred, dtype=np.float32) / 255.0


def _most_common_colour(pixels: np.ndarray) -> tuple[np.ndarray, int]:
    """Mode of an Nx3 uint8 array plus its count (exact colour match)."""
    packed = (
        pixels[:, 0].astype(np.uint32) << 16
        | pixels[:, 1].astype(np.uint32) << 8
        | pixels[:, 2].astype(np.uint32)
    )
    values, counts = np.unique(packed, return_counts=True)
    i = int(counts.argmax())
    v = int(values[i])
    colour = np.array([(v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF], dtype=np.int16)
    return colour, int(counts[i])


def extract_matte(image: Any, tolerance: int = 8, min_border_share: float = 0.22) -> MatteResult:
    """Run the cheap, dependency-free border flood-fill matte extractor.

    Parameters
    ----------
    image:
        HxWx3 or HxWx4 uint8 array (straight alpha).
    tolerance:
        Per-channel absolute distance to the background seed colour still
        treated as "background-like".
    min_border_share:
        If the dominant border colour covers less of the border than this,
        the tile is considered a full-bleed scene tile and left opaque.
    """
    rgba = _as_rgba(image)
    h, w = rgba.shape[:2]
    rgb = rgba[:, :, :3]
    alpha_in = rgba[:, :, 3]

    if float((alpha_in < 250).mean()) > 0.02:
        alpha = alpha_in.astype(np.float32) / 255.0
        colour = bleed_colours(rgb, alpha > 0)
        return MatteResult(
            rgb=colour,
            alpha=alpha,
            has_matte=True,
            method="precut_alpha",
            background_fraction=float((alpha <= 0).mean()),
        )

    border = np.concatenate([rgb[0, :], rgb[-1, :], rgb[1:-1, 0], rgb[1:-1, -1]], axis=0)
    if border.size == 0:
        # 1x1 tile: nothing to flood.
        return MatteResult(rgb.copy(), np.ones((h, w), np.float32), False, "too_small", 0.0)
    seed, _ = _most_common_colour(border)
    diff = np.abs(rgb.astype(np.int16) - seed[None, None, :])
    candidate = (diff.max(axis=2) <= int(tolerance))
    border_pack = np.concatenate([candidate[0, :], candidate[-1, :], candidate[1:-1, 0], candidate[1:-1, -1]])
    share = float(border_pack.mean())
    if share < float(min_border_share):
        return MatteResult(
            rgb=bleed_colours(rgb, np.ones((h, w), bool)),
            alpha=np.ones((h, w), np.float32),
            has_matte=False,
            method="opaque_full_tile",
            background_fraction=0.0,
        )

    # 4-connected flood fill from every border pixel that matches the seed.
    bg = np.zeros((h, w), dtype=bool)
    queue: deque[tuple[int, int]] = deque()

    def push(y: int, x: int) -> None:
        if 0 <= y < h and 0 <= x < w and candidate[y, x] and not bg[y, x]:
            bg[y, x] = True
            queue.append((y, x))

    for x in range(w):
        push(0, x)
        push(h - 1, x)
    for y in range(h):
        push(y, 0)
        push(y, w - 1)
    while queue:
        y, x = queue.popleft()
        push(y - 1, x)
        push(y + 1, x)
        push(y, x - 1)
        push(y, x + 1)

    if not bg.any():
        return MatteResult(
            rgb=bleed_colours(rgb, np.ones((h, w), bool)),
            alpha=np.ones((h, w), np.float32),
            has_matte=False,
            method="no_connected_background",
            background_fraction=0.0,
        )

    alpha = (~bg).astype(np.float32)
    colour = bleed_colours(rgb, alpha > 0)
    return MatteResult(
        rgb=colour,
        alpha=alpha,
        has_matte=True,
        method="border_floodfill",
        background_fraction=float(bg.mean()),
    )
