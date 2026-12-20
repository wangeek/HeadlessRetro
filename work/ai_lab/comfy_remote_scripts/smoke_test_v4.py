import json, time, urllib.request, sys

BASE = "http://127.0.0.1:8188"

def post(path, data):
    req = urllib.request.Request(BASE + path, data=json.dumps(data).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=30).read())

def get(path):
    return json.loads(urllib.request.urlopen(BASE + path, timeout=30).read())

POS = "masterpiece, best quality, ultra detailed, ancient Chinese wuxia game scene, white marble stone archway with carved ornaments and weathered texture, traditional grey ceramic roof tiles with moss and subtle highlights, a lone swordsman seen from behind wearing white robes and blue boots, black hair, sword strapped on back, reddish brown dirt ground with fine gravel and small pebbles, green bushes, hand-painted 2D RPG art style, cinematic lighting, crisp edges, detailed materials"
NEG = "worm-like swirls, melting, lava texture, plastic, smooth clay, blurry, low quality, jpeg artifacts, watermark, text, oversaturated, deformed, extra limbs"

def build(denoise, cn_strength, seed, prefix):
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "sd_xl_base_1.0.safetensors"}},
        "2": {"class_type": "ControlNetLoader", "inputs": {"control_net_name": "controlnet-tile-sdxl.safetensors"}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": POS, "clip": ["1", 1]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"text": NEG, "clip": ["1", 1]}},
        "5": {"class_type": "LoadImage", "inputs": {"image": "wuxia_ground_clean.png"}},
        "6": {"class_type": "VAEEncode", "inputs": {"pixels": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "ControlNetApplyAdvanced", "inputs": {
            "positive": ["3", 0], "negative": ["4", 0], "control_net": ["2", 0],
            "image": ["5", 0], "strength": cn_strength, "start_percent": 0.0, "end_percent": 1.0, "vae": ["1", 2]}},
        "8": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "seed": seed, "steps": 26, "cfg": 7.5,
            "sampler_name": "dpmpp_2m", "scheduler": "karras",
            "positive": ["7", 0], "negative": ["7", 1], "latent_image": ["6", 0], "denoise": denoise}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["1", 2]}},
        "10": {"class_type": "SaveImage", "inputs": {"images": ["9", 0], "filename_prefix": prefix}}
    }

def run(denoise, cn_strength, seed, prefix):
    r = post("/prompt", {"prompt": build(denoise, cn_strength, seed, prefix), "client_id": "v3"})
    pid = r.get("prompt_id")
    print("SUBMIT", prefix, "pid", pid, "err", r.get("error"), "node_errors", r.get("node_errors"), flush=True)
    if not pid:
        return
    for _ in range(300):
        h = get("/history/" + pid)
        if pid in h:
            info = h[pid]
            print("DONE", prefix, info.get("status", {}).get("status_str"), flush=True)
            for k, v in info.get("outputs", {}).items():
                print("OUT", json.dumps(v)[:300], flush=True)
            return
        time.sleep(2)
    print("TIMEOUT", prefix, flush=True)

if __name__ == "__main__":
    runs = [
        (0.55, 0.50, 12345, "wuxia_d55_c50"),
        (0.65, 0.50, 12345, "wuxia_d65_c50"),
        (0.60, 0.35, 12345, "wuxia_d60_c35"),
    ]
    if len(sys.argv) > 1:
        runs = [(float(sys.argv[1]), float(sys.argv[2]), int(sys.argv[3]), sys.argv[4])]
    for d,c,s,p in runs:
        run(d,c,s,p)
