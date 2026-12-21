# CMDJ2 visual play session, gameplay capture, and the lightweight tile index

Follow-up: `PLANAR_SNAPSHOT.md` — replays the same action timeline with
`HRC_PLANE_BINLOG` (308 present-time 4-plane snapshots, all 308 reproduced the
display frame exactly) and measures plane diffs; it confirms palette-only
changes invalidate RGB tile hashes (condition c).

## What was done

CMDJ2 (`GAME.EXE` directly, skipping `PLAY.BAT`/TITLE) was driven on the
headless rust-dos debug server through its `/api/screenshot` and
`/api/input/key` endpoints. Decisions were made by looking at each screenshot:
arrow keys to walk, Enter for dialogue / action menu, Esc to close the menu.
No Cheat Engine, no memory pokes, no scripted walkthrough.

Helper: `work/cmdj2/play_session.py` (launch / resume / key / shot / stop) and
`work/cmdj2/advance_dialogue.py` (periodic Enter + screenshot sheet).
Capture dir: `work/cmdj2/gameplay_capture/`; action log: `play_log.jsonl`.
The run is deterministic (`--deterministic --cycles 30000`, 1995-04-11 start).

### Journey (emulated ms)

| ms | what the screenshot showed | action |
|---:|---|---|
| 2000 | main menu: 進行新遊戲 / 載入舊進度 / 結束遊戲 | Enter |
| 3000 | town outside gate, player at the gate | Up |
| 3400 | palace throne room | Up |
| 3800 | dialogue with 朱元璋 starts | ~127 Enter presses over the next 38 s |
| 26700 | inside the same dialogue; Esc only let the typewriter text finish, did not skip/cancel | — |
| 42600 | back on the town map at the gate, player free | Up |
| 43200 | black fade | wait |
| 43800 | stone guard plaza: three guards in front of a red gate | hold Up 1 s |
| 45600 | player walks up, now among the guards | Enter |
| 46500 | 6-icon action menu (dragons frame) | Esc closes it |
| 48000 | menu again, first (top-left) option highlighted | Enter → Talk |
| 48300 | 守衛曰：『參見劉國師。』 | Enter → back to map; talking again repeats the greeting |
| 52100 | hold Down → player backs out of the guards cluster | |
| 53500 | walk further down → city gate with two guards, grass around | |
| 56200 | hold Left → scrolls along the city wall: dark green wall, roof tiles, grass | |
| 58000 | still the same wall / grass map after ~1.8 s more Left | stop |

Controls confirmed:
* holding `up/down/left/right` for 0.8–1.8 s walks (single taps can do one
  step or trigger a map transition);
* `enter` advances dialogue and opens the action menu on the map;
* `escape` closes the action menu; in dialogue it does not cancel anything;
* the first action-menu entry talks to an adjacent NPC (here: the guard).

Screens: 13 kept keyframes `shot_*.png` + `play_journey_sheet.png` in
`work/cmdj2/gameplay_capture/`.

## Capture

`HRC_FRAME_BINLOG` with `HRC_FRAME_MIN_MS=150` recorded **304 frames, 0–57.9 s**
(311 MB, git-ignored). After undoing the exact 2× display upsample:
300 frames at 320×200, 3 at 160×100 (boot text), 1 at 640×400 (boot text).

`lr/epochs.segment()` cuts the native stream into **24 epochs** (resolution
change or mean abs diff > 12).

### Router v3 before the contrast gate: 7 / 24 epochs routed

With the code exactly as committed in `3f26c9ae`, `run_gameplay_capture.py`
routed epochs 9, 14, 17, 19, 20, 21, 23. Looking at the sheets killed three
  of those as false positives:

* **epoch 9** (33060–37740 ms) — red/gold throne-room art. Routed 8.9% (89
   cells), mostly curtains, ornaments and dragon frame; the sheet shows them
  turned into brown smears (`pregate_epoch9_sheet.png`).
* **epoch 14** (41460–41940 ms) — dialogue-box background pattern + glyphs.
  Routed 8.9%; the dithered box got flattened and the text blurred together.
* **epoch 17** (45090–47960 ms) — a carved stone ornament; 3.2%.
* **epoch 23** — 2.7% isolated blotches, not a coherent surface.

The pre-gate artifacts for epochs 9/14/17/23 are kept as
`out/cmdj2_gameplay/pregate_epoch*_*.png` for comparison; current post-gate
outputs exist only for the routes 19/20/21.

### v3.1: `lumvar <= 512` contrast gate + `MIN_TEX_FRAC = 0.05`

De-dither is only safe on low-contrast stipple/dither. Added
`CONTRAST_MAX = 512.0` on the fine-cell `lumvar` (SWORD floor ≈ 245, CMDJ2
grass ≈ 90; the ornate CMDJ2 art is ≈ 530–1270) and raised the final-texture
floor from 2% to 5%. Re-run result:

