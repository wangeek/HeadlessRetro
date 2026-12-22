# SwinIR-S x4 via ComfyUI — deployment + first probe

## Deployment (GPU server 172.17.10.17)

The server had **no SwinIR node and no SwinIR weights** before this probe.
Installed on the ComfyUI instance (`/home/gyl/hrc_tools/ComfyUI`):

* custom node: `custom_nodes/ComfyUI-SwinIR` from
  https://github.com/alexcong/ComfyUI-SwinIR (zip SHA256
  `8782C4BD3CD020F6FD9ECC702D5029B5974AF7F070B192B4F14B19838FFF5DDF`).
  Its dependencies are just `timm` (already present, 1.0.32) + torch + numpy;
  **no BasicSR** and no new venv was needed.
* weight: official SwinIR lightweightSR release
  `002_lightweightSR_DIV2K_s64w8_SwinIR-S_x4.pth`
  https://github.com/JingyunLiang/SwinIR/releases/download/v0.0/002_lightweightSR_DIV2K_s64w8_SwinIR-S_x4.pth
  → `models/upscale_models/002_lightweightSR_DIV2K_s64w8_SwinIR-S_x4.pth`
  SHA256 `09fad24e32ae62722e1a055efde9921328f4137981bab0a42a4a3a806306c58e`
  — **17,225,941 bytes, 4,173,660 parameters** (`params` in the checkpoint).
  (So it is neither a 1 MB file nor a 1M-param model; the official
  lightweightSR x2/x3/x4 files are all ~16–17 MB. If “1MB SwinIR-S” refers to
  a different weight, it is not this official one.)
* `systemctl --user restart comfyui.service` → service `active`.
* `/object_info` now exposes `SwinIRLoader` and `SwinIRRun` and
  `/models/upscale_models` includes the SwinIR file. `timm` etc. already in
  `samenv`; no pip install necessary.

Node config used (matches the README for lightweight SR x4):
`model_type=lightweightSR, upscale=4, window_size=8, embed_dim=60,
depths="6, 6, 6, 6", num_heads="6, 6, 6, 6", mlp_ratio=2.0, img_size=64`;
`SwinIRRun tile_size=512, overlap=32` (inputs are ≤ 320×200 so the model is
called on the whole frame, not tiled).

Scripts: `work/ai_lab/run_swinir_probe.py` (upload/workflow/poll/download),
`work/ai_lab/analyze_swinir_probe.py` (metrics + comparison sheets).
Raw results: `work/ai_lab/results/swinir_probe/swinir_probe.json`, `analysis.json`.

## Inputs

| stem | native size | what |
|---|---|---|
| `sword_frame_7040` | 320×200 | SWORD full frame at 7040 ms (town/UI) |
| `sword_block_d61_176x144` | 176×144 | SWORD native block `mb_d61…` (ground dither focus) |
| `cmdj2_state0050` | 320×200 | CMDJ2 palace / dialogue scene |
| `cmdj2_state0307` | 320×200 | CMDJ2 grass/city-gate route state |

For every input: native nearest4, bicubic4, ScaleFX 9×→Lanczos4 (existing
deterministic backend) and SwinIR-S x4 (ComfyUI) outputs. PNGs and 2×2 sheets
in `results/swinir_probe/`; close-ups: `crop_sword_title_compare.png`,
`crop_cmdj2_gate_compare.png`.

## Timing + determinism

* SwinIR-S via ComfyUI, client-measured submit→history incl. queue/poll/PNG:
  **0.56–0.63 s** per 320×200 image after warm-up (first job after restart
  1.08 s).
* Local ScaleFX 9×→Lanczos4 on the same inputs: **0.63–0.75 s** for the three
  320×200 frames, **0.28 s** for the 176×144 block. So on these small inputs
  SwinIR-S is similar speed to CPU ScaleFX, not faster; it is ~50× faster than
  the earlier SDXL 24-step branches (~28 s).
* **Pixel determinism**: two identical SwinIR-S jobs on `cmdj2_state0307`
  produced **pixel-identical** 1280×800 output (0 differing pixels). The PNG
  file SHA hashes differ only because ComfyUI embeds prompt/metadata in PNG.
* No random seed is used by SwinIRRun; it is a deterministic feed-forward CNN
  once the model is fixed.

## Visual results (what the sheets show)

* **SWORD full frame 7040**: SwinIR-S keeps the layout and Chinese text
  readable, but strokes get slightly rougher/noisier; it invents fine
  grain on white masonry and around the UI. ScaleFX is cleaner/more faithful
  to the pixel grid; SwinIR looks more "painted texture" but not obviously
  better. The title glyphs survive better than on SDXL/Tile.
* **SWORD ground block d61**: SwinIR-S turns the regular dither into a dense
  granular/sand-like texture, more natural than nearest/bicubic but still
  noise-dominated (mean gradient 15.55 vs 7.77 for ScaleFX; edge density
  0.421 vs 0.225). It does not reconstruct semantic dirt; it hallucinates
  small bright speckles/streaks.
