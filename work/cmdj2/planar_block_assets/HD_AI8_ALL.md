# CMDJ2 all-state block AI-HD8 assets and v3.1 route-AI8 experiment

Extends the route-subset AI8 build (`HD_AI8.md`) to **all 308 states** and
tries v3.1 routing on the AI pipeline.  Same chain for every asset, no
downsampling after AI:

```
block index payload -> actual state-palette RGB
  -> deterministic ScaleFX 9x -> Lanczos 2x
  -> ComfyUI SwinIR-S x4 lightweight (img64, tile_size=640)
  -> final 8x PNG asset (native size x 8)
  -> owner-map compose (baseline layer for owner=0 slots) -> 2560x1600 frame
```

Script: `work/lazy_router/build_all_block_ai_hd.py`.
Verifier: `work/lazy_router/verify_all_block_ai_hd.py`.
Directory: `work/cmdj2/planar_block_assets/hd_ai8_all/`.
Route experiment: `work/lazy_router/route_ai8.py` → `hd_ai8_all/route_ai8/`.

## All-state assets

Cache keys are **colour-signature** based, not full palette:
`asset_key = sha256(spec | "block" | variant_id | local_colour_sig)[:24]`, where
local_colour_sig hashes only the (index, r8, g8, b8) pairs the block actually
uses (dac8/dac_mask folded in).  Baseline (owner=0) whole-frame layers use
`sha256(spec | "baseline" | baseline_ref_state | local_colour_sig)[:24]`.

| item | count |
|---|---:|
| all states | 308 |
| visible block event references across all states | 2733 |
| unique `(variant, palette)` pairs behind them | 1906 |
| unique block colour-signature assets | **530** (468 variants) |
| states with baseline-owned pixels | 254 (incl. 6 baseline states) |
| unique baseline (ref, palette) pairs → colour sig | 145 → **28** baseline assets |
| total cached assets | **558** (530 block + 28 baseline) |
| assets generated new in this run | 537 ComfyUI/SwinIR jobs |
| reused from earlier route-subset assets | 21 (same spec + same colour sig) |
| asset bytes / pixels | 284,613,925 B (~271 MiB) / 415,465,472 px |
| generation time before compose | 515.6 s |
| script total wall (incl. compose) | 628.2 s |
| composition time, all 308 states | 112.6 s; mean 365.6 ms/state (26–686 ms) |
| composed state PNGs | 308 × 2560×1600, 959,743,436 B (~915 MiB) |

Files:
* `assets/*.png` — final 8x block assets (530 files; 64 px to 2560×1536).
* `baselines/*.png` — final 8x whole-frame baseline layers (28 files, 2560×1600).
* `asset_index.jsonl` — 558 records: kind, asset_key, variant_id or
  baseline_ref_state, color_signature, rep_palette_id, native/input/asset
  dimensions, asset sha/bytes, sfx2_seconds, comfy_prompt_id, comfy_elapsed_s,
  reused_from_route_subset.
* `state_index.jsonl` — 308 rows: palette, baseline_ref_state, baseline_key,
  block_events, state file/sha/bytes, compose_ms.
* `states/state_NNNN_ai8.png` — 308 composed 8x frames.
* `summary.json`, `verification.json`, `generation_run.log`.

Verification:
* 558 assets / 308 states checked, `error_count=0`; all state sizes
  2560×1600 and SHA match `state_index.jsonl`.
* The 11 route states are **byte-identical** to the earlier palette-keyed
  `hd_ai8` route subset (color-signature cache is exact).
* `state_0307_ai8.png` is identical to the loop-forward `hd_ai8` state 0307
  (same SHA), and its earlier comparison to full-frame SFX2→SwinIR x4 is
  still mean abs 0.088/255, >8 = 0.293% (block boundary context).

Note: the 1.2 GiB of generated PNGs stay local in `hd_ai8_all/`; what is
tracked is the metadata/index, verification, preview sheets, docs and scripts.

## v3.1 route on the AI pipeline

v3.1's policy defines route only for the 11 states (282–287, 303–307;
texture fractions .169/.336/.219).  Route experiment (`route_ai8.py`) keeps
that mask at tile resolution and mixes at 8x:

* `route=1` (texture tiles, 8×8 native → 64×64 at 8x): **block-plan AI8**
  composition (SFX2→SwinIR x4 cached assets);
* `route=0` (structure tiles): deterministic `structure_backend(native, 8)`
  (ScaleFX 9x → Lanczos 8x, whole-frame context).

| route epoch | states | route tiles / state | mean abs vs uniform AI8 | pixels >8 vs uniform AI8 | grad AI8 → routed |
|---|---:|---:|---:|---:|---:|
| 22 | 282–284 | 169 / 1000 (16.9%) | 1.25–1.57 | 5.6–7.1% | 1.92–2.62 → 1.71–2.41 |
| 23 | 285–287 | 336 / 1000 (33.6%) | 1.09 | 4.8% | 2.43 → 2.27 |
| 25 | 303–307 | 219 / 1000 (21.9%) | 1.54 | 6.5% | 2.96 → 2.72 |

Visual (preview `route_ai8/compare_route_ai8_state_0307.png`, 2×2 native
nearest8 / structure-only SFX8 / uniform AI8 / routed AI8): uniform AI8
softens structure edges too; routed keeps roof/lantern/door outlines crisp
and only uses AI8 in the grass/texture tiles.  That is the intended
route-as-texture-upgrade behavior, at the cost of a mixed branch seam by the
tile mask (not separately quantified).  `route_ai8_index.jsonl` has full
per-state numbers and output files `state_NNNN_route_ai8.png` (11 × 2560×1600).

Scope: v3.1 only produces route masks for those 11 states; the other 297
states remain uniform AI8 (no route mask).  The route is still not mixed into
variant/asset identity; the AI assets are all plain uniform chain.  Live
loop remains 4x classical block backend; this is an offline build.
