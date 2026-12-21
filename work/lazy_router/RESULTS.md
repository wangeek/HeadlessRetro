# Lazy router v3.1 + classic dual backend — closed loop on SWORD / CMDJ2 / RICHW

Scope: get the three requested pieces running end to end on all three games.

* **gate** — flat / dynamic cells are removed before calibration and always
  stay on the structure backend;
* **motion separation** — cells that change inside a scene epoch are treated
  as sprites / UI and never routed;
* **bimodal self-calibration** — the threshold is derived from the frame's own
  distribution, and a unimodal screen falls back to a single backend;
* **classic dual backend** — ScaleFX for structure, masked de-dither for
  texture, blended by the route mask.
* **contrast gate (v3.1)** — de-dither only low-contrast surfaces
  (`lumvar <= 512`); added after the CMDJ2 visual play session showed that
  ornate high-contrast pixel art and dialogue text pass the other gates.
  See `CMDJ2_GAMEPLAY.md`.

Code: `lr/features.py`, `lr/policy.py`, `lr/epochs.py`, `lr/sources.py`,
`lr/backends.py`; drivers `run_closed_loop.py` / `run_gameplay_capture.py`,
`lightweight_tiles.py`; outputs in `out/`.

## Pipeline

```
frames ──► epoch segmentation (resolution change or mean abs diff > 12)
       ──► per-cell features (16x16 coarse, 8x8 fine)
            lap_norm = var(Laplacian(luma)) / var(luma)
            lumvar, ncolors, e1 (1px band), e3 (3..7px band)
       ──► gate      flat  = lumvar < 1 or ncolors <= 1
                      dynamic = maxdiff > 12 or activity > 0.34
       ──► calibrate Otsu on lap_norm, in log *and* linear space; the space
                      whose two-class model explains more variance wins
       ──► decide    route only if eta >= 0.60, class ratio >= 2.0 and the
                      smaller class owns >= 8% of the valid cells
       ──► refine    8x8 overrides 16x16 only inside coarse cells whose own
                      2x2 children disagree
       ──► guard     texture cells must satisfy e1/e3 >= 2.5
       ──► contrast  texture cells must satisfy lumvar <= 512 (low-contrast
                      surfaces only; high-contrast art is not dither)
       ──► despeckle drop texture cells without 5/9 neighbour support
       ──► fallback  if the final texture share is < 5%, render with the
                      structure backend only
       ──► render    ScaleFX 9x -> Lanczos 4x  |  masked de-dither -> bicubic
```

Nothing in the pipeline reads a colour mask, a game name or a per-game
constant. The colour proxies below exist only to score the result.

## Results

### SWORD — native mode-13h replay (`sword_v13_vram.bin`, 349 states, 6010–13500 ms)

15 epochs. The nine town epochs (0–8) all route:

| | value |
|---|---|
| calibration space | linear (log-space Otsu loses badly here) |
| threshold | 13.7 – 15.2 |
| eta / class ratio | 0.76 – 0.80 / 4.3 – 4.8 |
| texture fraction | 0.169 – 0.209 |
| policy flip rate as frames arrive | 0.000 – 0.009 |
| cells dropped by the e1/e3 guard | 49 – 66 (fine cells) |
| cells dropped by the contrast gate | 0 – 79 (fine cells) |

Closed-loop render (epoch 2, 49 frames, 6240–7040 ms):

| metric | routed dual | pure ScaleFX |
|---|---|---|
| edge density inside the routed region | **0.0008** | 0.2299 |
| colour drift vs native local mean | 0.907 | 0.574 (whole frame) |
| max difference outside the texture mask | 4/255 (feather tail) | — |

The 287x edge-density drop is the worm removal: ScaleFX turns every dither dot
into a boundary, the de-dither branch does not. `out/sword/epoch2_sheet.png`
shows the floor going from a field of curled "paisley" blobs to a smooth
surface, with pillars, gate and UI untouched.

### CMDJ2 — planar VGA display frames (`hrc_frames.bin`, 40 frames)

Four epochs, **all uniform**. Two different reasons, both worth keeping:

* town epoch (2810–3090 ms, 2 frames): the distribution *is* bimodal
  (eta 0.716, ratio 5.58, proxy ceiling AUC 0.947), but the guard drops all
  372 texture cells — the ground is a sparse speckle of dashes, not dithering
  (e1/e3 = 1.13); the contrast gate then drops another 3. With the guard disabled the same screen routes 35.2% of the
  frame and comes out visibly smeared (`out/cmdj2/epoch2_sheet.png`, panel 4).
* dialogue epoch (30 frames, 3630–15770 ms): genuinely unimodal
  (eta 0.563, smaller class 0.5%) — the screen is text on black.

So the guard is what stops a naive "route half the screen" policy on this game.

### RICHW — EGA 640x350 display frames (8 frames)

Uniform. `minor_frac = 0.023` (the second class is a 2% sliver), and the guard
drops 1024 fine cells. The title screen is a high-contrast glyph tile plus
animated text: e1/e3 median 0.94, i.e. *no* 1px-dominant cell anywhere. The
motion gate marks 264 of 880 cells (the colour-cycling glyph columns and the
title text) — see `out/richw/epoch0_gates.png`.

RICHW is therefore a negative control: a coherent pattern and flat UI must
*not* be de-dithered, and the router says so.

### CMDJ2 gameplay capture (v3.1, visual play session)

