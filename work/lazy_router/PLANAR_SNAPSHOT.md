# Memory-first intermediate path: present-time 4-plane snapshot + plane diff

Follow-up to `CMDJ2_GAMEPLAY.md`. Gate status after the CMDJ2 play session:

* **(a) positive scene** — met: grass epochs 19–21 route after the contrast
  gate (one scene seen during a leftward walk, not independent scenes yet).
* **(b) occlusion loss** — not measured.
* **(c) palette / animation hash loss** — now evidenced below: palette-only
  changes alter visible RGB while the index image stays identical. RGB tile
  hashing loses 5.1% of tile slots and 38% extra unique tiles to palette
  changes alone (8×8, whole capture).
* **(d) same-block cross-occurrence HD consistency** — not required yet.

So the intermediate path was done: **no write-mode decoding** (no Write Mode
0–3, bit mask, latch, map mask state machine). Instead, at the same
display-present tick as `HRC_FRAME_BINLOG`, snapshot the four raw VGA planes
plus the latched display registers and DAC.

## Instrumentation

`D:\Lab\_tools\rust-dos-src\src\main.rs` (snapshot:
`work/rustdos_vram_stream/instrumentation/rust-dos-src/src/main.rs`): inside
the existing `if write_frame` block, when `HRC_PLANE_BINLOG` is set and
`video_mode == Graphics320x200`, append the record documented in
`work/rustdos_vram_stream/instrumentation/README.md`:

```
icount u64, canvas_w u32, canvas_h u32, src_w u32, src_h u32,
start_addr u32, address_mask u32, stride u16, split u16,
pan u8, split_pan u8, dac_mask u8, dac_8bit u8, plane_size u32,
palette[768], vram[4 * plane_size]        (plane_size = 65536)
```

The snapshot shares `HRC_FRAME_MIN_MS` and the exact write tick with the
display frame: both are 308 records for the same 308 frames. Rust build:
`cargo build --bin rust-dos --no-default-features --features sdl
--ignore-rust-version` with `RUSTC_BOOTSTRAP=1` and the SDL3 lib path.

Replay: `work/cmdj2/replay_plane_capture.py` repeats the screenshot-driven
action timeline (menu → palace dialogue → guards → city gate → grass) against
`work/cmdj2/plane_capture/` (HRC_FRAME_BINLOG + HRC_PLANE_BINLOG + HRC_IMAGE_LOG).

## Reconstruction check

`work/lazy_router/run_plane_diff.py` decodes the snapshots with the same
address arithmetic as `render_graphics_mode()`:

```
pixel x,row y -> plane (x + pan) & 3
               at (row_base + ((x + pan) >> 2)) & address_mask
row_base = start_addr + y * stride        (y < split)
         = (y - split) * stride           (y >= split)
colour   = palette[index & dac_mask] << 2 if not dac_8bit
```

Result: **308 / 308 snapshots reproduce the `HRC_FRAME_BINLOG` display frame
exactly (0 mismatches)**, after the exact 2× display upsample (canvas 640×400,
source 320×200). This is on CMDJ2's 256-colour unchained planar mode (video
mode reported `Graphics320x200` / mode 19; `seq_memory_mode=06`).

Runtime facts from the 308 snapshots (160–57900 ms):

* `plane_size = 65536` (4 × 64 KiB).
* `latched_start_addr` takes **two values: 0 and 17600**, changing **23 times**
  (18 of them in the gameplay window ≥ 42610 ms). The decoder reads the
  latched value; a fixed base offset would have produced wrong pictures.
* stride is 80 bytes/plane/scanline; split 512 (never active here); pan 0.
* DAC is 6-bit (`dac_8bit=0`, `dac_mask=255`).

## Adjacent-frame plane diff

307 adjacent snapshot pairs; "gameplay window" = 75 pairs with ms ≥ 42610
(after the opening dialogue returned free movement).

