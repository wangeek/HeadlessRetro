"""Submit the first controlled ground A/B probe to ComfyUI.

A: raw 64x39 ground, nearest 8x (no ScaleFX)
B: same region after ScaleFX 9x, resized back to 512x312
Everything except the input image is identical.
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "http://172.17.10.17:8188"
OUT = Path(__file__).resolve().parent / "results" / "ground_probe"
OUT.mkdir(parents=True, exist_ok=True)
SEED = 12345
STEPS = 24
CFG = 6.0
DENOISE = 0.35
CN_STRENGTH = 0.8


POS = (
    "reddish brown dry dirt ground, hand-painted 2D RPG terrain texture, "
    "fine sandy soil, scattered tiny pebbles and small grit, subtle earthy mottling, "
    "soft painted shading, top-down view, no objects"
)
NEG = (
    "worm, intestine, lava, molten, plastic, glossy clay, thick swirls, large veins, "
    "heavy noise, blurry, text, watermark, characters, buildings, grass, objects, border"
)


def post(path, data, timeout=30):
    req = urllib.request.Request(
        BASE + path, data=json.dumps(data).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def get(path, timeout=30):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read())


def build(input_image, prefix):
    return {
        "1": {"class_type": "CheckpointLoaderSimple",
              "inputs": {"ckpt_name": "sd_xl_base_1.0.safetensors"}},
        "2": {"class_type": "ControlNetLoader",
              "inputs": {"control_net_name": "controlnet-tile-sdxl.safetensors"}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": POS, "clip": ["1", 1]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"text": NEG, "clip": ["1", 1]}},
        "5": {"class_type": "LoadImage", "inputs": {"image": input_image}},
        "6": {"class_type": "VAEEncode",
              "inputs": {"pixels": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "ControlNetApplyAdvanced", "inputs": {
            "positive": ["3", 0], "negative": ["4", 0], "control_net": ["2", 0],
            "image": ["5", 0], "strength": CN_STRENGTH,
            "start_percent": 0.0, "end_percent": 1.0, "vae": ["1", 2]}},
        "8": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "seed": SEED, "steps": STEPS, "cfg": CFG,
            "sampler_name": "dpmpp_2m", "scheduler": "karras",
            "positive": ["7", 0], "negative": ["7", 1],
            "latent_image": ["6", 0], "denoise": DENOISE}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["1", 2]}},
        "10": {"class_type": "SaveImage",
               "inputs": {"images": ["9", 0], "filename_prefix": prefix}},
    }


def run_one(kind, input_image, prefix):
    r = post("/prompt", {"prompt": build(input_image, prefix), "client_id": "hrc-ground-probe"})
    print("SUBMIT", kind, json.dumps(r)[:500], flush=True)
    pid = r.get("prompt_id")
    if not pid:
        raise SystemExit(1)
    t0 = time.time()
    while time.time() - t0 < 300:
        h = get(f"/history/{pid}")
        if pid in h:
            info = h[pid]
            print("DONE", kind, "elapsed_s", round(time.time() - t0, 1),
                  "status", info.get("status", {}).get("status_str"), flush=True)
            print(json.dumps(info.get("outputs", {}))[:800], flush=True)
            if info.get("status", {}).get("status_str") in ("error", "failed"):
                print(json.dumps(info.get("status", {}))[:2000], flush=True)
                raise SystemExit(2)
            images = []
            for v in info.get("outputs", {}).values():
                images.extend(v.get("images", []))
            for im in images:
                fn = im["filename"]
                url = BASE + "/view?" + urllib.parse.urlencode({
                    "filename": fn, "subfolder": im.get("subfolder", ""), "type": im.get("type", "output")
                })
                with urllib.request.urlopen(url, timeout=60) as resp:
                    blob = resp.read()
                dest = OUT / fn
                dest.write_bytes(blob)
                print("SAVED", dest, len(blob), flush=True)
            return {"prompt_id": pid, "elapsed_s": round(time.time() - t0, 1), "outputs": images}
        time.sleep(2)
    print("TIMEOUT", kind, pid, flush=True)
    raise SystemExit(3)


def main():
    meta = {
        "seed": SEED, "steps": STEPS, "cfg": CFG, "denoise": DENOISE,
        "cn_strength": CN_STRENGTH, "positive": POS, "negative": NEG,
    }
    results = {}
    results["raw_nn"] = run_one("raw_nn", "ground_nn8x_512x312.png", "ground_probe_raw_nn_tile")
    results["scale_sfx"] = run_one("scale_sfx", "ground_scale_512x312.png", "ground_probe_sfx_tile")
    (OUT / "ground_probe_result.json").write_text(
        json.dumps({"params": meta, "jobs": results}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
