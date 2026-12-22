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

## Superseded attempt: ScaleFX 4x first, then SwinIR x4, then down to 4x

| **This was a pipeline-design error, kept only as a negative control.**  It
fed the 4× ScaleFX image to SwinIR and downscaled the 16× output back to 4×,
so the AI stage almost cancelled itself (mean abs 0.43–0.60/255 vs ScaleFX).
The corrected no-downscale pipeline is the next section.

The raw-input SwinIR probe above fed native 320×200 straight to SwinIR.  This
follow-up does the previously-discussed order: **Stage 1 deterministic ScaleFX
9×→Lanczos4×, Stage 2 SwinIR-S x4 on that 4× image, Stage 3 Lanczos back to the
4× target size**.  Scripts: `run_swinir_after_scalefx.py`,
`analyze_swinir_after_scalefx.py`; outputs in
`results/swinir_probe/after_scalefx/`; sheets
`compare_after_scalefx_<stem>.png`.

* The 4× image is 1280×800 (or 704×576 for the 176×144 block).  A *direct*
  SwinIR pass on 1280×800 OOM'd on the 8 GB RTX 4060 (`torch.OutOfMemoryError`
  in the largest self-attention window batch, tried to allocate 1.46 GiB).
  The **tiled** SwinIRRun path (`tile_size=512, overlap=32`) succeeds,
  **~9.0 s per 1280×800 frame** (5.8 s for the 704×576 block), output
  **5120×3200** (16×).  This is then Lanczos-downsampled to 1280×800 for the
  fair 4× comparison.
* Compared to the raw-native SwinIR output, the SFX-first result is completely
  different (mean abs 7.2–17.2/255): no speckle/hallucinated grain remains.
* **But compared to ScaleFX itself, the SFX→SwinIR→down4 result is nearly
  identical**: mean abs 0.43–0.60/255, max 13–15, only 0.00–0.12% pixels
  differ by >8.  Edge density changes only ~+1–3% (e.g. state0307 .1240 →
  .1282; sword frame .2311 → .2359).
* Interpretation: preconditioning with ScaleFX fixes the SwinIR noise, but
  after downsampling back to the 4× target, **the AI stage adds essentially
  nothing** — ScaleFX has already removed the high-frequency information
  SwinIR would use. It is not worth an extra 9 s if 1280×800 is the target.
  The full 16×/5120×3200 outputs are stored (`*__swinir_after_scalefx_x16.png`)
  if higher-resolution output is the actual goal; whether the added 16×
  detail is worth it is a separate question.
* This mirrors the earlier SDXL+Tile observation that feeding a
  ScaleFX-preprocessed image materially changes the result: there it hurt,
  here it removes the noise but makes the small model nearly an identity
  after downsampling back to 4×.

## Corrected pipeline: ScaleFX 2x → SwinIR-S x4 → 8x (no downsampling)

Per the corrected scale plan, **Stage 1 is ScaleFX 9x → Lanczos 2x**
(640×400 for full frames, 352×288 for the 176×144 block), Stage 2 is
SwinIR-S x4 on that 2× image (direct branch, `tile_size=640`), and the result
is the **final 8× native output, 2560×1600** (block: 1408×1152).  There is no
downsampling after AI.

Scripts: `run_swinir_after_scalefx2.py`, `analyze_swinir_after_scalefx2.py`.
Outputs: `results/swinir_probe/after_scalefx2/`; preview grids
`compare_after_scalefx2_<stem>.png` (native nearest8 | SFX2 input |
SFX2→Lanczos4x plain interpolation | SFX2→SwinIR-S x4); 1:1 crops
`crop_after_scalefx2_sword_title.png`, `crop_after_scalefx2_cmdj2_roof.png`.
Plain reference at the same 2560×1600 size is `*_sfx2_lanczos4x_ref_x8.png`.

| input | input→output | SwinIR client time | mean abs vs Lanczos8x | pixels>8 | grad ref→out | edge ref→out |
|---|---|---:|---:|---:|---:|---:|
| sword_frame_7040 | 640×400→2560×1600 | 2.155 s | 4.342 | 19.9% | 4.87→5.20 | .085→.105 |
| sword_block_d61 | 352×288→1408×1152 | 1.085 s | 3.412 | 15.7% | 4.20→4.64 | .028→.093 |
| cmdj2_state0050 | 640×400→2560×1600 | 2.152 s | 2.160 | 9.5% | 2.49→2.66 | .050→.054 |
| cmdj2_state0307 | 640×400→2560×1600 | 2.119 s | 2.718 | 12.9% | 2.74→2.97 | .023→.053 |

Visuals: the 8× SwinIR output is visibly crisper/higher-contrast than plain
Lanczos interpolation from the same 2× ScaleFX input — gold title strokes,
stone marbling, roof tiles and leaves gain definition; there is no raw-input
speckle/hallucination and no downscaling.  It is an upsampling-sharpening
pass on already ScaleFX-smoothed content; the extra definition is mostly
edge contrast.  This corrected 2×→4× pipeline is the one to compare if
`ScaleFX 2x -> SwinIR` is the intended 8× HD chain.

## Applied to CMDJ2 block assets (cached compose)

The same chain is now used at block/tile granularity for the 11 v3.1 route
states: 56 unique `(block variant, state palette)` assets generated
(ScaleFX 2× → SwinIR-S x4 → final 8×), then composed into 11 × 2560×1600
state frames through the owner map; 62 state-event requests reused the cache
6 times, and a second run used 0 ComfyUI jobs for all 56 assets.  See
`work/cmdj2/planar_block_assets/HD_AI8.md` and `hd_ai8/`.
