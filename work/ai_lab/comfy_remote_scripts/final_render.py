import json, time, urllib.request
BASE = "http://127.0.0.1:8188"
def post(path, data):
    req = urllib.request.Request(BASE + path, data=json.dumps(data).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=30).read())
def get(path):
    return json.loads(urllib.request.urlopen(BASE + path, timeout=30).read())

POS = "masterpiece, best quality, ultra detailed, ancient Chinese wuxia game scene, white marble stone archway with carved ornaments and weathered texture, traditional grey ceramic roof tiles with moss and subtle highlights, a lone swordsman seen from behind wearing white robes and blue boots, black hair, sword strapped on back, reddish brown dirt ground with fine gravel and small pebbles, green bushes, hand-painted 2D RPG art style, cinematic lighting, crisp edges, detailed materials"
NEG = "worm-like swirls, melting, lava texture, plastic, smooth clay, blurry, low quality, jpeg artifacts, watermark, text, oversaturated, deformed, extra limbs"

prompt = {
    "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "sd_xl_base_1.0.safetensors"}},
    "2": {"class_type": "ControlNetLoader", "inputs": {"control_net_name": "controlnet-tile-sdxl.safetensors"}},
    "3": {"class_type": "CLIPTextEncode", "inputs": {"text": POS, "clip": ["1", 1]}},
    "4": {"class_type": "CLIPTextEncode", "inputs": {"text": NEG, "clip": ["1", 1]}},
    "5": {"class_type": "LoadImage", "inputs": {"image": "wuxia_zoned.png"}},
    "6": {"class_type": "VAEEncode", "inputs": {"pixels": ["5", 0], "vae": ["1", 2]}},
    "7": {"class_type": "ControlNetApplyAdvanced", "inputs": {
        "positive": ["3", 0], "negative": ["4", 0], "control_net": ["2", 0],
        "image": ["5", 0], "strength": 0.45, "start_percent": 0.0, "end_percent": 1.0, "vae": ["1", 2]}},
    "8": {"class_type": "KSampler", "inputs": {
        "model": ["1", 0], "seed": 12345, "steps": 26, "cfg": 7.5,
        "sampler_name": "dpmpp_2m", "scheduler": "karras",
        "positive": ["7", 0], "negative": ["7", 1], "latent_image": ["6", 0], "denoise": 0.60}},
    "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["1", 2]}},
    "11": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": "RealESRGAN_x4plus_anime_6B.pth"}},
    "12": {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["11", 0], "image": ["9", 0]}},
    "13": {"class_type": "ImageScale", "inputs": {"image": ["12", 0], "upscale_method": "bicubic", "width": 1920, "height": 1952, "crop": "disabled"}},
    "10": {"class_type": "SaveImage", "inputs": {"images": ["13", 0], "filename_prefix": "wuxia_final_hd"}}
}
r = post("/prompt", {"prompt": prompt, "client_id": "final"})
pid = r.get("prompt_id"); print("pid", pid, "err", r.get("error"), "node_errors", r.get("node_errors"), flush=True)
for _ in range(300):
    h = get("/history/" + pid)
    if pid in h:
        info = h[pid]; print("status", info.get("status", {}).get("status_str"), flush=True)
        for k,v in info.get("outputs", {}).items(): print("OUT", json.dumps(v)[:400], flush=True)
        break
    time.sleep(2)
else: print("TIMEOUT", flush=True)
