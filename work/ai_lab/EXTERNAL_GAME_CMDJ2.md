# External validation attempt: CMDJ2

> **Update (later):** EGA/planar **frame-level** support has now been added as
> `HRC_FRAME_BINLOG` in the instrumented rust-dos. RICHW EGA mode16 and CMDJ2
> planar gameplay frames were captured successfully. See
> `work/ai_lab/EGA_LAZY_FRAME_ROUTER.md`. The notes below about
> `HRC_VRAM_STREAM` (the mode13-only scalar write stream) remain true — the new
> binlog is display-frame-level, not a planar-VRAM memory block stream.

## Boot findings (work/cmdj2, rust-dos debug server)

- `assets/CMDJ2/PLAY.BAT`: `MARK` → `TITLE SEN` → `START` → main menu in `GAME.EXE`.
- With `--deterministic --cycles 30000`, deterministic start time and dummy video:
  - 0–2 s: `MARK.EXE`, linear mode13 (`seq_memory_mode=0E`, 320×200)
  - 4 s onward: `TITLE.EXE` long intro (~4.5 minutes); from here
    `seq_memory_mode=06` (planar VGA mode), still reporting
    `Graphics320x200` / mode 19.
  - ~270 s: `GAME.EXE` main menu (`screen_late_270000.png`, 640×400 = 2× native).
  - Enter at 270 s → new game starts; at 271 s first in-game screenshot.
    At 272 s and later there is a dialogue waiting on input; we did not advance it.
- State save at menu: `work/cmdj2/rustdos/cmdj2_menu.state`
  (saved just before Enter; to resume navigation without replaying the intro).
- Driver scripts: `work/cmdj2/{probe_cmdj2.py, drive_cmdj2*.py, enter_game_cmdj2.py, menu_advance.py}`.
- First in-game native 320×200 image: `work/cmdj2/cmdj2_native_271000.png`.

## Why the HRC memory stream does not cover CMDJ2 gameplay

The HRC VRAM stream instrumentation only records linear 320×200 mode13 writes.
Once `TITLE.EXE` sets sequencer memory mode `06`, `mode13_scanout_is_linear()`
is false; the stream only contains the first ~2.2 s boot portion (108 KB, 64
records, 12,178 events). `mode13_write_calls` also drops to zero afterward even
though `activity_video_bytes` remains high. So CMDJ2 gameplay writes are planar
VGA and are **not captured** by the existing probe.

The same applies to RICHW (EGA 640×350 mode 16, documented earlier) — not a
linear mode13 target. Cross-game memory-stream validation therefore needs
either a planar-VGA probe extension or a screenshot-only validation path.

## Screenshot-only router sanity check (not ground truth!)

At 271 s, image is 640×400 2×; downsampled to 320×200 (`cmdj2_native_271000.png`).
We built a crude warm-brown proxy mask (`r>g>b`, brightness floors; see
`cmdj2_ground_proxy_271000.png`) and computed lap_norm on 16×16 / 8×8 windows:

| window | pure windows (ground / non) | AUC | fixed SWORD threshold accuracy | per-image median-split accuracy |
|---|---:|---:|---:|---:|
| 16×16 | 101 / 116 | 0.948 | 0.558 (threshold 15.9084) | 0.942 |
| 8×8 | 426 / 497 | 0.887 | 0.684 (threshold 18.3554) | 0.864 |

What this says:

- The **ranking signal** (lap_norm can separate CMDJ2 ground proxy from non-ground)
  survives at 16×16 (AUC 0.948) but the absolute SWORD threshold does **not**
  transfer: the same metric lives on a different scale in CMDJ2.
- Distribution has huge outliers on near-uniform black/void windows because
  `lumvar` is near zero. A robust calibrated threshold/regularized denominator
  is needed. Simple per-image median split works on this screenshot proxy but
  assumes a ~50% split and is not yet a general automatic policy.
- This is only one screenshot and a color proxy — not proof of cross-game router
  generalization.

## Next practical step

1. Keep the 16×16 lap_norm router for SWORD (threshold 15.9) and use 8×8
   refinement (threshold 18.36) for boundary cleanup; 8×8 improved mb_d61
   pixel IoU from 0.759 to 0.872 in cross-block tests.
2. For other games, first add a **threshold calibration / robust normalized
   feature** step; fixed thresholds are not portable.
3. If memory-block extraction is needed for CMDJ2/RICHW, extend the probe for
   planar/EGA framebuffer writes before using variant-level router labels.
