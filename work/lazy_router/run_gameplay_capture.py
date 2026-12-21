"""Run the v3 lazy router over the CMDJ2 gameplay capture (visual play session).

Input: work/cmdj2/gameplay_capture/hrc_frames.bin (HRC_FRAME_BINLOG, 150 ms).
Output: out/cmdj2_gameplay/epochs.json and (for routed epochs) render sheets.

No colour proxy is used here - the gameplay screens have no reliable colour
label, so only label-free policy numbers (eta, class ratio, texture fraction,
gate counts) are reported.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from lr import backends as B
from lr import epochs as E
from lr.policy import build_policy
from lr.sources import read_binlog

ROOT = HERE.parents[1]
CAP = ROOT / "work/cmdj2/gameplay_capture/hrc_frames.bin"
OUT = HERE / "out/cmdj2_gameplay"
SCALE = 4
SIGMA = 1.0


def best_crop(mask, size=(120, 70)):
    h, w = mask.shape
    ch, cw = min(size[1], h), min(size[0], w)
    best, arg = -1, (0, 0)
    for y in range(0, h - ch + 1, 8):
        for x in range(0, w - cw + 1, 8):
            s = float(mask[y:y + ch, x:x + cw].mean())
            if s > best:
                best, arg = s, (y, x)
    return arg[0], arg[1], ch, cw, best


def render_epoch(tag, native, pol):
    out = OUT
    sfx = B.structure_backend(native, SCALE)
    tex = B.texture_backend(native, pol.mask, SCALE, sigma=SIGMA)
    dual, alpha = B.composite(sfx, tex, pol.mask, SCALE)
    metrics = {
        "tex_frac": round(float(pol.mask.mean()), 4),
        "edge_density_dual": round(B.edge_density(dual, alpha), 4),
        "edge_density_structure_same_region": round(B.edge_density(sfx, alpha), 4),
        "color_drift_dual": round(B.color_drift(dual, native, pol.mask, SCALE), 3),
        "structure_fidelity_maxdiff": round(B.structure_fidelity(dual, sfx, alpha), 3),
    }
    Image.fromarray(dual).save(out / f"{tag}_dual.png")
    Image.fromarray(sfx).save(out / f"{tag}_structure.png")
    Image.fromarray((pol.mask * 255).astype(np.uint8)).save(out / f"{tag}_mask.png")
    Image.fromarray(native).resize((native.shape[1] * SCALE, native.shape[0] * SCALE),
                                   Image.Resampling.NEAREST).save(out / f"{tag}_native4x.png")
    # 3-panel sheet: native4x | structure | dual, using the most textured crop
    crop = best_crop(pol.mask)
    y, x, ch, cw, cov = crop
    panels = []
    for img, label in ((B.upscale(native, SCALE, Image.Resampling.NEAREST), "native (nearest)"),
                       (sfx, "structure only (ScaleFX)"), (dual, "routed dual backend")):
        t = Image.fromarray(img[y * SCALE:(y + ch) * SCALE, x * SCALE:(x + cw) * SCALE])
        c = Image.new("RGB", (t.width, t.height + 16), (16, 16, 16))
        c.paste(t, (0, 16))
        from PIL import ImageDraw
        ImageDraw.Draw(c).text((4, 2), label, fill=(255, 255, 255))
        panels.append(c)
    W = sum(p.width for p in panels) + 16
    s = Image.new("RGB", (W, panels[0].height), (16, 16, 16))
    xo = 0
    for p in panels:
        s.paste(p, (xo, 0))
        xo += p.width + 8
    s.save(out / f"{tag}_sheet.png")
    # tinted policy overlay
    base = Image.fromarray(native).resize((native.shape[1] * SCALE, native.shape[0] * SCALE),
                                           Image.Resampling.NEAREST).convert("RGBA")
    m = Image.fromarray((pol.mask * 255).astype(np.uint8)).resize(base.size, Image.Resampling.NEAREST)
    tint = Image.new("RGBA", base.size, (0, 200, 80, 90))
    Image.composite(tint, base, m.point(lambda v: v // 2)).convert("RGB").save(out / f"{tag}_overlay.png")
    metrics["crop"] = {"y": int(y), "x": int(x), "h": int(ch), "w": int(cw),
                       "texture_coverage": round(cov, 3)}
    return metrics


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    frames = read_binlog(CAP)
    eps = E.segment(frames)
    print(f"frames {len(frames)} epochs {len(eps)}")
    records = []
    for k, ep in enumerate(eps):
        t0 = time.time()
        pol = build_policy([f.rgb for f in ep])
        rec = {"epoch": k, "frames": len(ep), "ms_first": ep[0].ms, "ms_last": ep[-1].ms,
               "native": list(ep[0].rgb.shape[:2]), "policy": pol.to_json()}
        if pol.mode == "route":
            rec["render"] = render_epoch(f"epoch{k}", ep[-1].rgb, pol)
        records.append(rec)
        print(f"epoch {k:2d} n={len(ep):2d} {ep[0].ms:5d}-{ep[-1].ms:5d}ms "
              f"mode={pol.mode:8s} eta={pol.eta:.3f} ratio={pol.class_ratio:.2f} "
              f"tex={pol.tex_frac:.3f} thr={pol.threshold:.2f} valid={pol.n_valid} "
              f"guard={pol.n_guarded} ({time.time()-t0:.1f}s) {pol.reason}", flush=True)
    (OUT / "epochs.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    routed = [r["epoch"] for r in records if r["policy"]["mode"] == "route"]
    print("routed epochs:", routed)


if __name__ == "__main__":
    main()
