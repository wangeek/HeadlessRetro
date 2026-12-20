# Corrected true-native layer-split run (mb_d61f4daa2f53)

## Correction

The previous `layer_split` experiment's "raw" input was accidentally created by
downscaling the 9× composed `frame_185699993` (so it was ScaleFX-smoothed), and
that frame's visible rect block was `mb_139672c4e4b8`, not `mb_d61...`.
See the correction note in `LAYER_SPLIT_RESULT.md`.

This corrected run uses the actual `native_rgba` of the most frequent variant
`mb_d61f4daa2f53` (palette `pal_04d54d919768`), 176×144, and its own
`hd9` ScaleFX block. Transparent block-mask holes (12 px) are filled from
neighbouring native pixels only for constructing the inputs.

## Inputs

- `inputs/layer_split_true/raw_block_176x144.png` — true native block
- `inputs/layer_split_true/sfx_block_1584x1296.png` — its hd9 block
- `inputs/layer_split_true/raw_bilinear_1024x840.png`
- `inputs/layer_split_true/sfx_lanczos_1024x840.png`
- `ground_mask_176x144.png` — color-threshold mask after 3×3 closing, 70.4% ground
- layer inputs use 8px context ring + mid-gray (128) outside

## Run

- ground branch: `true_ground_layer_1024x840.png`, SDXL+Tile, d=.48, CN=.50, cfg=8.0
- structure branch: `true_structure_layer_1024x840.png`, d=.30, CN=.80, cfg=7.5
- 24 steps, dpmpp_2m/karras, seed 12345
- both succeeded at 28.3 s; outputs at `results/layer_split_true/`

Composite with the original binary mask and 1px feather:
`results/layer_split_true/composite_true_binary.png`,
`composite_true_feather.png`, comparison `true_layer_split_comparison.png`.

Seam mean abs luminance on the same mask boundary: true raw 11.12, true SFX 40.27,
true composite 38.59. As with the earlier run, this metric mostly reflects edge
sharpness; visually the normal full view is close and the composite has a mild
local halo at some mask boundaries, not a conspicuous line.

## Observation

The corrected ground branch produces small pebble/grain texture (loses the
ScaleFX worm), and the structure branch keeps the archway/character shape with
ScaleFX-derived crispness. The composite is acceptable as a first proof but is
not a hand-painted-quality final asset; the ground texture is still somewhat
uniform. No more tile-material tuning is planned.
