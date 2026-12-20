# Layer split tuning + texture-router validation

> **更正（2026-12-20 晚）**：这里的 ground 分支输入来自
> `inputs/layer_split/raw_bilinear_1024x840.png`，它实际是 `frame_185699993` 的
> ScaleFX HD 帧缩回 176×144 后 bilinear 的结果，不是 native raw。于是本页的
> seam/参数稳定性结论只对“伪 raw”分支成立；已用真实 native 输入重跑，见
> `TRUE_LAYER_SPLIT.md`。router 的正确跨块验证见 `ROUTER_V2_RESULT.md`
> （归一化 Laplacian variance，排除了该数据错误）。

## Parameter stability sweep

All full-context branches: SDXL base + Tile ControlNet, 1024×840, 24 steps,
dpmpp_2m/karras, seed 12345. Same prompts as the previous full-context run.
Ground branch input = `raw_bilinear_1024x840.png`; structure branch input =
`sfx_lanczos_1024x840.png`. Composite uses the same coarse ground mask.

| combo | ground params | structure params | seam mean abs lum | seam p90 |
|---|---|---:|---:|---:|
| raw reference | — | — | 10.20 | 18.53 |
| ScaleFX reference | — | — | 39.94 | 82.00 |
| base g0_s0 | .50 / CN .50 / cfg 8.5 | .30 / .80 / 7.5 | 32.42 | 61.90 |
| g1_s0 | .45 / .45 / 8.0 | .30 / .80 / 7.5 | 32.27 | 62.53 |
| g2_s0 | .48 / .50 / 8.0 | .30 / .80 / 7.5 | 32.40 | 62.08 |
| g3_s0 | .50 / .55 / 8.5 | .30 / .80 / 7.5 | 32.49 | 62.31 |
| g4_s0 | .47 / .60 / 7.5 | .30 / .80 / 7.5 | 32.49 | 63.66 |
| g0_s1 | .50 / .50 / 8.5 | .35 / .75 / 8.0 | 32.00 | 62.28 |

`seam mean abs lum` is the mean absolute luminance difference across the
ground/structure mask boundary; references are evaluated on the same boundary.

Findings:

- All six combinations are visually almost the same. This region is fairly flat
  in parameter space; no combination removed the mask seam.
- All composites have seam contrast ~32 (between raw 10 and ScaleFX 40 on this
  metric); the boundary mismatch is a real issue, not a rare failure.
- **Stable center to keep:** `g2_s0` — ground d=0.48, CN=0.50, cfg=8.0;
  structure d=0.30, CN=0.80, cfg=7.5. No reason to keep sweeping.
- Contact sheet: `results/layer_split_tuning/tuning_contact.png`;
  per-run details: `tuning_result.json`.

## Texture-router statistics

Using the coarse color mask as a proxy label, on 16×16 cells of the 176×144 raw
block (99 cells total): 45 ground-pure (>=90% ground), 15 structure-pure
(<=10% ground), 39 mixed excluded.

| metric | ground mean | structure mean | AUC (ground vs structure) | best pure-cell accuracy |
|---|---:|---:|---:|---:|
| Laplacian variance | 2619.4 | 1893.2 | 0.756 | **93.3%** |
| luminance entropy | 2.508 | 2.847 | 0.732 | 91.7% |
| structure-tensor coherence | 0.154 | 0.352 | 0.665 | 81.7% |
| edge density >12 | 0.419 | 0.436 | 0.674 | 81.7% |
| mean gradient (previous) | 11.47 | 11.91 | 0.597 | 81.7% |

For Laplacian variance (`higher = ground`), a threshold of 2250:
- pure-cell accuracy 93.3% (60 pure cells)
- when applied to all 99 cells (majority label), cell accuracy 85.9%, IoU 0.837
  against the color mask.
- So **Laplacian variance / local entropy do have signal**; simple mean gradient
  does not. Sample is small and the threshold was chosen in-sample — validate on
  other blocks before using it as an automatic production router.

Files: `analyze_texture_router.py`, `results/router_analysis/router_stats.json`,
`router_cells.json`, `entropy_grid.png`, `coherence_grid.png`.

## Decision

- Stop tuning the tile material itself.
- If a cheap automatic router is needed next, start with **Laplacian variance**
  (optionally ensemble with entropy) and validate on held-out blocks.
- The seam metric is not solved: masked composite still has a strong boundary
  contrast. Before any production use, address seam/feather or use full-context
  prompt + mask with better matting.

## Visual seam check (correction)

At the normal 1024×840 view the difference is small, as the user observed.
Magnified 2× crops (`results/seam_inspect/seam_region_*.png`) show the actual
seam is local and mild:

- `seam_region_2.png` (bushes): a soft orange halo bleeds around green leaf edges;
- `seam_region_1.png` (character): slight color smudge near the character/sword
  boundary; a few orange/ground pixels are adjacent to brownish character pixels;
- `seam_region_0.png` (roof): roof/ground boundary remains clean.

The earlier 32-vs-10 seam contrast comparison was therefore overstated: the raw
reference boundary is bilinear-smoothed (low adjacent contrast), ScaleFX is a
hard edge (39.9), and the composite is 32. It measures boundary sharpness
partly, not only artifacts. Treat this as a **minor local halo**, not a blocking
seam; do not spend more time on it unless production use requires pixel-level
edge cleanup.
