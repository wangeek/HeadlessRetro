#!/usr/bin/env python3
"""Run community Real-ESRGAN style weights on the SWORD frame with spandrel (server side).

Models in ./models:
  diffusion_pytorch_model.safetensors   (hlky/RealESRGAN_x4plus_anime_6B)
  4x_NMKD-Superscale-SP_178000_G.pth   (gemasai/4x_NMKD-Superscale-SP_178000_G)
Outputs in ./out:
  esrgan_anime6b_4x.png, esrgan_nmkd_4x.png
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
OUT.mkdir(exist_ok=True)
MODELS = HERE / "models"


def run_model(path: Path, out_name: str, scale_expected: int = 4):
    from spandrel import ModelLoader

    print("==", path.name, flush=True)
    t0 = time.time()
    loader = ModelLoader()
    model = loader.load_from_file(str(path))
    print("  loaded:", getattr(model, "architecture", None), "scale:", getattr(model, "scale", None), "in", round(time.time() - t0, 1), "s", flush=True)
    print("  desc:", getattr(model, "description", "")[:300], flush=True)
    model.eval()
    model.to("cuda")
    img = Image.open(HERE / "raw.png").convert("RGB")
    arr = np.asarray(img).astype(np.float32) / 255.0
    ten = torch.from_numpy(arr).permute(2, 0, 1).unsqueeze(0).to("cuda")
    t0 = time.time()
    torch.cuda.reset_peak_memory_stats()
    with torch.inference_mode():
        try:
            out = model(ten)
        except Exception as exc:  # noqa: BLE001
            print("  full-image failed:", repr(exc), "-> trying 256px tiles", flush=True)
            raise
    out = out.clamp(0, 1)
    print("  inference", round(time.time() - t0, 2), "s, shape", tuple(out.shape), "peak GB", round(torch.cuda.max_memory_allocated() / 1024**3, 2), flush=True)
    res = out[0].detach().float().cpu().numpy().transpose(1, 2, 0)
    res = (res * 255.0).round().clip(0, 255).astype(np.uint8)
    im = Image.fromarray(res, "RGB")
    im.save(OUT / out_name)
    print("  saved", OUT / out_name, im.size, flush=True)


def main():
    print("torch", torch.__version__, "cuda", torch.cuda.is_available(), torch.cuda.get_device_name(0))
    run_model(MODELS / "diffusion_pytorch_model.safetensors", "esrgan_anime6b_4x.png")
    run_model(MODELS / "4x_NMKD-Superscale-SP_178000_G.pth", "esrgan_nmkd_4x.png")


if __name__ == "__main__":
    main()