* **CMDJ2 palace dialogue (state50)**: looks acceptable overall; SwinIR adds
  high-frequency "carved" noise to pillars and background, roughly like a
  sharper/more textured ScaleFX. No obvious text corruption, but text is
  noisier.
* **CMDJ2 grass/gate state307**: worst case — grass/stone speckle becomes
  noisy scribble; roof tiles turn partially brick-like. It avoids ScaleFX's
  worm loops but replaces them with granular noise. Not a quality win on
  this frame.

Metric caveat: higher gradient/edge density is not automatically better; it
also counts hallucinated noise. The visual comparison is the main evidence.

| image | nearest grad / edge | bicubic grad / edge | ScaleFX grad / edge | SwinIR grad / edge |
|---|---:|---:|---:|---:|
| sword_frame_7040 | 9.61 / .278 | 8.39 / .210 | 8.84 / .231 | **18.39 / .441** |
| sword_block_d61 | 8.79 / .308 | 7.01 / .125 | 7.77 / .225 | **15.55 / .421** |
| cmdj2_state0050 | 4.71 / .124 | 4.39 / .117 | 4.36 / .114 | **8.87 / .220** |
| cmdj2_state0307 | 5.24 / .154 | 4.66 / .078 | 4.90 / .124 | **10.37 / .307** |

`mean_abs_color_drift_vs_native_boxavg`: SwinIR 1.81–4.61 vs ScaleFX
1.74–4.66 — colour fidelity is comparable; SwinIR is not colour-shifting
badly.

## Verdict

* **Deployment works**: ComfyUI-SwinIR + official SwinIR-S x4 weight runs on
  the 4060 server, ~0.6 s/frame for 320×200, pixel-deterministic.
* **It is a legitimate fast general-SR baseline**, but on our pixel-art inputs
  it is **not a clear quality win over ScaleFX**: it hallucinates grain and
  roughens glyph strokes; grass/roofs become noisy. It does not solve the
  dither-worm problem; it trades worms for speckle.
* The "1 MB weight" premise is not what the official SwinIR-S lightweight
  file is (17.2 MB, 4.17M params), though it is still tiny vs SDXL and fast.
* This is a standalone ComfyUI probe; it is not yet wired into `lr.backends`
  or the live block-HD pipeline.

## Tiled SwinIR-S samples (follow-up: the earlier probe used the direct branch)

The first probe used `SwinIRRun` with **tile_size=512**, which is larger than
all inputs (320×200; the 176×144 d61 is a block crop but still one direct
image), so the node took the `h <= tile_size and w <= tile_size` direct
branch. Script `work/ai_lab/run_swinir_tiled_probe.py` now runs the same
SwinIR-S model through the node's `tile_process()` with three settings:

| setting | grid on 320×200 | on 176×144 |
|---|---|---|
| tile 256 / overlap 64 | 2 columns | single (same as direct) |
| tile 128 / overlap 32 | 2×3 | 2×2 |
| tile 64 / overlap 16 | 4×6 | 4×2 |

Outputs: `work/ai_lab/results/swinir_probe/tiled/`;
comparison sheets `compare_tiled_<stem>.png` (whole SwinIR | t256/64 |
t128/32 | t64/16); metrics `tiled/tiled_analysis.json`; amplified
difference/images `diff_t64_vs_whole_<stem>.png`.

Metric = mean absolute per-channel difference to the whole-frame SwinIR
output over the 4× image (0–255 scale):

| image | t256/64 mean / pixels>8 | t128/32 mean / >8 | t64/16 mean / >8 |
|---|---:|---:|---:|
| sword_frame_7040 | 0.110 / 0.26% | 0.359 / 1.12% | 1.001 / 3.64% |
| sword_block_d61 (176×144) | 0.000 / 0% (exact) | 0.283 / 0.71% | 0.914 / 3.16% |
| cmdj2_state0050 | 0.054 / 0.12% | 0.165 / 0.55% | 0.433 / 1.31% |
| cmdj2_state0307 | 0.059 / 0.11% | 0.272 / 0.76% | 0.720 / 2.16% |

So tiled SwinIR-S gives near-identical output at tile 256/overlap 64, and
only tiny differences at 128/32 and 64/16 (max single-pixel 37–127 at
64/16).  The amplified diff map shows the differences are aligned to the
tile grid (context at tile edges) — the plugin's tile_process averages
overlapping tile outputs uniformly with no feathering.  At normal viewing
size the tiled samples look like the whole-frame SwinIR samples (same
speckle/noise character), not a quality improvement; tiled runtime was
0.55–1.17 s with client/poll noise, no clear speed win on these small inputs.
If tiling is used on larger pages, 256/64 is the safest of the three tested
settings.