**route**: epochs 19, 20, 21 (52350–55140 ms, outdoor grass near the wall)
**uniform**: all other 21 epochs (menus, town, palace, dialogue, guard plaza,
stone wall and the sparse-patch epoch 23).

| epoch | frames | tex frac | threshold | eta | edge density dual | ScaleFX same region | drift |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 19 | 2 | 0.217 | 15.04 | 0.692 | 0.0003 | 0.0652 | 0.787 |
| 20 | 5 | 0.319 | 13.27 | 0.743 | 0.0002 | 0.0686 | 0.761 |
| 21 | 3 | 0.352 | 6.08 | 0.754 | 0.0003 | 0.0723 | 0.772 |

The grass turns from ScaleFX "worms" into a smooth green surface while the
roof/gate ornament stays crisp (`out/cmdj2_gameplay/epoch20_sheet.png`).
`structure_fidelity_maxdiff` is 2/255 outside the mask (feather tail); the
route mask is a few pixels inside the ornament edge.

Caveats:
* All three routed epochs are the **same grass area during one leftward
  walk** — not three independent scenes.
* The contrast gate is a post-hoc patch chosen on these epochs. It also
  changes the old SWORD run (texture fraction 0.209–0.219 → 0.169–0.209,
  proxy accuracy 0.767 → 0.786; still routes). Re-run `run_closed_loop.py`
  after the patch; `out/summary.json` is current.
* The grass de-dither is a smooth wash; it is the same "flat, not painted"
  limitation as before. No material layer was added.

## Lightweight generic path: tile content hash + dirty tiles

Script: `work/lazy_router/lightweight_tiles.py`; output:
`out/cmdj2_gameplay/tile_index.json`. All numbers below are on the 300 native
(320×200) frames; "gameplay window" = 67 frames with ms >= 42610 (after the
opening dialogue returned control).

Content hash = 64-bit FNV of a tile's raw RGB bytes (exact identity, no fuzzy
match). A tile that appears anywhere, any time, gets the same hash → one
content-addressed HD cache entry. Blank (single-colour) tiles are counted but
excluded from the reuse numbers because they are trivial.

| | 8×8 | 16×16 |
|---|---:|---:|
| grid | 25×40 | 12×20 (crops bottom 8 px) |
| all tile instances | 300,000 | 72,000 |
| nonblank instances | 273,014 | 69,638 |
| unique nonblank tiles | 15,583 | 6,173 |
| content hit rate (nonblank) | **94.29%** | **91.14%** |
| raw scanout payload reuse factor | 17.5× | 11.3× |
| gameplay: nonblank instances | 59,712 | 15,359 |
| gameplay: unique nonblank | 2,503 | 1,499 |
| gameplay: hit rate | **95.81%** | **90.24%** |
| gameplay: tiles seen ≥ 2 times | 2,069 / 2,503 | 1,046 / 1,499 |
| gameplay: singletons | 434 | 453 |

Dirty statistics over consecutive gameplay frames (54 pairs):

| | pixels | 8×8 tiles | 16×16 tiles |
|---|---:|---:|---:|
| mean changed fraction | 30.24% | 43.15% | 51.87% |
| mean bbox fraction | 54.24% (pixel bbox) | 54.96% | 59.69% |

Reading:
* Content hashing is cheap and the raw reuse is large even on real movement
  (the scroll shifts tiles to new positions; content hash still finds them).
  8×8 wins on reuse because the uniform grass blocks repeat every 8 px.
* Tile-dirty is coarser than pixel-dirty and the bbox is not economical on a
  scrolling map (54.96% tile bbox vs 54.24% pixel bbox). A dirty-list of tile
  ids is the sensible form, not one rectangle.
* This is only a **cache/asset-index measurement**; no per-tile HD was
  rendered. It says content-addressing is viable, not that routing is right.
  Before the contrast gate the tile cache would happily have cached blurred
  throne art.
* Hidden-by-sprite/UI background tile recovery was not measured here; the
  bitmap-level source would need a multi-frame mosaic and is exactly where
  the memory-first path remains stronger.

## Files

* `work/cmdj2/play_session.py`, `advance_dialogue.py` — vision-driven play
* `work/cmdj2/gameplay_capture/play_log.jsonl`, `play_journey_sheet.png`
* `work/lazy_router/run_gameplay_capture.py` → `out/cmdj2_gameplay/epochs.json`
* `out/cmdj2_gameplay/epoch{19,20,21}_sheet.png` — native / ScaleFX / dual
* `work/lazy_router/lightweight_tiles.py` → `out/cmdj2_gameplay/tile_index.json`
