"""Stability sweep for coarse-mask branch composites; measures seam contrast."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_ground_probe as gp
import run_ground_sweep3 as s3
import run_layer_split as ls

OUT = HERE / "results" / "layer_split_tuning"
OUT.mkdir(parents=True, exist_ok=True)
FC = HERE / "results" / "layer_split_fullcontext"

# (tag, input, d, cn, cfg)
GROUND_RUNS = [
    ("g_d45_c45_cfg80", "raw_bilinear_1024x840.png", 0.45, 0.45, 8.0),
    ("g_d48_c50_cfg80", "raw_bilinear_1024x840.png", 0.48, 0.50, 8.0),
    ("g_d50_c55_cfg85", "raw_bilinear_1024x840.png", 0.50, 0.55, 8.5),
    ("g_d47_c60_cfg75", "raw_bilinear_1024x840.png", 0.47, 0.60, 7.5),
]
STRUCT_RUNS = [
    ("s_d35_c75_cfg80", "sfx_lanczos_1024x840.png", 0.35, 0.75, 8.0),
]


def seam_metrics(arr: np.ndarray, mask: np.ndarray):
    r, g, b = arr[..., 0].astype(np.float32), arr[..., 1].astype(np.float32), arr[..., 2].astype(np.float32)
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    dh = np.abs(lum[:, 1:] - lum[:, :-1])
    mh = mask[:, 1:] != mask[:, :-1]
    dv = np.abs(lum[1:, :] - lum[:-1, :])
    mv = mask[1:, :] != mask[:-1, :]
    vals = np.concatenate([dh[mh], dv[mv]])
    return {
        "boundary_pairs": int(vals.size),
        "seam_mean_abs_luminance": round(float(vals.mean()), 2),
        "seam_p90_abs_luminance": round(float(np.percentile(vals, 90)), 2),
        "seam_frac_gt30": round(float((vals > 30).mean()), 4),
    }


def main():
    gp.OUT = OUT
    gp.POS, gp.NEG = s3.POS3, s3.NEG3
    new_ground = {}
    for tag, input_image, d, cn, cfg in GROUND_RUNS:
        gp.DENOISE, gp.CN_STRENGTH, gp.CFG = d, cn, cfg
        r = gp.run_one(tag, input_image, "tune_" + tag)
        r.update({"input": input_image, "denoise": d, "cn_strength": cn, "cfg": cfg})
        new_ground[tag] = r

    gp.POS, gp.NEG = ls.STRUCT_POS, ls.STRUCT_NEG
    new_struct = {}
    for tag, input_image, d, cn, cfg in STRUCT_RUNS:
        gp.DENOISE, gp.CN_STRENGTH, gp.CFG = d, cn, cfg
        r = gp.run_one(tag, input_image, "tune_" + tag)
        r.update({"input": input_image, "denoise": d, "cn_strength": cn, "cfg": cfg})
        new_struct[tag] = r

    mask_img = Image.open(HERE / "inputs/layer_split/ground_mask_176x144.png").convert("L").resize(
        (1024, 840), Image.Resampling.NEAREST)
    mask = np.array(mask_img) > 127

    # Reusable branches from the previous full-context run
    g0 = FC / "fullctx_ground_00001_.png"
    s0 = FC / "fullctx_structure_00001_.png"

    gfiles = {tag: OUT / r["outputs"][0]["filename"] for tag, r in new_ground.items()}
    sfiles = {tag: OUT / r["outputs"][0]["filename"] for tag, r in new_struct.items()}
    gfiles["g0_d50_c50_cfg85"] = g0
    sfiles["s0_d30_c80_cfg75"] = s0

    combos = [
        ("base_g0_s0", "g0_d50_c50_cfg85", "s0_d30_c80_cfg75"),
        ("g1_s0", "g_d45_c45_cfg80", "s0_d30_c80_cfg75"),
        ("g2_s0", "g_d48_c50_cfg80", "s0_d30_c80_cfg75"),
        ("g3_s0", "g_d50_c55_cfg85", "s0_d30_c80_cfg75"),
        ("g4_s0", "g_d47_c60_cfg75", "s0_d30_c80_cfg75"),
        ("g0_s1", "g0_d50_c50_cfg85", "s_d35_c75_cfg80"),
    ]
    results = {}
    for name, gt, st in combos:
        garr = np.array(Image.open(gfiles[gt]).convert("RGB")).astype(np.float32)
        sarr = np.array(Image.open(sfiles[st]).convert("RGB")).astype(np.float32)
        comp = (garr * mask[..., None] + sarr * (~mask)[..., None]).astype(np.uint8)
        cp = OUT / f"composite_{name}.png"
        Image.fromarray(comp).save(cp)
        mf = np.array(mask_img.filter(ImageFilter.GaussianBlur(1.0))).astype(np.float32) / 255.0
        fp = OUT / f"composite_{name}_feather.png"
        Image.fromarray((garr * mf[..., None] + sarr * (1 - mf[..., None])).astype(np.uint8)).save(fp)
        results[name] = {"ground": gt, "structure": st, "composite": cp.name,
                         "seam": seam_metrics(comp, mask)}

    # reference seam scores on the two unmodified inputs
    raw = np.array(Image.open(HERE / "inputs/layer_split/raw_bilinear_1024x840.png").convert("RGB")).astype(np.uint8)
    sfx = np.array(Image.open(HERE / "inputs/layer_split/sfx_lanczos_1024x840.png").convert("RGB")).astype(np.uint8)
    ref = {"raw": seam_metrics(raw, mask), "sfx": seam_metrics(sfx, mask)}
    out = {"jobs": {"ground": new_ground, "structure": new_struct}, "combos": results, "references": ref}
    (OUT / "tuning_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"references": ref, "combos": {k: v["seam"] for k, v in results.items()}},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
