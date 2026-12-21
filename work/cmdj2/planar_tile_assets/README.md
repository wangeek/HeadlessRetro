# CMDJ2 planar tile8 assets — variants / occurrences / render plan

First milestone from `work/lazy_router/PLANAR_SNAPSHOT.md`: promote the planar
index frames to a v1 tile asset model (8×8 index tile = block) and connect the
render plan + HD cache estimate.

Source: `work/cmdj2/plane_capture/hrc_planes.bin` — 308 present-time 4-plane
snapshots, 160–57900 ms, each verified against `HRC_FRAME_BINLOG` (308/308).
Builder: `work/lazy_router/build_tile_assets.py`; independent verifier:
`work/lazy_router/verify_planar_tile_assets.py`.

Scale caveat: the 11,386 entries are 8×8 index tiles, **not** comparable
one-to-one with SWORD's 79 whole-block variants.  See `SCALE_CHECK.md`:
same-unit (unique 8×8 index tiles) SWORD has 1,645 in 7.49 s vs CMDJ2 11,386
in 57.74 s — per second 220 vs 197, not an order of magnitude.  The real
missing step is block-level merging, not a counting bug.

## Model

| concept | definition |
|---|---|
| tile / v1 block | 8×8 **palette-index** bytes (`index_hex`, 64 bytes). 320×200 = 40×25 = 1000 slots per state. |
| `variant_id` | `"mt8_" + sha256(b"tile8_v1|" + 64 index bytes)[:16]`. Palette, position, time, route are **not** part of the identity. Full `index_sha256` is also stored. |
| `palette_id` | `"pal_" + sha256(palette_768 + dac_mask + dac8)[:12]` |
| `state` | one present-time snapshot. |
| `occurrence` | a **visible placement change**: state 0 has 1000 `initial` placements; later states record a placement only where the slot's variant differs from the previous state (`changed`, with `previous_variant_id`). Persistent slots are not re-logged. This is a snapshot-derived visible-owner model, not a write-op log. |
| `render_plan` | one u16 grid of 1000 variant ranks per state (row-major 40×25), plus state palette and `start_addr`. Reconstruct = variant payload × grid → 320×200 index frame → state palette → RGB. |

`variant_id` is independent of palette (important: 8,200 of 11,386 variants are
seen under more than one palette; one is seen under 118 palettes). Route
decisions also stay outside the identity (not yet attached here).

## Files

| file | content |
|---|---|
| `variants_tile8.jsonl` | 11,386 lines, sorted by `rank` (rank == line index). Fields: `variant_id`, `kind:"tile8"`, `shape`, `width/height=8`, `mask:"full"`, `index_sha256`, `index_hex`, `ncolors`, `blank`, `occurrence_count`, `state_count`, `first_icount`, `last_icount`, `palette_count`, `palette_ids`, `color_signature_count`. |
| `palettes.jsonl` | 128 palettes: `palette_id`, `dac8`, `dac_mask`, `palette_hex` (768 B), `snapshot_count`, first/last icount. |
| `occurrences_tile8.jsonl` | 52,253 events: `event_index`, `variant_id`, `occurrence_index` (per variant), `state_index`, `icount`, `time_ms_approx`, `slot_x/y`, `dest_bbox`, `palette_id`, `start_addr`, `reason` (`initial`/`changed`), `previous_variant_id` for changes. |
| `render_plan/plans.jsonl` | 308 states: `state_index`, `icount`, `time_ms_approx`, `palette_id`, `start_addr`, `grid_file`, `grid_dtype:"u16le[1000]"`, `grid_order:"row_major_40x25"`, `changed_slots_from_prev`, `initial`, `full_screen_change`, `unique_variants`. |
| `render_plan/grids/NNNN.u16.z` | zlib-compressed `u16le[1000]` rank into the `variants_tile8.jsonl` order. 308 files. |
| `summary.json` | counts + reconstruction result + HD estimates. |
| `validation.json` | independent re-read verification result. |
| `hd_cache_estimate.json` | HD key spec and hit-rate estimates. |

## Numbers

* 308 states, 160–57,900 ms; **11,386 variants** (11 blank, 11,375 nonblank);
  **128 palettes**.
* **52,253 occurrences**: 1,000 initial + 51,253 changed. Per transition:
  min 0, median 42, mean 166.9, max 1000 changed slots; **5 full-screen
  changes** (changed = 1000).
* Variant reuse (occurrence count): **3,952 variants ≥2**, 7,434 singletons;
  max occurrence count 2,208 (a blank/common tile).
* Palette independence: **8,200 / 11,386 variants appear under >1 palette**
  (max 118 palettes for one variant). Only 2,798 variants have >1 distinct
  local colour signature (max 9) — the palette varies globally far more than
  the colours a single tile actually uses.
* **Verification from disk (`validation.json`)**: `index_exact=308`,
  `rgb_exact=308`, `index_mismatch=0`, `rgb_mismatch=0`,
  `occurrence_events_checked=52253`, `error_count=0`.
  (Rebuild every state from plan grid + variant payload + palette record and
  compare to the original snapshot index and RGB.)

## HD cache estimate (no HD images rendered)

For every one of the 308,000 state×slot placements:

| cache key | unique entries | hit rate (1 - unique/308000) |
|---|---:|---:|
| `variant_id` only | 11,386 | 96.30% — **not enough**, ignores colour so two different appearances collide |
| `variant_id + full palette_id` | 114,827 | 62.72% — exact but 128 global palettes make the key space too fine |
| **`variant_id + local colour signature`** | **20,398** | **93.38%** — recommended v1 key |

`local colour signature` = blake2b over the actual 8-bit RGB values of only
the indices the tile uses (ordered index→RGB pairs) + dac8/dac_mask. This
keeps exact colour identity for a tile-local backend while ignoring palette
entries the tile does not touch.

Suggested v1 cache key:
`(variant_id, local_color_signature, backend_id, scale, params)`.
The HD value can be generated lazily by the existing backends.

Not done yet / caveats:
* no HD tile images have been rendered, only the cache-key/hit estimate;
* `variant_only` hit is a warning not a usable colour key;
* ScaleFX / de-dither are neighbourhood-dependent. A tile-local key ignores
  the neighbouring context and may create seam differences; the next step
  must decide between a halo key (variant + context) or merging adjacent
  tiles into larger HD blocks, validated against the full-frame route;
* route policy (v3.1) is not yet attached to these variants/plans; routing was
  kept orthogonal by design;
* 8×8 tile is v1 content identity, not a semantic object/block; animation
  grouping (`sequence_id`) and larger block merging come later.

## Reproduce

```powershell
python work/lazy_router/build_tile_assets.py
python work/lazy_router/verify_planar_tile_assets.py
```
