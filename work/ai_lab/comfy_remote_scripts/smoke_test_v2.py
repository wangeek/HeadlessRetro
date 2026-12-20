import json, time, urllib.request, sys

BASE = "http://127.0.0.1:8188"

def post(path, data):
    req = urllib.request.Request(BASE + path, data=json.dumps(data).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=30).read())

def get(path):
    return json.loads(urllib.request.urlopen(BASE + path, timeout=30).read())

POS = "masterpiece, best quality, ultra detailed, ancient Chinese wuxia game scene, white marble stone archway with carved ornaments and weathered texture, traditional grey ceramic roof tiles with moss and subtle highlights, a lone swordsman seen from behind wearing white robes and blue boots, black hair, sword strapped on back, reddish brown dirt ground with fine gravel and small pebbles, green bushes, hand-painted 2D RPG art style, cinematic lighting, crisp edges, detailed materials"
NEG = "worm-like swirls, melting, lava texture, plastic, smooth clay, blurry, low quality, jpeg artifacts, watermark, text, oversaturated, deformed, extra limbs"

def build(denoise, seed, prefix):
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "sd_xl_base_1.0.safetensors"}},
        "2": {"class_type": "ControlNetLoader", "inputs": {"control_net_name": "controlnet-tile-sdxl.safetensors"}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": POS, "clip": ["1", 1]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"text": NEG, "clip": ["1", 1]}},
        "5": {"class_type": "LoadImage", "inputs": {"image": "wuxia_target.png"}},
        "6": {"class_type": "VAEEncode", "inputs": {"pixels": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "ControlNetApplyAdvanced", "inputs": {
            "positive": ["3", 0], "negative": ["4", 0], "control_net": ["2", 0],
            "image": ["5", 0], "strength": 0.75, "start_percent": 0.0, "end_percent": 1.0, "vae": ["1", 2]}},
        "8": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "seed": seed, "steps": 22, "cfg": 7.0,
            "sampler_name": "euler", "scheduler": "normal",
            "positive": ["7", 0], "negative": ["7", 1], "latent_image": ["6", 0], "denoise": denoise}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["1", 2]}},
        "10": {"class_type": "SaveImage", "inputs": {"images": ["9", 0], "filename_prefix": prefix}}
    }

def run(denoise, seed, prefix):
    r = post("/prompt", {"prompt": build(denoise, seed, prefix), "client_id": "v2"})
    pid = r.get("prompt_id")
    print("SUBMIT", prefix, "pid", pid, "err", r.get("error"), "node_errors", r.get("node_errors"), flush=True)
    if not pid:
        return None
    for _ in range(300):
        h = get("/history/" + pid)
        if pid in h:
            info = h[pid]
            print("DONE", prefix, json.dumps(info.get("status", {}))[:300], flush=True)
            for k, v in info.get("outputs", {}).items():
                print("OUT", k, json.dumps(v)[:500], flush=True)
            return info
        time.sleep(2)
    print("TIMEOUT", prefix, flush=True)
    return None

if __name__ == "__main__":
    runs = [(0.35, 12345, "wuxia_d35"), (0.45, 12345, "wuxia_d45"), (0.55, 12345, "wuxia_d55")]
    if len(sys.argv) > 1:
        runs = [(float(sys.argv[1]), int(sys.argv[2]), sys.argv[3])]
    for d, s, p in runs:
        run(d, s, p)
