"""Optional heavyweight backends (never needed for the default native pipeline).

Both are optional and imported lazily so the worker starts instantly on a plain
Python + NumPy + Pillow install:

* ``sam``     — SAM 3.1 image segmentation used as the *matte* stage (text prompt
                or box prompt). Install from https://github.com/facebookresearch/sam3
                (the PyPI name ``sam3`` belongs to another project); weights are the
                gated Hugging Face repo ``facebook/sam3.1``. CUDA >= 12.6 is required
                by the upstream README; CPU fallback is untested here.
* ``vtracer`` — VTracer 1.x converts the matted low-res RGBA into an SVG (spline
                mode); cairosvg / resvg_py rasterises it at HD size. MIT/Apache-2.0.
                If no rasteriser is installed the pipeline falls back to native.

Availability reported by /health is discovered with importlib.util.find_spec only
(no heavy import).
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

import numpy as np

__all__ = [
    "BackendUnavailable",
    "backend_availability",
    "vtracer_upscale",
    "xbrz_upscale",
    "scalefx_upscale",
    "sam_matte",
    "reset_sam_model",
]

SAM_INSTALL_HINT = (
    "SAM 3.1 is optional. Install from source: "
    "git clone https://github.com/facebookresearch/sam3 && pip install -e sam3; "
    "weights: huggingface.co/facebook/sam3.1 (gated, request access). "
    "Note: the PyPI package named 'sam3' is NOT Meta's project."
)
VT_INSTALL_HINT = "pip install vtracer cairosvg  (or another SVG rasteriser usable by resvg_py)"


class BackendUnavailable(RuntimeError):
    """Raised when an optional backend is requested but its dependencies are missing."""


def _has(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def _find_binary(env_var: str, name: str) -> Path | None:
    """Find optional helper binary: env var, worker/bin/<name>, PATH."""
    candidates: list[Path] = []
    override = os.environ.get(env_var)
    if override:
        candidates.append(Path(override))
    # Deployed worker layout: <deploy>/hrc_worker/backends.py -> <deploy>/bin/<name>
    here = Path(__file__).resolve().parents[1] / "bin" / name
    candidates.append(here)
    if os.name == "nt" and not name.lower().endswith(".exe"):
        candidates.append(here.with_name(name + ".exe"))
    found = shutil.which(name)
    if found:
        candidates.append(Path(found))
    for c in candidates:
        if c.is_file():
            return c
    return None


def backend_availability() -> dict[str, dict[str, Any]]:
    """Cheap capability report for the health endpoint (no module imports)."""
    vtracer = _has("vtracer")
    raster = _has("cairosvg") or _has("resvg_py")
    sam3 = _has("sam3")
    torch = _has("torch")
    xbrz = _find_binary("HRC_XBRZ_BIN", "xbrz_driver")
    scalefx = _find_binary("HRC_SCALEFX_BIN", "scalefx-rs")
    try:
        from .sam_litetext import sam_litetext_status

        sam_litetext = sam_litetext_status()
    except Exception as exc:  # pragma: no cover - defensive
        sam_litetext = {"available": False, "detail": f"SAM3-LiteText status failed: {exc}"}
    return {
        "native": {"available": True, "detail": "NumPy + Pillow bicubic matte smoother (default)"},
        "vtracer": {
            "available": bool(vtracer and raster),
            "detail": (
                "vtracer + SVG rasteriser found"
                if vtracer and raster
                else f"missing {'vtracer' if not vtracer else 'an SVG rasteriser'}; {VT_INSTALL_HINT}"
            ),
        },
        "sam": {
            "available": bool(sam3 and torch),
            "detail": (
                "sam3 package found (SAM 3.1 matte stage)"
                if sam3 and torch
                else SAM_INSTALL_HINT
            ),
        },
        "sam3_litetext": sam_litetext,
        "xbrz": {
            "available": xbrz is not None,
            "detail": (
                f"xBRZ reference driver found at {xbrz} (alpha-aware, CPU, 2..6x)"
                if xbrz
                else "missing xbrz_driver; set HRC_XBRZ_BIN or put it in worker/bin/xbrz_driver"
            ),
        },
        "scalefx": {
            "available": scalefx is not None,
            "detail": (
                f"ScaleFX-rs CLI found at {scalefx} (RGBA; 9x then Lanczos to target scale)"
                if scalefx
                else "missing scalefx-rs; set HRC_SCALEFX_BIN or put it in worker/bin/scalefx-rs"
            ),
        },
    }


# ---------------------------------------------------------------------------
# VTracer: matte -> SVG splines -> raster -> RGBA (alpha is re-applied by pipeline)
# ---------------------------------------------------------------------------


def _rasterise_svg(svg: str, width: int, height: int) -> bytes:
    try:
        import cairosvg  # type: ignore

        return cairosvg.svg2png(
            bytestring=svg.encode("utf-8"), output_width=width, output_height=height
        )
    except ImportError:
        pass
    except Exception as exc:  # cairo library broken / layout error
        raise BackendUnavailable(f"cairosvg failed: {exc}") from exc
    try:
        import resvg_py  # type: ignore

        fn = getattr(resvg_py, "svg_to_bytes", None) or getattr(resvg_py, "svg_to_png", None)
        if fn is None:
            raise BackendUnavailable("resvg_py is installed but exposes no svg_to_bytes/svg_to_png")
        return fn(svg_string=svg, width=width, height=height)
    except ImportError as exc:
        raise BackendUnavailable(f"no SVG rasteriser available ({VT_INSTALL_HINT})") from exc
    except Exception as exc:
        raise BackendUnavailable(f"resvg_py rasterisation failed: {exc}") from exc


def vtracer_upscale(matted_rgba: np.ndarray, scale: int) -> np.ndarray:
    """Trace a matted low-res RGBA tile into SVG splines and rasterise at HD size.

    Returns H*scale x W*scale x 4 uint8. The caller re-applies the native smoothed
    alpha matte, so the returned alpha is not trusted.
    """
    try:
        import vtracer  # type: ignore
    except Exception as exc:
        raise BackendUnavailable(f"vtracer is not installed ({VT_INSTALL_HINT})") from exc

    from PIL import Image

    arr = np.asarray(matted_rgba, dtype=np.uint8)
    h, w = arr.shape[:2]
    kwargs: dict[str, Any] = dict(
        mode="spline",
        hierarchical="stacked",
        filter_speckle=2,
        color_precision=8,
        corner_threshold=60,
        length_threshold=3.5,
        max_iterations=10,
        splice_threshold=45,
        path_precision=2,
    )
    try:
        config = vtracer.Config(**{k: v for k, v in kwargs.items() if _config_accepts(vtracer, k)})
        svg = vtracer.convert_pixels(arr.tobytes(), w, h, config)
    except Exception as exc:
        raise BackendUnavailable(f"vtracer 1.x API rejected the call: {exc}") from exc
    if not isinstance(svg, str):
        raise BackendUnavailable("vtracer did not return an SVG string")
    png_bytes = _rasterise_svg(svg, w * scale, h * scale)
    import io

    img = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    if img.size != (w * scale, h * scale):
        img = img.resize((w * scale, h * scale), Image.Resampling.LANCZOS)
    out = np.asarray(img, dtype=np.uint8).copy()
    # Force RGB under fully-transparent pixels to zero so later alpha swapping is clean.
    out[out[:, :, 3] == 0, :3] = 0
    return out


def _config_accepts(vtracer: Any, key: str) -> bool:
    """Return whether vtracer.Config accepts keyword ``key`` (signature may vary)."""
    import inspect

    try:
        sig = inspect.signature(vtracer.Config)
        return key in sig.parameters
    except (TypeError, ValueError):
        return True


# ---------------------------------------------------------------------------
# xBRZ (alpha-aware reference driver) and ScaleFX-rs (9x RGBA upscaler)
# ---------------------------------------------------------------------------


def xbrz_upscale(rgba: np.ndarray, scale: int) -> np.ndarray:
    """Upscale a *matted* RGBA tile with the xBRZ reference C++ driver.

    The driver takes raw RGBA8 bytes; alpha is part of xBRZ's colour comparison.
    Callers must pass a 1x-bled foreground colour map under the alpha edge (the
    normal pipeline matte does this), otherwise transparent-black pixels would
    darken the edge. Supports integer factors 2..6.
    """
    arr = np.asarray(rgba, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] != 4:
        raise BackendUnavailable("xBRZ expects HxWx4 RGBA uint8 input")
    if not (2 <= int(scale) <= 6):
        raise BackendUnavailable(f"xBRZ supports scale 2..6, got {scale}")
    exe = _find_binary("HRC_XBRZ_BIN", "xbrz_driver")
    if exe is None:
        raise BackendUnavailable(
            "xBRZ driver not found (set HRC_XBRZ_BIN or put xbrz_driver in worker/bin/)"
        )
    h, w = arr.shape[:2]
    with tempfile.TemporaryDirectory(prefix="hrc-xbrz-") as tmp:
        src = Path(tmp) / "in.rgba"
        dst = Path(tmp) / "out.rgba"
        arr.tofile(src)
        try:
            proc = subprocess.run(
                [str(exe), str(src), str(dst), str(w), str(h), str(int(scale))],
                capture_output=True,
                text=True,
                timeout=300,
            )
        except Exception as exc:  # noqa: BLE001
            raise BackendUnavailable(f"xBRZ driver failed to run: {exc}") from exc
        if proc.returncode != 0 or not dst.exists():
            raise BackendUnavailable(
                f"xBRZ driver failed (exit {proc.returncode}): {proc.stderr.strip()[:300]}"
            )
        out = np.fromfile(dst, dtype=np.uint8)
    expect = w * h * scale * scale * 4
    if out.size != expect:
        raise BackendUnavailable(
            f"xBRZ output size {out.size} != expected {expect}"
        )
    return np.ascontiguousarray(out.reshape(h * scale, w * scale, 4))


def scalefx_upscale(rgba: np.ndarray, scale: int) -> np.ndarray:
    """Upscale a matted RGBA tile with the standalone ScaleFX-rs CLI.

    The CLI always emits 9x (``scale9x``). For other target factors we LANCZOS
    resample the 9x RGBA output down/up to ``w*scale x h*scale``. Alpha is part
    of RGBA and is preserved by the CLI; callers should still verify edges on
    their game frames.
    """
    arr = np.asarray(rgba, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] != 4:
        raise BackendUnavailable("ScaleFX expects HxWx4 RGBA uint8 input")
    if int(scale) < 1 or int(scale) > 16:
        raise BackendUnavailable(f"ScaleFX target scale must be 1..16, got {scale}")
    exe = _find_binary("HRC_SCALEFX_BIN", "scalefx-rs")
    if exe is None:
        raise BackendUnavailable(
            "ScaleFX-rs not found (set HRC_SCALEFX_BIN or put scalefx-rs in worker/bin/)"
        )
    from PIL import Image

    h, w = arr.shape[:2]
    with tempfile.TemporaryDirectory(prefix="hrc-scalefx-") as tmp:
        src = Path(tmp) / "in.png"
        dst = Path(tmp) / "out9.png"
        Image.fromarray(arr, "RGBA").save(src)
        try:
            proc = subprocess.run(
                [str(exe), str(src), str(dst)],
                capture_output=True,
                text=True,
                timeout=300,
            )
        except Exception as exc:  # noqa: BLE001
            raise BackendUnavailable(f"ScaleFX-rs failed to run: {exc}") from exc
        if proc.returncode != 0 or not dst.exists():
            raise BackendUnavailable(
                f"ScaleFX-rs failed (exit {proc.returncode}): {proc.stderr.strip()[:300]}"
            )
        img = Image.open(dst).convert("RGBA")
        if img.size != (w * 9, h * 9):
            raise BackendUnavailable(
                f"ScaleFX-rs unexpected output size {img.size}, expected {(w * 9, h * 9)}"
            )
        if int(scale) != 9:
            img = img.resize((w * int(scale), h * int(scale)), Image.Resampling.LANCZOS)
        return np.asarray(img, dtype=np.uint8).copy()


# ---------------------------------------------------------------------------
# SAM 3.1: image model text/box prompted segmentation -> binary/soft matte
# ---------------------------------------------------------------------------

_sam_lock = threading.Lock()
_sam_cache: dict[str, Any] = {}


def reset_sam_model() -> None:
    with _sam_lock:
        _sam_cache.clear()


def _get_sam(device: str | None = None):
    """Lazily build and cache the SAM 3.1 image model + processor."""
    with _sam_lock:
        if "model" in _sam_cache:
            return _sam_cache["model"], _sam_cache["device"]
        try:
            import torch  # type: ignore
            from sam3.model_builder import build_sam3_image_model  # type: ignore
            from sam3.model.sam3_image_processor import Sam3Processor  # type: ignore
        except Exception as exc:  # pragma: no cover - optional dependency
            raise BackendUnavailable(f"SAM 3.1 is not installed: {exc}. {SAM_INSTALL_HINT}") from exc
        dev = device or ("cuda" if torch.cuda.is_available() else "cpu")
        try:
            model = build_sam3_image_model(device=dev, eval_mode=True)
        except Exception as exc:  # gated weights, CUDA mismatch, OOM ...
            raise BackendUnavailable(f"could not build the SAM 3.1 image model: {exc}") from exc
        _sam_cache.update(model=model, device=dev, processor_cls=Sam3Processor)
        return model, dev


def sam_matte(
    raw_rgba: np.ndarray,
    prompt: str | None = None,
    box: tuple[float, float, float, float] | None = None,
    confidence_threshold: float = 0.4,
    device: str | None = None,
) -> np.ndarray:
    """Segment a sprite/UI element with SAM 3.1 and return a HxW float32 matte.

    ``prompt`` is a concept / noun phrase (``"the knight"``); ``box`` is SAM's
    normalised box prompt ``(cx, cy, w, h)`` in 0..1 coordinates. At least one
    of them is required. (The image API has no public point prompt.)

    The state dict returned by ``Sam3Processor`` is expected to contain ``masks``
    and ``scores``; the highest-scoring mask is used. This adapter is optional:
    it raises BackendUnavailable with instructions when sam3 is not installed.
    """
    if not prompt and not box:
        raise BackendUnavailable("SAM backend needs a text `prompt` (and/or a box)")
    try:
        import torch  # type: ignore
    except Exception as exc:  # pragma: no cover
        raise BackendUnavailable(f"torch is not installed: {exc}") from exc

    model, dev = _get_sam(device)
    try:
        from PIL import Image

        processor_cls = _sam_cache["processor_cls"]
        processor = processor_cls(model, device=dev, confidence_threshold=float(confidence_threshold))
        state = processor.set_image(Image.fromarray(np.asarray(raw_rgba)[:, :, :3].astype(np.uint8)))
        if prompt:
            state = processor.set_text_prompt(prompt=prompt, state=state)
        if box is not None:
            state = processor.add_geometric_prompt(box=list(box), label=True, state=state)
        masks = state.get("masks")
        if masks is None:
            raise BackendUnavailable("SAM 3.1 returned no masks for this prompt")
        scores = state.get("scores")
        m = masks
        if hasattr(m, "detach"):
            m = m.detach().float().cpu().numpy()
        m = np.asarray(m, dtype=np.float32)
        if m.ndim == 4:
            m = m[:, 0]
        elif m.ndim == 2:
            m = m[None]
        if m.ndim != 3:
            raise BackendUnavailable(f"unexpected SAM mask shape {m.shape}")
        idx = 0
        if scores is not None:
            s = scores.detach().float().cpu().numpy() if hasattr(scores, "detach") else np.asarray(scores)
            s = s.reshape(-1)
            if s.size >= m.shape[0]:
                idx = int(np.argmax(s[: m.shape[0]]))
        best = m[idx]
        # Logits may be arbitrary floats; squash them to probabilities.
        if best.min() < 0.0 or best.max() > 1.0:
            best = 1.0 / (1.0 + np.exp(-best.astype(np.float32)))
        h, w = np.asarray(raw_rgba).shape[:2]
        if best.shape != (h, w):
            img = Image.fromarray((np.clip(best, 0, 1) * 255).astype(np.uint8))
            best = np.asarray(img.resize((w, h), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0
        return np.clip(best, 0.0, 1.0).astype(np.float32)
    except BackendUnavailable:
        raise
    except Exception as exc:  # pragma: no cover - only reached with a real SAM install
        raise BackendUnavailable(f"SAM 3.1 inference failed: {exc}") from exc
