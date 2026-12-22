# CMDJ2 merged block assets — tile8 → coarse changed-region blocks

Second milestone: merge the 8×8 tile dictionary into SWORD-like coarse
blocks. Source is the verified tile registry
(`work/cmdj2/planar_tile_assets/`, 308 states). No rust-dos changes.

## Merging rule (snapshot-derived, no write-mode decoding)

For every state transition `grid[i] != grid[i-1]` (8×8 tile ranks):

1. Take the **4-connected components of the changed tile-slot mask** — every
   component becomes one block occurrence. Connected changed tiles are merged
   into one block.
2. The block is the **bounding rectangle** of the component; its payload is
   the post-state **index pixels** of that rectangle (opaque rect).
3. `variant_id = "mb8_" + sha256(b"tile8_block_v1|" + <tile_w:u16,tile_h:u16> + index_bytes)[:16]`
   — palette-free. A block repeated anywhere gets the same id.
4. State 0 and every full-screen change (`changed_slots == 1000`) are
   **baseline states**: the whole index frame is the baseline (stored as
   `render_plan/baselines/NNNN.idx.z`), not a block.  This mirrors SWORD's
   baseline states and keeps a full redraw from becoming one giant block.
5. **Owner map** per state: `int16le[1000]` (zlib), 1000 tile slots:
   `0` = baseline, else block occurrence `event_index+1`. Applying a block
   overwrites its whole bbox (all its pixels come from the post-state), which
   matches the observed state. This is the block-level render plan (last
   covering event per slot) — the analogue of SWORD's `render_plan`.

## Numbers

| | before (tile8) | after (merged blocks) |
|---|---:|---:|
| unique variants | 11,386 | **469** |
| occurrence events | 52,253 | **533** |
| reduction | — | **24.28×** |

- Baseline states: **6** (`0, 3, 4, 8, 208, 215`), excluded from block
  occurrences.
- 533 block occurrences; **37** block variants occur ≥2 times (max 9),
  432 are single-occurrence. Max blocks in one state: 19.
- Block area (tile slots, occurrence-weighted): mean 95.6 → **6,118 px**,
  median 21 → **1,344 px**, p99 936 → 59,904 px, max 960 tiles = 61,440 px.
  (SWORD rect variant mean 13,995 px, median 14,080 px.)
- Gameplay window after the opening dialogue (≥42610 ms): **77 block
  occurrences / 73 unique block variants**; SWORD has 79 block variants.
- Per emulated second: CMDJ2 **8.1 block variants/s** (469 / 57.74 s) vs
  SWORD **10.5 block variants/s** (79 / 7.49 s) — same order.
- Block-level HD key estimate: 533 occurrences → 528 unique
  `(variant_id, full palette_id)` pairs (almost no multi-palette reuse among
  blocks; not the recommended identity design here). **No HD images rendered.**
- Independent verification from disk (`validation.json`): reconstruct all
  308 states from baseline + owner map + block payload + palette:
  **index_exact=308, rgb_exact=308, error_count=0**; all 533 occurrence events
  consistent.

## Files

| file | content |
|---|---|
| `block_variants.jsonl` | 469 unique blocks: `variant_id`, `shape:"rect"`, `tile_width/height`, `width/height` (px), `total_pixels`, `tile_area`, `index_sha256`, `index_hex`, `occurrence_count`, `state_count`, `first/last_icount`, `palette_ids`, `changed_slots_mean`. |
| `block_occurrences.jsonl` | 533 events: `event_index` (global), `variant_id`, `occurrence_index` (per variant), `state_index`, `icount`, `time_ms_approx`, `palette_id`, `start_addr`, `tile_x/y,w,h`, `dest_x/y,width,height`, `dest_bbox` (inclusive), `changed_slots`, `changed_fraction`, `reason`. |
| `render_plan/plans.jsonl` | 308 states: `baseline`, `baseline_ref_state`, `baseline_file`, `changed_slots_from_prev`, `block_event_indices`, `block_event_count`, `visible_event_count`, `owner_file`. |
| `render_plan/owners/NNNN.i16.z` | zlib(int16le[1000]) last-covering occurrence per tile slot (0 = baseline). |
| `render_plan/baselines/NNNN.idx.z` | zlib(uint8[64000]) baseline native index frame for the 6 baseline states. |
| `summary.json`, `validation.json` | counts and independent verification. |

## Caveats

- This is a **snapshot-derived block merge**, not SWORD's write-stream block
  extraction. A component can include unchanged pixels in its bbox; they are
  covered by the post-state payload (that is why the opaque rect overlay
  reconstructs exactly).
- Block identity is exact pixel content; 432 of 469 blocks appear only once.
  High uniqueness is concentrated in the opening-dialogue (typewriter) states;
  gameplay is 73 variants. It is no longer a 11k-tile dictionary, but a
  dialogue text-heavy capture naturally yields many one-off blocks.
- Sizes are still smaller than SWORD's big rect blocks (median 1,344 px vs
  14,080 px).  If wanted, a further merge pass can grow/coalesce blocks; this
  pass only does the changed-component merge.
- No HD cache was rendered for blocks, and routing/route policy is still not
  attached.
- Reproduce:
  ```
  python work/lazy_router/build_block_assets.py
  python work/lazy_router/verify_block_assets.py
  ```

## Sample renders

`samples/` (script `work/lazy_router/render_block_samples.py`) renders 12
typical blocks using each occurrence's own palette, nearest-neighbour 4×:

* `samples/overview_dialogue_ui.png` — 6 dialogue/UI blocks (town band 320×56
  ×9 occurrences, palace art, dialog-box patterns, 8×16 and 8×8 glyph bits).
* `samples/overview_gameplay.png` — 6 gameplay blocks (the 128×144 dragon
  action menu ×2, the 320×192 city-gate screen redraw, gate/dialogue bands,
  small 8×8/16×8/24×16 pieces).
* `samples/mb8_fc8a2c2d5bdccbaa__occurrences.png` — same variant at 4
  occurrences, different `palette_id`s: index payload identical, colours
  slightly different.
* `samples/mb8_7a8f8e5d547e8539__occurrences.png` — action-menu block at both
  occurrences.
* individual `<variant_id>_x4.png` files and `samples_index.json`.

## Route + HD integration

`ROUTE_HD.md`, `route_table/` and `hd/`: v3.1 routing is attached to the
block plan state (11 route states / 3 epochs), and 11 block-plan HD states
are assembled from block local HD.  Comparison to the full-frame v3.1 route
is 0.049–0.069 mean absolute diff per channel (99.8%+ pixels within 8).

AI HD8 chain: `HD_AI8.md` + `hd_ai8/` — 56 cached block assets built by
ScaleFX 2× → SwinIR-S x4 → final 8× (2560×1600 states), composed via the
owner map for the 11 route states; 62 requests → 56 assets, 6 cross-state
cache hits.  Rerun from disk cache uses 0 ComfyUI jobs.

All-state extension: `HD_AI8_ALL.md` + `hd_ai8_all/` — 558 color-signature
cached assets (530 blocks + 28 baseline frames) for all 308 states, 2733
visible block references; plus `hd_ai8_all/route_ai8/` v3.1 routed AI8 test.
