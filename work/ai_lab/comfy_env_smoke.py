"""Minimal ComfyUI environment probe: SDXL + Tile ControlNet + a 512x512 downscale.

Submits one job to the persistent service and waits for its history. This does
not use any custom nodes: only ComfyUI's core nodes.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request

BASE = "http://172.17.10.17:8188"
PREFIX = "envcheck_tile_sdxl"
INPUT_IMAGE = "wuxia_target.png"


def post(path, data, timeout=30):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(data).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def get(path, timeout=30):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read())


def main():
    prompt = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "sd_xl_base_1.0.safetensors"}},
        "2": {"class_type": "ControlNetLoader", "inputs": {"control_net_name": "controlnet-tile-sdxl.safetensors"}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {
            "text": "ancient Chinese wuxia game scene, carved white stone archway, grey roof tiles, "
                    "hand-painted 2D RPG art, reddish-brown dirt ground with fine pebbles, detailed materials",
            "clip": ["1", 1]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {
            "text": "worm-like swirls, lava texture, plastic, blurry, watermark, text, deformed",
            "clip": ["1", 1]}},
        "5": {"class_type": "LoadImage", "inputs": {"image": INPUT_IMAGE}},
        "6": {"class_type": "ImageScale", "inputs": {
            "image": ["5", 0], "upscale_method": "lanczos", "width": 512, "height": 512, "crop": "center"}},
        "7": {"class_type": "VAEEncode", "inputs": {"pixels": ["6", 0], "vae": ["1", 2]}},
        "8": {"class_type": "ControlNetApplyAdvanced", "inputs": {
            "positive": ["3", 0], "negative": ["4", 0], "control_net": ["2", 0],
            "image": ["6", 0], "strength": 0.5, "start_percent": 0.0, "end_percent": 1.0,
            "vae": ["1", 2]}},
        "9": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "seed": 20261220, "steps": 8, "cfg": 6.0,
            "sampler_name": "dpmpp_2m", "scheduler": "karras",
            "positive": ["8", 0], "negative": ["8", 1], "latent_image": ["7", 0], "denoise": 0.35}},
        "10": {"class_type": "VAEDecode", "inputs": {"samples": ["9", 0], "vae": ["1", 2]}},
        "11": {"class_type": "SaveImage", "inputs": {"images": ["10", 0], "filename_prefix": PREFIX}},
    }
    r = post("/prompt", {"prompt": prompt, "client_id": "hrc-env-smoke"})
    print("submit:", json.dumps(r)[:1000], flush=True)
    pid = r.get("prompt_id")
    if not pid:
        raise SystemExit(1)
    t0 = time.time()
    while time.time() - t0 < 300:
        h = get(f"/history/{pid}")
        if pid in h:
            info = h[pid]
            print("elapsed_s", round(time.time() - t0, 1), "status", info.get("status", {}).get("status_str"), flush=True)
            for k, v in info.get("outputs", {}).items():
                print("OUTPUT", k, json.dumps(v)[:600], flush=True)
            if info.get("status", {}).get("status_str") in ("error", "failed"):
                print("STATUS", json.dumps(info.get("status", {}))[:2000], flush=True)
                raise SystemExit(2)
            return
        time.sleep(2)
    print("TIMEOUT waiting for", pid)
    raise SystemExit(3)


if __name__ == "__main__":
    main()
