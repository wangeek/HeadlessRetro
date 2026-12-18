"""The offline HD compile pipeline: raw low-res block -> transparent HD RGBA PNG.

Fixed order (do not shuffle — it is the core quality decision):

    1. decode raw PNG (untouched low-res pixels)
    2. MATTE EXTRACTION at 1x + colour bleeding under transparent pixels
    3. UPSCALE the matte/colour with smooth vector-like edges
    4. encode RGBA PNG (straight alpha)

There is no AI in the runtime. Everything here runs offline, ahead of time.
"""

from __future__ import annotations

import base64
import io
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from PIL import Image

from . import backends
from .matte import MatteResult, bleed_colours, extract_matte
from .vectorize import smooth_alpha, upscale_native

__all__ = [
    "WorkerError",
    "CompileOptions",
    "CompileResult",
    "compile_array",
    "compile_png",
    "encode_png",
    "decode_png",
]

SUPPORTED_BACKENDS = ("native", "vtracer", "sam", "xbrz", "scalefx")
SUPPORTED_STYLES = ("flat", "soft")


class WorkerError(Exception):
    """A request-level failure the HTTP layer should report as 4xx/422."""


@dataclass
class CompileOptions:
    scale: int = 4
    backend: str = "native"
    style: str = "flat"
    prompt: str | None = None
    tolerance: int = 8
    sharpness: float = 1.6


@dataclass
class CompileResult:
    rgba: np.ndarray
    backend: str
    matte: str
    alpha_coverage: float
    notes: list[str] = field(default_factory=list)
    timings_ms: dict[str, int] = field(default_factory=dict)

    @property
    def width(self) -> int:
        return int(self.rgba.shape[1])

    @property
    def height(self) -> int:
        return int(self.rgba.shape[0])


def decode_png(data: bytes) -> np.ndarray:
    """PNG bytes -> HxWx4 uint8 (straight alpha)."""
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
        return np.asarray(img.convert("RGBA"), dtype=np.uint8).copy()
    except Exception as exc:
        raise WorkerError(f"cannot decode raw PNG: {exc}") from exc


def encode_png(rgba: np.ndarray) -> bytes:
    """HxWx4 uint8 -> optimized PNG bytes."""
    arr = np.asarray(rgba)
    if arr.ndim != 3 or arr.shape[2] != 4 or arr.dtype != np.uint8:
        raise ValueError("encode_png expects HxWx4 uint8 RGBA")
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _sam_matte(raw_rgba: np.ndarray, options: CompileOptions) -> MatteResult:
    if not options.prompt:
        raise WorkerError("backend 'sam' needs a text `prompt` (e.g. 'the knight')")
    try:
        mask = backends.sam_matte(raw_rgba, prompt=options.prompt)
    except backends.BackendUnavailable as exc:
        raise WorkerError(str(exc)) from exc
    alpha = np.clip(np.asarray(mask, dtype=np.float32), 0.0, 1.0)
    rgb = bleed_colours(raw_rgba[:, :, :3], alpha > 0.05)
    return MatteResult(
        rgb=rgb,
        alpha=alpha,
        has_matte=True,
        method="sam3.1_prompt",
        background_fraction=float((alpha <= 0.05).mean()),
    )


