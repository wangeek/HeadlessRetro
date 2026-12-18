"""SAM3-LiteText-S0 text-prompted matte service (optional, GPU server).

Model: https://huggingface.co/vil-uob/sam3-litetext-s0
  - SAM3 ViT-H image encoder + MobileCLIP text encoder (42.5M text params)
  - 2.117 GB safetensors, declared Apache-2.0 on the card (derived from SAM3)
  - Transformers >= 5.6 (``sam3_lite_text`` architecture), official processor
    ``Sam3Processor.post_process_instance_segmentation``.

This module is a *frame-level* service: given a screenshot and a text prompt it
returns full-resolution binary masks. It is deliberately NOT the per-tile
``/compile`` pipeline: a 16x16 tile has no context for a concept prompt.

Server-side environment (see docs/SAM_VARIANTS.md for the install story):

    export HRC_SAM3_LITETEXT_DIR=~/hrc_tools/models/sam3-litetext-s0
    # torch >= 2.7 built for the driver's CUDA (cu128 on driver 570.181)
    python -m hrc_worker serve --host 0.0.0.0 --port 8787

Everything heavy is imported lazily, so the plain CPU worker still starts on
numpy + Pillow only. We observed (RTX 4060 8GB): bf16 weights, ~1.5GB peak
VRAM, ~0.4 s per prompt after a ~1.1 s cold load on a 640x480 screenshot.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

__all__ = [
    "SamLiteUnavailable",
    "sam_litetext_status",
    "sam_litetext_matte",
    "reset_sam_litetext",
]

MODEL_ID = "vil-uob/sam3-litetext-s0"
DEFAULT_MODEL_DIR = os.path.expanduser(
    os.environ.get("HRC_SAM3_LITETEXT_DIR", "~/hrc_tools/models/sam3-litetext-s0")
)

_state: dict[str, Any] = {}
_load_lock = threading.Lock()
_infer_lock = threading.Lock()


class SamLiteUnavailable(RuntimeError):
    """SAM3-LiteText cannot be used (missing deps / weights / CUDA)."""


def resolve_model_dir(model_dir: str | None = None) -> str:
    chosen = model_dir or os.environ.get("HRC_SAM3_LITETEXT_DIR") or DEFAULT_MODEL_DIR
    return os.path.abspath(os.path.expanduser(str(chosen)))


def sam_litetext_status(model_dir: str | None = None) -> dict[str, Any]:
    """Cheap availability probe (no torch/transformers import)."""
    path = resolve_model_dir(model_dir)
    import importlib.util

    def has(name: str) -> bool:
        try:
            return importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            return False

    missing = []
    if not has("torch"):
        missing.append("torch")
    if not has("transformers"):
        missing.append("transformers")
    if not has("PIL"):
        missing.append("Pillow")
    cfg_ok = Path(path, "config.json").is_file() and Path(path, "model.safetensors").is_file()
    if not cfg_ok:
        missing.append(f"weights at {path}")
    if missing:
        return {
            "available": False,
            "detail": (
                "SAM3-LiteText-S0 not ready; missing " + ", ".join(missing)
                + ". Install torch>=2.7 for your driver CUDA + transformers>=5.6 and download "
                + MODEL_ID + " into HRC_SAM3_LITETEXT_DIR (ungated, ~2.1GB)."
            ),
            "model": MODEL_ID,
            "model_dir": path,
        }
    return {
        "available": True,
        "detail": f"SAM3-LiteText-S0 weights found at {path}; POST /sam3/matte with image_png + prompt",
        "model": MODEL_ID,
        "model_dir": path,
    }


def reset_sam_litetext() -> None:
    with _load_lock:
        _state.clear()


def _ensure_loaded(model_dir: str | None = None):
    """Load the processor + model once per process (bf16 on CUDA when possible)."""
    with _load_lock:
        if "model" in _state:
            return _state["model"], _state["processor"], _state["torch"], _state["device"]
        try:
            import torch
            from transformers import AutoModel, AutoProcessor
        except Exception as exc:  # pragma: no cover - depends on optional installs
            raise SamLiteUnavailable(f"torch/transformers cannot be imported: {exc}") from exc
        path = resolve_model_dir(model_dir)
        if not Path(path, "config.json").is_file():
            raise SamLiteUnavailable(
                f"SAM3-LiteText weights not found at {path}. Set HRC_SAM3_LITETEXT_DIR to a folder "
                f"containing config.json + model.safetensors (download {MODEL_ID}, ~2.1GB)."
            )
        if not torch.cuda.is_available():
            raise SamLiteUnavailable(
                "CUDA is not available to torch. On this server torch must be a wheel built for the "
                "driver's CUDA (cu128 for driver 570.181); CPU inference is not supported by this adapter."
            )
        t0 = time.perf_counter()
        try:
            processor = AutoProcessor.from_pretrained(path, local_files_only=True)
            model = AutoModel.from_pretrained(
                path,
                dtype=torch.bfloat16,
                device_map="auto",
                use_kernels=False,
                local_files_only=True,
            )
            model.eval()
        except Exception as exc:  # pragma: no cover
            raise SamLiteUnavailable(f"loading SAM3-LiteText from {path} failed: {exc}") from exc
        _state.update(
            model=model,
            processor=processor,
            torch=torch,
            device=str(next(model.parameters()).device),
            loaded_s=round(time.perf_counter() - t0, 3),
            model_dir=path,
        )
        return model, processor, torch, _state["device"]


def sam_litetext_matte(
    image_png: bytes,
    prompt: str,
    threshold: float = 0.5,
    mask_threshold: float = 0.5,
    max_masks: int = 16,
    model_dir: str | None = None,
) -> dict[str, Any]:
    """Segment ``image_png`` by a text prompt and return full-frame masks.

    Returns a JSON-able dict::

        {"masks": [{"score": 0.785, "bbox": [x0, y0, x1, y1],
                    "mask": uint8 HxW array in {0,255}, "area": int}, ...],
         "width": W, "height": H, "prompt": ..., "backend": "sam3_litetext-s0",
         "timings_ms": {"load": ..., "inference": ...}, "vram_peak_gb": ...}

    The masks are uint8 NumPy arrays (the HTTP layer encodes them as grayscale PNG).
    """
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must be a non-empty string")
    if not (0.0 < float(threshold) <= 1.0):
        raise ValueError("threshold must be in (0, 1]")
    if not (0.0 < float(mask_threshold) <= 1.0):
        raise ValueError("mask_threshold must be in (0, 1]")

    import io

    from PIL import Image

    image = Image.open(io.BytesIO(image_png))
    image.load()
    image = image.convert("RGB")
    width, height = image.size

    model, processor, torch, device = _ensure_loaded(model_dir)

    with _infer_lock:
        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
        t0 = time.perf_counter()
        inputs = processor(images=image, text=prompt.strip(), return_tensors="pt").to(device)
        with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
            outputs = model(**inputs)
        result = processor.post_process_instance_segmentation(
            outputs,
            threshold=float(threshold),
            mask_threshold=float(mask_threshold),
            target_sizes=inputs["original_sizes"].tolist(),
        )[0]
        infer_s = time.perf_counter() - t0
        peak_gb = (
            round(torch.cuda.max_memory_allocated() / (1024 ** 3), 3)
            if torch.cuda.is_available()
            else None
        )

    masks_out = []
    scores = result.get("scores", [])
    masks = result.get("masks", [])
    for i in range(len(masks)):
        m = masks[i]
        if hasattr(m, "detach"):
            m = m.detach().float().cpu().numpy()
        m = np.asarray(m)
        if m.ndim > 2:
            m = m.reshape(m.shape[-2:])
        boolean = (m > 0.5) if m.dtype != np.bool_ else m
        if boolean.shape != (height, width):
            # Defensive resize if a model/processor version returns another grid.
            from PIL import Image as _I

            boolean = np.asarray(
                _I.fromarray(boolean.astype(np.uint8) * 255).resize((width, height), _I.Resampling.NEAREST)
            ) > 127
        ys, xs = np.nonzero(boolean)
        bbox = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())] if len(xs) else [0, 0, 0, 0]
        score = float(scores[i]) if i < len(scores) else 0.0
        if hasattr(scores, "__getitem__") and hasattr(scores[i], "item"):
            score = float(scores[i].item())
        masks_out.append(
            {
                "score": round(score, 6),
                "bbox": bbox,
                "mask": (boolean.astype(np.uint8) * 255),
                "area": int(boolean.sum()),
            }
        )
    masks_out.sort(key=lambda r: r["score"], reverse=True)
    masks_out = masks_out[: int(max_masks)]

    return {
        "masks": masks_out,
        "width": width,
        "height": height,
        "prompt": prompt.strip(),
        "backend": "sam3_litetext-s0",
        "model": MODEL_ID,
        "threshold": float(threshold),
        "mask_threshold": float(mask_threshold),
        "timings_ms": {"load": int(round(_state.get("loaded_s", 0.0) * 1000)),
                       "inference": int(round(infer_s * 1000))},
        "vram_peak_gb": peak_gb,
        "device": device,
    }
