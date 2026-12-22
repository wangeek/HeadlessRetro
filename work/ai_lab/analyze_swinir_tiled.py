"""Compare tiled SwinIR-S outputs with the whole-frame SwinIR-S output."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
RES = HERE / "results" / "swinir_probe"
T = RES / "tiled"
STEMS = ["sword_frame_7040", "sword_block_d61_176x144", "cmdj2_state0050", "cmdj2_state0307"]
TAGS = ["t256_o64", "t128_o32", "t64_o16"]
LABELS = {"whole": "SwinIR-S whole frame (tile_size=512 -> direct)",
          "t256_o64": "tiled tile=256 overlap=64",
          "t128_o32": "tiled tile=128 overlap=32",
          "t64_o16": "tiled tile=64 overlap=16"}


def main():
    out = {}
    for stem in STEMS:
        base = np.asarray(Image.open(RES / "outputs" / f"{stem}__swinir_s_x4.png").convert("RGB"))
        rec = {"whole": {"path": f"outputs/{stem}__swinir_s_x4.png"}}
        panels = [("whole", Image.fromarray(base))]

        for tag in TAGS:
            p = T / f"{stem}__swinir_s_x4__{tag}.png"
            im = np.asarray(Image.open(p).convert("RGB"))
            d = np.abs(im.astype(np.int16) - base.astype(np.int16))
            rec[tag] = {
                "path": f"tiled/{p.name}",
                "elapsed_s": json.loads((T / "tiled_probe.json").read_text(encoding="utf-8"))["results"][stem][tag]["elapsed_s"],
                "mean_abs_per_channel": round(float(d.mean()), 4),
                "max": int(d.max()),
                "frac_maxgt8": round(float((d.max(axis=2) > 8).mean()), 4),
                "frac_maxgt16": round(float((d.max(axis=2) > 16).mean()), 4),
                "equal": bool(np.array_equal(im, base)),
            }
            panels.append((tag, Image.fromarray(im)))

        # 2x2 sheet: whole | t256 / t128 | t64
        w, h = base.shape[1], base.shape[0]
        sw, sh = 640, round(640 * h / w)
        sheet = Image.new("RGB", (sw * 2, (sh + 20) * 2), (16, 16, 16))
        for i, (tag, im) in enumerate(panels):
            small = im.resize((sw, sh), Image.Resampling.LANCZOS)
            x, y = (i % 2) * sw, (i // 2) * (sh + 20)
            sheet.paste(small, (x, y + 20))
            ImageDraw.Draw(sheet).text((x + 4, y + 3), LABELS[tag], fill=(255, 255, 255))
        sheet.save(RES / f"compare_tiled_{stem}.png")
        # amplified abs-diff map vs whole (64/16 the strongest), just for seam check
        diff_vis = None
        if "t64_o16" in rec:
            a = np.asarray(Image.open(T / f"{stem}__swinir_s_x4__t64_o16.png").convert("RGB")).astype(np.int16)
            d = np.abs(a - base.astype(np.int16)).max(axis=2).astype(np.float32)
            vis = np.clip(d * 16.0, 0, 255).astype(np.uint8)
            diff_vis = Image.fromarray(vis).resize((w, h), Image.Resampling.NEAREST)
            diff_vis.save(RES / f"diff_t64_vs_whole_{stem}.png")
        out[stem] = rec
    (T / "tiled_analysis.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2)[:4500])


if __name__ == "__main__":
    main()
