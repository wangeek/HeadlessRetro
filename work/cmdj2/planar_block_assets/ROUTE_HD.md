# v3.1 route table attached to the block plan + block-plan HD rendering

Builders:
- `work/lazy_router/attach_route_to_block_plan.py` → `route_table/`
- `work/lazy_router/build_block_hd.py` → `hd/`

## 1. v3.1 route on the plane-capture states

The existing policy `lr.policy.build_policy` v3.1 was run over the 26 epochs
of the 308-snapshot plane capture (`lr.epochs.segment` on the same rgb frames):

* route epochs: **22 (states 282–284), 23 (285–287), 25 (303–307)**
  → **11 route states** out of 308 (all grass/outdoor epochs).
* tex fraction / route slots: epoch 22 = 0.169 (169 slots), 23 = 0.336 (336),
  25 = 0.219 (219).
* eta 0.741 / 0.760 / 0.681; threshold 5.74 / 4.48 / 12.89.
* all other evaluated epochs are uniform (structure only).
* `E.segment` drops 1-frame epochs (its min length 2); 27 states therefore
  got no policy → marked `mode:"uniform"`, all-zero route grid (structure
  fallback). All **308** state rows are present in `route_table/states.jsonl`.

`route_table/`:
* `epochs.jsonl` — 26 epochs: mode, eta, threshold, tex_frac, route slot
  counts, visible block-occurrence route coverage (from owner maps).
* `states.jsonl` — 308 states: state_index, epoch_index (or null for the 27
  single-frame fallbacks), mode, `route_grid_file`, route_texture_slots.
* `epochs/epoch_NNN.u8.z` — zlib(uint8[1000]) 25×40 tile-slot mask,
  1 = texture branch (masked de-dither), 0 = structure branch. All 308 states
  point to one of these (the uniform ones to the all-zero file).
* `summary.json`.

Route is a **state/plan-level mask**, not part of `variant_id`. The route
mask is 8×8-slot aligned, so it maps directly to block occurrences' tile
bboxes.

## 2. HD rendering from the block plan (route states only)

`hd/` contains the first end-to-end block-plan HD render pass for the 11
route states:

* For every visible block occurrence in a route state:
  - palette index payload → RGB via that **state's** palette (not the
    occurrence's placement palette);
  - structure branch = `ScaleFX 9× → Lanczos 4×`;
  - texture branch = `masked normalised-convolution de-dither (sigma=1.0)
    → bicubic 4×` on the block's route-mask pixels only;
  - dual = feathered (0.60) composite.
* The full 1280×800 HD state is assembled **strictly from the render plan**:
  owner map slot → block occurrence → relative tile of that occurrence's HD.
  (In all 11 route states owner=0 covers 0 slots; composition covers all 1000.)
* For a reference, old full-frame v3.1 (same state, same route mask, full
  frame) was rendered too.

Outputs:
* `hd/states/state_NNNN_hd.png` — block-plan composed HD, 1280×800
* `hd/states/state_NNNN_fullframe.png` — full-frame v3.1 reference
* `hd/comparison_NNNN.png` — native nearest ×4 | ScaleFX structure-only |
  full-frame v3.1 | block-plan v3.1 (2×2 sheet)
* `hd/block_hd_renders.jsonl` — 62 state/event requests with HD key, variant,
  palette, route mask sha, backend label
* `hd/states.jsonl` — per-state metrics
* `hd/summary.json`

### Results

* 62 state-event HD requests, **56 unique HD keys**, 6 in-run cache hits
  (states 304/305 share palette and mask); cache key =
  `sha256("block_hd_v1|"+variant_id+"|"+palette_id+"|"+route_mask_sha+"|"+backend params)[:24]`.
* Block-plan HD vs full-frame v3.1 route (same state/palette/mask), max
  channel difference per pixel:
  - mean abs difference per channel **0.049–0.069 /255**
    across the 11 states;
  - pixels with max-channel diff > 8: **0.12%–0.18%**;
  - > 16: **0.06%–0.10%**; max single-pixel 102–138 (border/context cases).
  - Whole-frame edge density block-plan vs full-frame: e.g. state 284
    0.0878 vs 0.0879; state 307 0.1048 vs 0.1050.
* So block-local rounding/de-dither differs from the full-frame route only
  at a small number of boundary/context pixels; the block-plan composition is
  visually the same at full-frame scale (see comparison sheet).

### Caveats

* Only the 11 v3.1 route states have HD images here; uniform states are
  structure-only and not rendered in this pass (no HD files for them).
* Block-local ScaleFX/de-dither do not see neighbouring blocks; the measured
  difference above is exactly that boundary effect. If needed, use a halo
  context key or merge blocks further.
* The "HD" is the classic ScaleFX+de-dither backends from the closed loop,
  not the paused SDXL generator. "HD cache" here is the per-state block
  render registry; the 6 in-run hits are the only hits in this route subset.
* Routing remains separate: changing route does not change any variant_id or
  block payload.
