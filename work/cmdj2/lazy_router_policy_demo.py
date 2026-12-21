"""Offline demonstration of a lazy CMDJ2 routing policy from HRC_FRAME_BINLOG.

1. Show the current native frame via nearest (the "nearest first" output).
2. In the background, collect several frames of the same stable screen.
3. For each 16x16 tile measure lap_norm = Var(Laplacian(luma)) / Var(luma).
4. When at least two same-screen frames are available, take the temporal median
   grid and calibrate one threshold as the median of that grid (no labels!).
5. Export the resulting tile policy for the stable screen.

The color ground proxy is used only for off-line evaluation, never by the policy.
"""
from __future__ import annotations

import json
import math
import struct
from pathlib import Path

import numpy as np
from PIL import Image

CAP = Path(__file__).resolve().parent / "lazy_capture"
BIN = CAP / "hrc_frames.bin"
OUT = CAP


def decode():
    b = BIN.read_bytes(); i = 0; frames = []
    while i < len(b):
        ic, w, h, n = struct.unpack_from("<QIII", b, i); i += 20
        a = np.frombuffer(b, dtype=np.uint8, count=n, offset=i).reshape(h, w, 4)[::2, ::2, :3]
        i += n
        frames.append((round(ic / 30000), a.copy()))
    return frames


def lap_norm_grid(rgb, ws=16):
    a = rgb.astype(np.float64)
    lum = 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]
    gy, gx = np.gradient(lum)
    lap = np.zeros_like(lum)
    lap[1:-1, 1:-1] = (lum[1:-1, 2:] + lum[1:-1, :-2] + lum[2:, 1:-1] + lum[:-2, 1:-1]
                       - 4 * lum[1:-1, 1:-1])
    g = []
    for y in range(0, lum.shape[0] - ws + 1, ws):
        for x in range(0, lum.shape[1] - ws + 1, ws):
            g.append(float(lap[y:y + ws, x:x + ws].var() / (lum[y:y + ws, x:x + ws].var() + 1e-6)))
    return np.asarray(g).reshape(lum.shape[0] // ws, lum.shape[1] // ws, 1)


def main():
    frames = decode()
    prev = None
    scene_epoch = -1
    buf = []
    history = []
    for ms, rgb in frames:
        change = 0.0 if prev is None else float(np.abs(rgb.astype(np.int16) - prev.astype(np.int16)).mean())
        if prev is None or change > 12.0:
            scene_epoch += 1
            buf = []
        prev = rgb
        buf.append(lap_norm_grid(rgb))
        ready = len(buf) >= 2
        entry = {"ms": ms, "scene_epoch": scene_epoch, "changed_from_prev": round(change, 2),
                 "policy_ready": ready, "frames_in_scene": len(buf)}
        if ready:
            med = np.median(np.stack(buf), axis=0)[:, :, 0]
            threshold = float(np.median(med))
            pred = med > threshold
            entry.update({"threshold": round(threshold, 4), "ground_fraction": round(float(pred.mean()), 3)})
            if ms == 3090:
                # Offline evaluation only: crude warm-brown proxy.

                r, g, b = rgb[..., 0].astype(int), rgb[..., 1].astype(int), rgb[..., 2].astype(int)
                proxy = (r > g) & (g > b) & (r > 70) & (g > 50) & (r - b > 20)
                truth = np.array([[proxy[y:y + 16, x:x + 16].mean() >= .5
                                   for x in range(0, 320, 16)] for y in range(0, 192, 16)])
                entry["proxy_accuracy"] = round(float((pred == truth).mean()), 3)
                # export nearest-first display, policy mask and overlay
                Image.fromarray(rgb).save(OUT / "lazy_nearest_3090.png")
                pred_full = np.repeat(np.repeat(pred, 16, 0), 16, 1)
                pred_full = np.pad(pred_full, ((0, 8), (0, 0)), mode="edge")
                Image.fromarray((pred_full * 255).astype("uint8")).save(OUT / "lazy_router_mask_3090.png")
                base = Image.fromarray(rgb).resize((960, 600), Image.Resampling.NEAREST).convert("RGBA")
                pm = Image.fromarray((pred_full * 255).astype("uint8")).resize((960, 600), Image.Resampling.NEAREST)
                tx = Image.new("RGBA", base.size, (0, 200, 80, 80))
                base = Image.composite(tx, base, pm.point(lambda v: v // 2))
                base.convert("RGB").save(OUT / "lazy_router_overlay_3090.png")
        history.append(entry)
    (OUT / "lazy_policy_history.json").write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps([x for x in history if x["policy_ready"]][:8], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