def compile_array(raw_rgba: np.ndarray, options: CompileOptions | None = None) -> CompileResult:
    """Compile an already-decoded raw RGBA array."""
    options = options or CompileOptions()
    raw = np.asarray(raw_rgba)
    if raw.ndim != 3 or raw.shape[2] != 4 or raw.dtype != np.uint8:
        raise WorkerError("raw must be HxWx4 uint8 RGBA")
    h, w = raw.shape[:2]
    if w == 0 or h == 0 or w > 2048 or h > 2048:
        raise WorkerError(f"unsupported raw tile size {w}x{h}")
    if not isinstance(options.scale, int) or options.scale < 1 or options.scale > 16:
        raise WorkerError(f"scale must be an integer in 1..16, got {options.scale!r}")
    if options.backend not in SUPPORTED_BACKENDS:
        raise WorkerError(f"unknown backend {options.backend!r}; expected one of {SUPPORTED_BACKENDS}")
    if options.style not in SUPPORTED_STYLES:
        raise WorkerError(f"unknown style {options.style!r}; expected one of {SUPPORTED_STYLES}")

    t0 = time.perf_counter()
    notes: list[str] = []

    # ---- Stage 1: matte at the original low resolution ----------------------
    if options.backend == "sam":
        matte = _sam_matte(raw, options)
    else:
        matte = extract_matte(raw, tolerance=options.tolerance)
    t1 = time.perf_counter()

    # ---- Stage 2: smooth upscale of the matte + colours ---------------------
    rgba: np.ndarray | None = None
    used = "native"
    if options.backend == "vtracer":
        try:
            vt = backends.vtracer_upscale(matte.to_rgba(), options.scale)
            native = upscale_native(
                matte.rgb, matte.alpha, options.scale, style=options.style, sharpness=options.sharpness
            )
            # Trust only vtracer's RGB; the alpha is our own smoothed matte, so
            # partial-alpha edges remain clean regardless of tracer settings.
            alpha_native = native.rgba[:, :, 3]
            if vt.shape[:2] != alpha_native.shape:
                raise backends.BackendUnavailable("vtracer output size mismatch")
            rgba = vt.copy()
            rgba[:, :, 3] = alpha_native
            rgba[alpha_native == 0] = 0
            used = "vtracer+hrc-alpha"
        except backends.BackendUnavailable as exc:
            notes.append(f"vtracer unavailable; fell back to native vectoriser ({exc})")
    elif options.backend in ("xbrz", "scalefx"):
        # RGB under the alpha edge is already colour-bled at 1x (matte.rgb).
        # Do NOT use MatteResult.to_rgba() here: it zeroes transparent RGB, which
        # would make xBRZ/ScaleFX code the edge against black. Pass the bled map.
        try:
            alpha_u8 = np.clip(np.rint(matte.alpha * 255.0), 0, 255).astype(np.uint8)
            src_rgba = np.dstack([matte.rgb, alpha_u8])
            if options.backend == "xbrz":
                up = backends.xbrz_upscale(src_rgba, options.scale)
            else:
                up = backends.scalefx_upscale(src_rgba, options.scale)
            if up.shape[:2] != (h * options.scale, w * options.scale):
                raise backends.BackendUnavailable(
                    f"{options.backend} output {up.shape[1]}x{up.shape[0]} != "
                    f"{w * options.scale}x{h * options.scale}"
                )
            rgba = up.copy()
            rgba[rgba[:, :, 3] == 0] = 0
            used = options.backend
            notes.append(
                f"{options.backend} upscale on the 1x matte+bled colour map "
                f"(scale={options.scale}; alpha from {options.backend})"
            )
        except backends.BackendUnavailable as exc:
            notes.append(f"{options.backend} unavailable; fell back to native upscaler ({exc})")
    if rgba is None:
        native = upscale_native(
            matte.rgb, matte.alpha, options.scale, style=options.style, sharpness=options.sharpness
        )
        rgba = native.rgba
        used = "sam+hrc-vector" if options.backend == "sam" else "native"
        notes.append("smooth matte upscale: bicubic alpha + contrast curve; foreground colour bleed at 1x")
    t2 = time.perf_counter()

    coverage = float((rgba[:, :, 3] > 127).mean())
    timings = {
        "matte": int(round((t1 - t0) * 1000)),
        "upscale": int(round((t2 - t1) * 1000)),
        "total": int(round((t2 - t0) * 1000)),
    }
    return CompileResult(
        rgba=np.ascontiguousarray(rgba),
        backend=used,
        matte=matte.method,
        alpha_coverage=coverage,
        notes=notes,
        timings_ms=timings,
    )


def compile_png(raw_png: bytes, options: CompileOptions | None = None) -> CompileResult:
    raw = decode_png(raw_png)
    return compile_array(raw, options)


def compile_png_to_png(raw_png: bytes, options: CompileOptions | None = None) -> tuple[bytes, CompileResult]:
    result = compile_png(raw_png, options)
    return encode_png(result.rgba), result


def decode_base64(data: str) -> bytes:
    try:
        return base64.b64decode(data.encode("ascii"), validate=True)
    except Exception as exc:
        raise WorkerError(f"invalid base64 payload: {exc}") from exc


def payload_to_options(payload: dict[str, Any], default_backend: str = "native") -> CompileOptions:
    """Validate the JSON request body of POST /compile into CompileOptions."""
    if not isinstance(payload, dict):
        raise WorkerError("request body must be a JSON object")
    proto = payload.get("protocol", 1)
    if proto != 1:
        raise WorkerError(f"unsupported worker protocol {proto!r}; this server speaks protocol 1")
    backend = payload.get("backend") or default_backend
    style = payload.get("style") or "flat"
    scale = payload.get("scale", 4)
    if isinstance(scale, bool) or not isinstance(scale, int):
        raise WorkerError("`scale` must be an integer")
    tolerance = payload.get("tolerance", 8)
    if isinstance(tolerance, bool) or not isinstance(tolerance, int) or not (0 <= tolerance <= 128):
        raise WorkerError("`tolerance` must be an integer in 0..128")
    sharpness = payload.get("sharpness", 1.6)
    try:
        sharpness = float(sharpness)
    except (TypeError, ValueError) as exc:
        raise WorkerError("`sharpness` must be a number") from exc
    if not (0.5 <= sharpness <= 4.0):
        raise WorkerError("`sharpness` must be in 0.5..4.0")
    prompt = payload.get("prompt")
    if prompt is not None and not isinstance(prompt, str):
        raise WorkerError("`prompt` must be a string")
    return CompileOptions(
        scale=scale,
        backend=str(backend),
        style=str(style),
        prompt=prompt,
        tolerance=tolerance,
        sharpness=sharpness,
    )
