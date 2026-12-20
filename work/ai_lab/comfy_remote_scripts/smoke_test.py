import json, time, urllib.request

BASE = "http://127.0.0.1:8188"

def post(path, data):
    req = urllib.request.Request(BASE + path, data=json.dumps(data).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=30).read())

def get(path):
    return json.loads(urllib.request.urlopen(BASE + path, timeout=30).read())

prompt = {
    "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "sd_xl_base_1.0.safetensors"}},
    "2": {"class_type": "ControlNetLoader", "inputs": {"control_net_name": "controlnet-tile-sdxl.safetensors"}},
    "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "clean hand-painted ancient Chinese stone archway, grey roof tiles, dirt ground, highly detailed", "clip": ["1", 1]}},
    "4": {"class_type": "CLIPTextEncode", "inputs": {"text": "blurry, low quality, noisy", "clip": ["1", 1]}},
    "5": {"class_type": "LoadImage", "inputs": {"image": "raw.png"}},
    "6": {"class_type": "ControlNetApplyAdvanced", "inputs": {"positive": ["3", 0], "negative": ["4", 0], "control_net": ["2", 0], "image": ["5", 0], "strength": 0.8, "start_percent": 0.0, "end_percent": 1.0, "vae": ["1", 2]}},
    "7": {"class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 512, "batch_size": 1}},
    "8": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "seed": 12345, "steps": 6, "cfg": 7.0, "sampler_name": "euler", "scheduler": "normal", "positive": ["6", 0], "negative": ["6", 1], "latent_image": ["7", 0], "denoise": 0.4}},
    "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["1", 2]}},
    "10": {"class_type": "SaveImage", "inputs": {"images": ["9", 0], "filename_prefix": "smoke_sdxl_tile"}}
}
r = post("/prompt", {"prompt": prompt, "client_id": "env-smoke"})
pid = r.get("prompt_id")
print("prompt_id", pid, "error", r.get("error"), "node_errors", r.get("node_errors"))
for _ in range(240):
    h = get("/history/" + pid)
    if pid in h:
        print(json.dumps(h[pid], indent=2)[:3000])
        break
    time.sleep(2)
else:
    print("TIMEOUT")