| | whole capture | gameplay window |
|---|---:|---:|
| snapshots / pairs | 308 / 307 | 75 pairs |
| mean changed plane bytes (of 262,144) | 10,799 (4.1%) | 28,234 (10.8%) |
| median changed plane bytes | 573 | 781 |
| mean changed native index pixels | 11.08% | 23.23% |
| median changed native index pixels | 0.845% | 0.856% |
| mean changed 8×8 blocks | 16.69% | 31.09% |
| mean changed 16×16 blocks | 20.28% | 35.50% |
| pairs with zero index-pixel change | 46 | 21 |
| ... of which RGB still changed (palette only) | 29 | 14 |
| pairs with palette change | 230 | 60 |
| pairs with start-address change | 23 | 18 |

The four planes contribute almost equally (whole mean per plane ≈ 2714 /
2713 / 2701 / 2670 bytes; gameplay ≈ 7058 / 7083 / 7096 / 6997) — as expected
for Mode X where each pixel is in plane x & 3. The median is far smaller than
the mean: most successive frames change a small region, while fades / map
scrolls / page flips change a large part of VRAM. That makes a plane-byte diff
a cheap dirty-region signal without decoding write modes.

## Palette invalidation of RGB tile hashes (condition c)

Of the 230 pairs with a palette change, 213 change visible RGB; 17 change only
unused entries. Conversely 29 pairs (14 in gameplay) have **identical index
pixels but changed RGB** — pure palette animation/fade.

Tile content hash comparison (all tiles including blank; equal basis for both
sides; 8×8 grid 25×40 = 1000 tiles):

| | RGB content hash | palette-index hash | delta |
|---|---:|---:|---:|
| whole: instances / unique | 308,000 / 18,418 | 308,000 / 11,386 | unique −38.2% |
| whole: hit rate | 94.02% | 96.30% | +2.28 pt |
| gameplay: instances / unique | 75,000 / 5,363 | 75,000 / 3,777 | unique −29.6% |
| gameplay: hit rate | 92.85% | 94.96% | +2.11 pt |
| 16×16 whole unique / hit | 7,327 / 90.09% | 4,681 / 93.67% | unique −36.1% |
| 16×16 gameplay unique / hit | 2,653 / 85.26% | 1,904 / 89.42% | unique −28.2% |

`palette_invalidated_tile_slots` (adjacent 8×8 tile where the index tile is
identical but the RGB tile differs): **15,793 / 307,000 = 5.14%** whole
capture; **5,038 / 74,000 = 6.81%** gameplay window. 16×16: 5.68% / 7.76%.
So palette changes really do break RGB-keyed tile hashes. An index-keyed hash
(or index + palette fingerprint) removes that churn, at the cost of needing
palette lookup for final colours. The hit rates are still high, so palette
churn is not catastrophic for the lightweight cache — it is a measurable
30–38% cache-footprint penalty.

## Reading / next

* We now have a validated memory-level view (palette-index planes) without
  touching write-mode state machines; it captures page-flip + palette
  correctly because it records the latched registers/DAC at present time.
* This is still **a full-frame snapshot path**, not block identity from write
  ops. Block/variant extraction from changed plane rectangles would be the
  next step if we want the SWORD-like occurrence/render-plan model.
* Immediate cheap improvement to the lightweight path: key tile identity by
  palette-index bytes (with a palette id for exact colour output), not raw RGB.
* Condition (b) (how much background is hidden by dialogue/UI and cannot be
  recovered from display frames) is still unquantified.

Artifacts: `work/lazy_router/out/cmdj2_gameplay/plane_diff.json` (summary +
all 307 pair records), `work/cmdj2/plane_capture/` (raw bins, git-ignored).

## Follow-up: tile8 asset registry (done)

The v1 block/variant/occurrence/render-plan build is in
`work/cmdj2/planar_tile_assets/` (`README.md` there): 11,386 palette-neutral
8×8 index variants, 52,253 occurrence events, 308 per-state 1000-slot grids,
and **308/308 index + RGB reconstruction exact** from disk.  HD cache key
estimates (no HD rendered): variant+full palette 62.7% hit vs variant+local
colour signature **93.4%** hit.  Builder `build_tile_assets.py`, verifier
`verify_planar_tile_assets.py`.

Next step done: `work/cmdj2/planar_block_assets/` merges the tile grid into
changed-component blocks — 11,386 tile variants → 469 block variants (24.3×),
533 occurrences, 308/308 reconstruction verified via per-state owner maps.
Builder `build_block_assets.py`, verifier `verify_block_assets.py`.
