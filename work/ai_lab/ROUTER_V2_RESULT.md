# Texture router v2 — contrast-normalized Laplacian variance

## Why v2

Earlier router numbers were computed on the accidentally ScaleFX-downsampled
`raw_block_176x144.png` (see correction in `LAYER_SPLIT_RESULT.md`). The first
held-out test with real variant images also showed that **raw** Laplacian
variance does not generalize well (AUC ~0.62 pooled).

The fix is to divide the cell's Laplacian variance by its luminance variance:

```
lapvar = variance(Laplacian(luminance)) over a 16×16 cell
lumvar = variance(luminance) over the same cell
lap_norm = lapvar / (lumvar + 1e-6)
```

Under a linear brightness/palette scaling both numerator and denominator scale
together, so the ratio is contrast-normalized.

## Evaluation

Data: **23 usable rect variants** with at least 6 pure 16×16 cells and both
classes, from `sword/memory_assets`; **1125 pure cells** total (ground_frac>=.9
or <=.1 under the coarse color mask). Mixed cells excluded. The first palette of
each variant was used.

| metric | AUC (higher=ground) | pooled accuracy | leave-one-block-out threshold accuracy |
|---|---:|---:|---:|
| **lap_norm** | **0.9982** | **99.64%** | **99.64%** |
| raw lapvar | 0.6204 | 86.76% | 85.96% |
| entropy (lower=ground) | 0.2901 | 90.22% | 87.02% |
| coherence (lower=ground) | 0.2717 | 82.4% | 82.4% |
| grad_p75 (lower=ground) | 0.2896 | 92.44% | 92.44% |
| hf_frac | 0.9231 | 90.13% | 90.13% |

`lap_norm` threshold 15.9084. Per-block AUC for lap_norm: min 0.967, median 1.0,
max 1.0. Palette robustness: 9 palette checks (variants with multiple palettes)
all 100%.

On the exact `mb_d61` native block: pure-cell classification 100% (62 pure
cells); when applying 16×16-cell decisions to all pixels, pixel accuracy 82.6%
and IoU 0.759 against the color mask because mixed boundary cells are not
captured by a single 16×16 label. See `router_mask_lapnorm_true_overlay.png`.

## Caveats

- Ground labels are a **color-mask proxy**, not human semantic truth.
- The 23 blocks are variations/slices of the same SWORD town scene, so this
  validates palette/lighting and modest animation robustness, not arbitrary
  games or scene classes (world map, menus, other modes).
- Threshold selection and validation use the same labeled dataset (LOO is by
  block, not by independent art source).
- A 16×16 cell decision leaves mixed boundary cells; production routing needs
  per-pixel or smaller-window refinement, or morphological cleanup.

## Files

- `analyze_router_v2.py`, `results/router_analysis/router_v2_stats.json`,
  `router_v2_cells.json`
- `router_mask_lapnorm_true_overlay.png`, `router_mask_lapnorm_true_176x144.png`
- old/superseded: `analyze_texture_router.py`, `router_stats.json` (invalid
  because it used the wrong block data), `analyze_router_heldout.py` (raw-lapvar
  heldout; partial).

## Next

If we make a production router, use **lap_norm** as the first feature, combine
with entropy only if needed, and validate on independent scene blocks / other
games. Then move from 16×16 tiles to a pixel/4-8px-window decision to fix mixed
boundaries.

## Window-size follow-up (8×8 is the sweet spot)

The same lap_norm rule was re-evaluated on smaller windows over the same block
set (`analyze_router_multiscale.py`, `router_multiscale.json`):

| window | blocks | pure windows | AUC | best accuracy | best threshold |
|---|---:|---:|---:|---:|---:|
| 16×16 | 23 | 1125 | 0.9982 | 99.64% | 15.9084 |
| **8×8** | **30** | **6948** | **0.9622** | **96.14%** | **18.3554** |
| 4×4 | 33 | 30666 | 0.9019 | 90.84% | 16.3196 |

Applied to the exact `mb_d61` block (including mixed boundary windows):

- 16×16: pixel accuracy 82.6%, IoU 0.759
- **8×8: pixel accuracy 90.6%, IoU 0.872**
- 4×4: pixel accuracy 88.9%, IoU 0.857; its worst per-block accuracy drops to
  0.564, so 4×4 is too noisy.

So 8×8 is the better operating point for boundary refinement. It improves the
local mask without collapsing into noisy 4×4 calls. The 8×8 overlay/mask:
`router_mask_lapnorm_8x8_true_overlay.png`,
`router_mask_lapnorm_8x8_true_176x144.png`.
