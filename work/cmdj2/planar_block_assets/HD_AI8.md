# CMDJ2 block AI-HD8: tile → ScaleFX 2× → SwinIR-S 4× → cached compose

Built from the CMDJ2 planar block plan (8×8 tile → connected-changed-component
blocks) for the 11 v3.1 route states.  This is the corrected **no-downsample**
AI chain at block/tile granularity:

```
native block (palette-index -> state-palette RGB)
  -> deterministic ScaleFX 9x -> Lanczos 2x        (640x384 max)
  -> ComfyUI SwinIR-S x4 lightweight (img64, tile_size=640)  -> final 8x asset
  -> cache by (pipeline, variant_id, palette_id)
  -> owner-map compose: 8x8 slot -> block occurrence -> sub-tile in cached asset
  -> 2560x1600 state HD frame (no downsampling after AI)
```

Script: `work/lazy_router/build_block_ai_hd.py`.
Verifier: `work/lazy_router/verify_block_ai_hd.py`.
Generated files under `work/cmdj2/planar_block_assets/hd_ai8/`.

## Assets and cache

| | value |
|---|---:|
| route states | 11 (`282–287`, `303–307`) |
| state-event block requests | 62 |
| unique `(variant_id, palette_id)` assets | **56** |
| cache hits from earlier states | **6** (state 305 reuses six state-304 assets, same palette) |
| new ComfyUI/SwinIR jobs | 56 |
| assets pixels / PNG bytes | 97,484,800 px / 78,988,350 B (75.3 MiB) |
| generation wall time | 96.0 s (sum 62.55 s ComfyUI + 10.42 s SFX2) |
| assets from disk cache on rerun | **56 / 56**, 0 ComfyUI jobs, 8.9 s total (includes recompose) |
| per-state compose | ~0.74–0.93 s (CPU copying from decoded cached assets) |

Key = `sha256(spec|variant_id|palette_id)[:24]`, where spec =
`sfx9_to_lanczos2_then_swinir_s_x4_lightweight_img64`.
`summary.json` is the second (cache-only) run; `generation_summary.json` is the
first generating run; `asset_index_initial.jsonl` vs `asset_index.jsonl`
shows the transition from generated to used-from-disk-cache; `state_index_initial.jsonl`
and `state_index.jsonl` have identical state hashes.

Files:
* `assets/*.png` — 56 final 8× block assets, e.g. 2560×1536 for 320×192 block,
  2560×320 for 320×40, 64×64 for 8×8; all RGB.
* `asset_index.jsonl` — per base asset: `cache_key`, `variant_id`, `palette_id`,
  native/sfx2/asset dimensions, sha/bytes, `sfx2_seconds`, `comfy_prompt_id`,
  `comfy_elapsed_s`, `used_from_disk_cache`.
* `states/state_NNNN_hd8.png` — 11 composed 8× state frames (2560×1600, 11 files).
* `state_index.jsonl` — per state: palette, event count, first-used assets,
  cache hits from earlier states, file sha, compose ms.
* `verification.json` — 56 assets + 11 states checked, 0 errors; every state
  recomposed from assets + owner map equals the saved state; state hashes
  unchanged after the disk-cache rerun.
* `compare_block_ai8_vs_fullframe_state0307.png` — side-by-side full-frame
  SFX2→SwinIR 8× reference vs block-composed state307 (plus numeric diff below).
* `states/state_0307_hd8.png` — sample final asset-composed frame.

## Sanity / boundary effect

Same state 307 against the full-frame SFX2→SwinIR-S x4 output (previous
`work/ai_lab/results/swinir_probe/after_scalefx2/`):
**mean abs 0.088/255**, max 148, pixels >8 = **0.293%**, >16 = 0.153%.
That is the block-local context boundary effect (each block goes through
ScaleFX/SwinIR alone; no neighbour context).  Apart from those border pixels,
the composed state is the same as the full-frame result.  This is the same
block-local-context trade-off as the earlier 4× classical block HD path.

## Caveats

* Only the 11 v3.1 route states are rendered here, not all 469 blocks / 308
  states.  The cache key uses the exact `palette_id`; a colour-subset signature
  could reduce keys further but was not used for blocks.
* v3.1 route policy is not applied inside the AI assets (AI chain replaces the
  block-local 4× dual-backend path).  Routing remains a separate layer.
* This is offline asset generation/composition.  `cmdj2_live_render.py` still
  uses the 4× classical block backend; no live wiring yet.
* Generation needs the GPU ComfyUI server (`172.17.10.17:8188`) and the
  installed SwinIR-S x4 weight (see `work/ai_lab/SWINIR_S_RESULT.md`).
