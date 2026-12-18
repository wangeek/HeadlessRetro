#!/usr/bin/env python3
"""Smoke-test the GPU server's frame-level SAM3-LiteText endpoint from a local client.

    python scripts/test_sam_worker.py [URL] [IMAGE] [PROMPT]

Sends POST /sam3/matte, prints mask scores/bboxes, and writes the best overlay
mask / cutout into work/sam_worker_test/ for inspection.
"""
from __future__ import annotations

import base64
import io
import json
import sys
import time
import urllib.request
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "work" / "sam_worker_test"


def main() -> int:
    url = (sys.argv[1] if len(sys.argv) > 1 else "http://172.17.10.17:8787").rstrip("/")
    image_path = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "preview" / "play" / "hd.png"
    prompt = sys.argv[3] if len(sys.argv) > 3 else "character"
    OUT.mkdir(parents=True, exist_ok=True)

    image_bytes = image_path.read_bytes()
    body = {
        "protocol": 1,
        "image_png": base64.b64encode(image_bytes).decode("ascii"),
        "prompt": prompt,
        "threshold": 0.5,
        "mask_threshold": 0.5,
        "max_masks": 16,
    }
    req = urllib.request.Request(
        url + "/sam3/matte",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        print("HTTP", exc.code, exc.read().decode("utf-8", "replace")[:2000])
        return 2
    wall = time.time() - t0
    print("wall_seconds", round(wall, 2), "status ok", data.get("ok"))
    print("backend", data.get("backend"), "model", data.get("model"), "image", data.get("width"), "x", data.get("height"))
    print("prompt", repr(data.get("prompt")), "n_masks", data.get("n_masks"), "timings_ms", data.get("timings_ms"), "vram_peak_gb", data.get("vram_peak_gb"))
    img = Image.open(image_path).convert("RGB")
    for i, m in enumerate(data.get("masks", [])):
        print(" mask", i, "score", m.get("score"), "bbox", m.get("bbox"), "area", m.get("area"))
        mask_png = base64.b64decode(m["mask_png"])
        mask = Image.open(io.BytesIO(mask_png)).convert("L")
        mask.save(OUT / f"{prompt.replace(' ', '_')}_mask_{i}.png")
        overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
        overlay.paste(img, (0, 0), mask.point(lambda v: 255 if v > 127 else 0))
        overlay.save(OUT / f"{prompt.replace(' ', '_')}_cutout_{i}.png")
        # dim the background and show the selected pixels bright
        dimmed = Image.eval(img, lambda x: int(x * 0.25)).convert("RGBA")
        dimmed.paste(img, (0, 0), mask.point(lambda v: 255 if v > 127 else 0))
        dimmed.save(OUT / f"{prompt.replace(' ', '_')}_vis_{i}.png")
    (OUT / "last_response.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
