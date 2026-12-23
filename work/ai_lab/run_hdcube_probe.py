"""Evaluate HDcube (Venomalia) weights directly in ComfyUI on our four native inputs.

Downloaded official repo weights (main @ 3c54c27, 2026-10-31):
  v4Compact/4xHDCube4Compact.pth, v4Digital/4xHDcubeDigital-A.pth and B,
  v4DigitalCompact/4xHDcubeDigitalCompact.pth, v3/4xHDcube3_500k.pth,
  Compact/2xHDCubeCompact 500k.pth.
They were placed in models/upscale_models/HDcube_*.pth and run through
UpscaleModelLoader -> ImageUpscaleWithModel -> SaveImage (spandrel).
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import numpy as np
import requests
from PIL import Image

import run_swinir_probe as base

RES = base.HERE / "results" / "hdcube_probe"
OUT = RES / "outputs"
OUT.mkdir(parents=True, exist_ok=True)
STEMS = base.INPUTS

MODELS = [
    ("hdcube4compact", "HDcube_4xHDCube4Compact.pth", 4, "RealESRGAN Compact", 621424),
    ("hdcube4digitalcompact", "HDcube_4xHDcubeDigitalCompact.pth", 4, "DAT", 572766),
    ("hdcube4digitalA", "HDcube_4xHDcubeDigital-A.pth", 4, "ESRGAN/RealESRGAN", 16697987),
    ("hdcube4digitalB", "HDcube_4xHDcubeDigital-B.pth", 4, "ESRGAN/RealESRGAN", 16697987),
    # re-saved as plain state_dict (PyTorch weights_only=True rejects OrderedDict)
    ("hdcube3", "HDcube_4xHDcube3_500k_safe.pth", 4, "ESRGAN", 16697987),
    # params_ema chosen; both params/params_ema were present in the original
    ("hdcube2compact", "HDcube_2xHDCubeCompact_500k_ema_safe.pth", 2, "RealESRGAN Compact", 600652),
]


def workflow(model_name: str, img_name: str, prefix: str):
    return {
        "1": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": model_name}},
        "2": {"class_type": "LoadImage", "inputs": {"image": img_name}},
        "3": {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["1", 0], "image": ["2", 0]}},
        "4": {"class_type": "SaveImage", "inputs": {"images": ["3", 0], "filename_prefix": prefix}},
    }


def main():
    res = {"base": base.BASE, "models": [], "runs": {}, "determinism": {}}
    for tag, model_file, scale, arch, params in MODELS:
        res["models"].append({"tag": tag, "file": model_file, "scale": scale, "arch": arch, "params": params})
        res["runs"][tag] = {}
        for stem in STEMS:
            inp = base.INP / f"{stem}.png"
            name = base.upload(inp, f"hrc_hdcube_{stem}.png")
            prefix = f"hrc_hdcube_{tag}_{stem}"
            pid, info, elapsed = base.submit_and_wait(workflow(model_file, name, prefix), timeout=1200)
            imgs = []
            for v in info.get("outputs", {}).values():
                imgs.extend(v.get("images", []))
            if not imgs:
                raise RuntimeError(f"no image output {tag} {stem}")
            data = base.download_image(imgs[0])
            dest = OUT / f"{stem}__{tag}.png"
            dest.write_bytes(data)
            im = Image.open(dest)
            expected = (Image.open(inp).width * scale, Image.open(inp).height * scale)
            if im.size != expected:
                raise RuntimeError(f"unexpected size {tag} {stem}: {im.size} vs {expected}")
            rec = {"prompt_id": pid, "elapsed_s": round(elapsed, 3), "file": dest.name,
                   "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
                   "width": im.width, "height": im.height}
            res["runs"][tag][stem] = rec
            print("SAVED", dest.name, im.size, round(elapsed, 2), "s", flush=True)

    # determinism check on one model/input
    tag, model_file, *_ = MODELS[0]
    stem = STEMS[-1]
    inp = base.INP / f"{stem}.png"
    name = base.upload(inp, f"hrc_hdcube_{stem}.png")
    pid, info, elapsed = base.submit_and_wait(workflow(model_file, name, f"hrc_hdcube_{tag}_{stem}_repeat"), timeout=1200)
    imgs = [im for v in info.get("outputs", {}).values() for im in v.get("images", [])]
    data = base.download_image(imgs[0])
    p2 = OUT / f"{stem}__{tag}__repeat.png"
    p2.write_bytes(data)
    a = np.asarray(Image.open(OUT / f"{stem}__{tag}.png").convert("RGB"))
    b = np.asarray(Image.open(p2).convert("RGB"))
    res["determinism"] = {"model": tag, "stem": stem, "pixel_identical": bool(np.array_equal(a, b)),
                          "max_abs_diff": int(np.abs(a.astype(np.int16) - b.astype(np.int16)).max()),
                          "elapsed_s": round(elapsed, 3)}
    (RES / "hdcube_probe.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res["determinism"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
