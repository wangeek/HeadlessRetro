"""SwinIR-S x4 lightweight probe through the GPU ComfyUI server.

Deploy prerequisites (done on 172.17.10.17):
  * ComfyUI-SwinIR custom node in ComfyUI/custom_nodes,
  * models/upscale_models/002_lightweightSR_DIV2K_s64w8_SwinIR-S_x4.pth
    (official lightweightSR S x4 weight; 17,225,941 B; 4,173,660 params).
This script uploads the four native test images, runs SwinIRRun with the
configuration documented for SwinIR-S lightweight (embed_dim=60,
depths/num_heads=[6,6,6,6], window=8, img_size=64, tile_size=512), downloads
the x4 outputs and records timings.  Determinism is checked by running the
last input twice.
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.parse
from pathlib import Path

import requests
import numpy as np
from PIL import Image

BASE = "http://172.17.10.17:8188"
HERE = Path(__file__).resolve().parent
RES = HERE / "results" / "swinir_probe"
INP = RES / "inputs"
OUT = RES / "outputs"
OUT.mkdir(parents=True, exist_ok=True)

MODEL = "002_lightweightSR_DIV2K_s64w8_SwinIR-S_x4.pth"
INPUTS = ["sword_frame_7040", "sword_block_d61_176x144", "cmdj2_state0050", "cmdj2_state0307"]


def upload(path: Path, name: str) -> str:
    with path.open("rb") as fh:
        r = requests.post(BASE + "/upload/image",
                          files={"image": (name, fh, "image/png")},
                          data={"type": "input", "overwrite": "true"}, timeout=120)
    r.raise_for_status()
    j = r.json()
    print("UPLOAD", r.status_code, j, flush=True)
    return j.get("name", name)


def workflow(img_name: str, prefix: str):
    return {
        "1": {"class_type": "SwinIRLoader", "inputs": {
            "model_name": MODEL,
            "model_type": "lightweightSR",
            "upscale": 4,
            "window_size": 8,
            "embed_dim": 60,
            "depths": "6, 6, 6, 6",
            "num_heads": "6, 6, 6, 6",
            "mlp_ratio": 2.0,
            "img_size": 64,
        }},
        "2": {"class_type": "LoadImage", "inputs": {"image": img_name}},
        "3": {"class_type": "SwinIRRun", "inputs": {
            "swinir_model": ["1", 0], "images": ["2", 0], "tile_size": 512, "overlap": 32}},
        "4": {"class_type": "SaveImage", "inputs": {"images": ["3", 0], "filename_prefix": prefix}},
    }


def submit_and_wait(prompt, timeout=300):
    t0 = time.time()
    r = requests.post(BASE + "/prompt", json={"prompt": prompt, "client_id": "hrc-swinir-probe"}, timeout=60)
    print("SUBMIT", r.status_code, r.text[:500], flush=True)
    r.raise_for_status()
    pid = r.json().get("prompt_id")
    if not pid:
        raise RuntimeError(r.text[:1000])
    while time.time() - t0 < timeout:
        h = requests.get(BASE + f"/history/{pid}", timeout=30).json()
        if pid in h:
            info = h[pid]
            status = info.get("status") or {}
            print("DONE", pid, "elapsed_s", round(time.time() - t0, 2),
                  "status", status.get("status_str"), flush=True)
            if status.get("status_str") in ("error", "failed"):
                print("STATUS", json.dumps(status)[:2000], flush=True)
                raise RuntimeError("ComfyUI job failed")
            return pid, info, time.time() - t0
        time.sleep(0.5)
    raise TimeoutError(pid)


def download_image(item) -> bytes:
    u = BASE + "/view?" + urllib.parse.urlencode({
        "filename": item["filename"], "subfolder": item.get("subfolder", ""),
        "type": item.get("type", "output")})
    r = requests.get(u, timeout=120)
    r.raise_for_status()
    return r.content


def run_one(stem: str, tag: str | None = None, upload_name: str | None = None):
    name = upload_name or upload(INP / f"{stem}.png", f"hrc_swinir_{stem}.png")
    prefix = f"hrc_swinir_{tag or stem}"
    pid, info, elapsed = submit_and_wait(workflow(name, prefix))
    images = []
    for v in info.get("outputs", {}).values():
        images.extend(v.get("images", []))
    if not images:
        raise RuntimeError("no images in output")
    item = images[0]
    data = download_image(item)
    dest = OUT / f"{stem}__swinir_s_x4{('__' + tag) if tag else ''}.png"
    dest.write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    print("SAVED", dest.name, len(data), sha[:16], flush=True)
    return {"prompt_id": pid, "elapsed_s": round(elapsed, 3),
            "filename": dest.name, "sha256": sha, "bytes": len(data),
            "image_item": item}


def main():
    res = {"model_file": MODEL, "base": BASE, "inputs": {}, "double_run": {}}
    for stem in INPUTS:
        r = run_one(stem)
        res["inputs"][stem] = r
    # determinism check: run last input again
    stem = INPUTS[-1]
    r1 = res["inputs"][stem]
    r2 = run_one(stem, tag="repeat", upload_name=f"hrc_swinir_{stem}.png")
    a = np.asarray(Image.open(OUT / r1["filename"]).convert("RGB"))
    b = np.asarray(Image.open(OUT / r2["filename"]).convert("RGB"))
    res["double_run"] = {"first": r1["sha256"], "second": r2["sha256"],
                         "file_hash_identical": r1["sha256"] == r2["sha256"],
                         "pixel_identical": bool(np.array_equal(a, b)),
                         "first_elapsed_s": r1["elapsed_s"], "second_elapsed_s": r2["elapsed_s"]}
    (RES / "swinir_probe.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