304 frames / 24 epochs from `work/cmdj2/gameplay_capture/` (0–57.9 s, after
navigating the opening dialogue with Enter and walking with arrow keys).
Before the contrast gate, the router routed 7 of 24 epochs — including the
red/gold throne art (epoch 9), the dialogue-box pattern + glyphs (epoch 14)
and a carved ornament (epoch 17) — and smoothing visibly destroyed them.
After adding `lumvar <= 512` and `MIN_TEX_FRAC = 0.05`, only the three grassy
outdoor epochs (19, 20, 21; 52350–55140 ms) route:

| epoch | tex frac | eta | edge density (dual vs ScaleFX same region) | drift |
|---|---:|---:|---:|---:|
| 19 | 0.217 | 0.692 | 0.0003 vs 0.0652 | 0.787 |
| 20 | 0.319 | 0.743 | 0.0002 vs 0.0686 | 0.761 |
| 21 | 0.352 | 0.754 | 0.0003 vs 0.0723 | 0.772 |

That is the first non-SWORD positive, but all three epochs are the same grass
area during one leftward walk — not three independent scenes. Details,
including the lightweight tile-index numbers, are in `CMDJ2_GAMEPLAY.md`.

## Findings that change the earlier picture

1. **lap_norm is much weaker on full frames than on cropped blocks.**
   `ROUTER_V2_RESULT.md` reported AUC 0.998 / 99.6% on pure cells taken from
   block variants. On a full reconstructed frame the same feature scores
   AUC 0.69–0.72 against the colour proxy, and the best achievable accuracy of
   *any* single threshold is 0.731–0.739. The policy lands at 0.708–0.723 cell
   accuracy, i.e. near the ceiling — but the ceiling is low because the colour
   proxy labels wooden structures, roofs and UI panels as "ground". Both
   numbers are now reported side by side (`proxy_ceiling` in `epochs.json`).

2. **Log-space Otsu is the wrong default.** On SWORD it lands at 2.4 where the
   optimum is 17.0 (accuracy 0.55 vs 0.72) because a long tail of near-zero
   cells drags it into the low class. Linear-space Otsu fails the other way on
   CMDJ2 (25.9 vs optimum 2.2). The router now computes both and keeps the one
   with the higher eta.

3. **The guard cannot replace lap_norm.** Routing on e1/e3 alone looks
   attractive (SWORD ground 7.7 vs structure 1.2) but on a full frame it
   selects 33% of the screen including the stone gate, walls and UI panel,
   which then get blurred. lap_norm is what protects structure; the guard is
   what protects genuine patterns. Both are required.

4. **A blur + re-quantise "is this dithering?" test does not work.** Scoring
   `1 - mean|I - requant(blur(I))| / mean|I - blur(I)|` gives 1.0 on every cell
   of every game, because a 2–6 colour cell trivially survives the round trip.
   Dropped.

5. **Bimodality + e1/e3 is not enough on real gameplay art.** The first run on
   the CMDJ2 gameplay capture routed 7/24 epochs; 4 were false positives
   (ornate throne art, dialogue box, carved ornament, sparse grass patches)
   and the de-dither branch visibly smeared them. Adding a low-contrast
   ceiling (`lumvar <= 512`) turns 9/14/17/23 uniform and keeps the grass
   epochs 19–21. This gate is a post-hoc patch chosen on these epochs; it is
   not independently validated.

## Known limits

* The SWORD capture window is static: 340 of 348 consecutive state pairs have
  zero index change, the remaining 8 are full-screen redraws. The motion gate
  therefore never fires there; it is exercised on RICHW (264 cells) and on the
  CMDJ2 dialogue epoch (47 cells), but in both of those the final decision is
  already uniform, so the gate is not yet decisive in any captured scene.
  The new CMDJ2 gameplay capture does have real walking, but the scroll
  changes > 12 mean abs diff start a **new epoch**, so every epoch is a
  screen-fixed slice: n_dynamic is 0 in the routed epochs 19–21. The dynamic
  gate therefore still does not decide any *routed* epoch.
* A shadowed / boundary strip of the SWORD floor is left on the structure
  backend: those 8x8 cells mix floor dither with a wall edge (9 colours,
  lumvar 1675, e1/e3 1.6), so both the threshold and the guard reject them.
  The visible residue is a narrow band of worms at the bottom edge of the
  floor (`out/sword/epoch2_sheet.png`).
* The texture branch is a smoothing backend, not a repaint: the routed floor
  ends up smooth, which is the same "flat, no hand-painted dirt" limitation the
  SDXL probe hit. Adding a material layer is a separate problem.
* `edge_density` is a blur proxy, not a worm detector. The visual sheets are
  the primary evidence; the numbers support them.
* RICHW is dropped from further exploration (user: it is a board game, not
  much deeper to mine). CMDJ2 is the cross-game target.
* The contrast gate is one absolute constant (luma variance 0..255) chosen
  after seeing the CMDJ2 gameplay epochs. SWORD floor sits at ~245 and CMDJ2
  grass at ~90, so the 512 ceiling has margin there, but a dark low-contrast
  artwork could still be misrouted.

## Files

* `run_closed_loop.py` — runs all three games, writes `out/<game>/`
* `run_gameplay_capture.py` — v3.1 router over the CMDJ2 gameplay capture (out/cmdj2_gameplay/)
* `lightweight_tiles.py`, `out/cmdj2_gameplay/tile_index.json` — tile hash + dirty stats
* `probe_features.py` — per-class feature statistics, used to pick the guard
* `out/<game>/epochs.json` — per-epoch policy, stability, proxy ceiling, render metrics
* `out/<game>/epoch<k>_sheet.png` — native | ScaleFX | routed | routed without guard
* `out/<game>/epoch<k>_gates.png` — flat (blue) / dynamic (red) / texture (green)
