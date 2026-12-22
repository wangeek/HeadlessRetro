"""v3.1 route on the new block AI-HD8 pipeline (route texture tiles -> AI8).

For the 11 v3.1 route states (the only states whose route mode is "route"):
  structure tiles (route=0)  -> deterministic ScaleFX 9x -> Lanczos 8x
  texture tiles   (route=1)  -> block-plan AI8 composition (SFX2->SwinIR x4)
  route mask = 25x40 uint8 from work/.../route_table/epochs/*.u8.z
  mix at 8x: each 8x8 native tile is 64x64 pixels in the 2560x1600 state.
No new AI jobs: the route texture branch reuses the all-state AI8 cache.
"""
from __future__ import annotations

import json
import sys
import time
import zlib
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from lr import backends as B          # noqa: E402
from run_plane_diff import read_snapshots  # noqa: E402

BLK = ROOT / "work/cmdj2/planar_block_assets"
ALL = BLK / "hd_ai8_all"
RT = BLK / "route_table"
OUT = ALL / "route_ai8"
OUT.mkdir(parents=True, exist_ok=True)


def main():
    states = [json.loads(l) for l in (RT / "states.jsonl").open(encoding="utf-8")]
    route_states = [r["state_index"] for r in states if r["mode"] == "route"]
    snaps = read_snapshots(ROOT / "work/cmdj2/plane_capture/hrc_planes.bin")
    rows = []
    for si in route_states:
        t0 = time.time()
        st = states[si]
        native = snaps[si]["rgb"]
        ai = np.asarray(Image.open(ALL / "states" / f"state_{si:04d}_ai8.png").convert("RGB"))
        sfx = B.structure_backend(native, 8)
        mask = np.frombuffer(zlib.decompress((RT / st["route_grid_file"]).read_bytes()), dtype=np.uint8).reshape(25, 40) > 0
        big = np.repeat(np.repeat(mask, 64, 0), 64, 1)
        mixed = np.where(big[..., None], ai, sfx)
        p = OUT / f"state_{si:04d}_route_ai8.png"
        Image.fromarray(mixed).save(p, compress_level=6)

        # metric helpers (gradient)
        def grad_stats(a):
            x = a.astype(np.float32)
            l = 0.2126 * x[..., 0] + 0.7152 * x[..., 1] + 0.0722 * x[..., 2]
            gy, gx = np.gradient(l)
            g = np.hypot(gx, gy)
            return round(float(g.mean()), 3), round(float((g > 12).mean()), 4)

        d_ai = np.abs(mixed.astype(np.int16) - ai.astype(np.int16))
        d_sfx = np.abs(mixed.astype(np.int16) - sfx.astype(np.int16))
        row = {
            "state_index": si, "epoch_index": st["epoch_index"],
            "route_tiles": int(mask.sum()), "route_fraction": round(float(mask.mean()), 4),
            "route_mask_file": st["route_grid_file"],
            "route_file": p.name,
            "mean_abs_vs_uniform_ai8": round(float(d_ai.mean()), 3),
            "frac_pixels_diff_gt8_vs_ai8": round(float((d_ai.max(axis=2) > 8).mean()), 4),
            "mean_abs_vs_structure8": round(float(d_sfx.mean()), 3),
            "grad_ai8": grad_stats(ai), "grad_structure8": grad_stats(sfx), "grad_routed_ai8": grad_stats(mixed),
            "compose_ms": round((time.time() - t0) * 1000, 1),
        }
        rows.append(row)
        print(si, row["route_tiles"], row["route_fraction"], "grad", row["grad_ai8"], row["grad_routed_ai8"]
              , "vs_ai mean", row["mean_abs_vs_uniform_ai8"], flush=True)

    with (OUT / "route_ai8_index.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")

    summary = {"route_states": route_states, "count": len(route_states),
               "definition": "route=1 texture tiles -> block-plan AI8 composition; route=0 structure tiles -> ScaleFX9->Lanczos8",
               "route_fractions": sorted({r["route_fraction"] for r in rows}),
               "uniform_ai8_states": 308 - len(route_states)}
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2)[:2000])

    # preview sheet for state0307 and state0284: native nearest / structure8 / uniform ai8 / routed ai8
    for si in (284, 307):
        native = snaps[si]["rgb"]
        ai = Image.open(ALL / "states" / f"state_{si:04d}_ai8.png").convert("RGB")
        sfx = Image.fromarray(B.structure_backend(native, 8))
        routed = Image.open(OUT / f"state_{si:04d}_route_ai8.png").convert("RGB")
        nat8 = Image.fromarray(native).resize((2560, 1600), Image.Resampling.NEAREST)
        panels = [("native nearest8", nat8), ("structure-only SFX8", sfx),
                  ("uniform AI8 (block cache)", ai), ("v3.1 routed: texture->AI8 / structure->SFX8", routed)]
        sheet = Image.new("RGB", (1280, 840), (16, 16, 16))
        for i, (label, im) in enumerate(panels):
            th = im.resize((640, 400), Image.Resampling.LANCZOS)
            x = (i % 2) * 640; y = (i // 2) * 420
            sheet.paste(th, (x, y + 20)); ImageDraw.Draw(sheet).text((x + 4, y + 3), label, fill=(255, 255, 255))
        sheet.save(OUT / f"compare_route_ai8_state_{si:04d}.png")


if __name__ == "__main__":
    main()
