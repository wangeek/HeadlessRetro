# EGA/planar frame capture + lazy routing demo

## 1. Instrumentation extension: `HRC_FRAME_BINLOG`

`HRC_VRAM_STREAM` records scalar writes only when mode13 scanout is linear —
sufficient for SWORD, but CMDJ2 switches to planar VGA (`seq_memory_mode=06`) and
RICHW is EGA 640×350 mode16.

Added to the instrumented rust-dos (`D:\Lab\_tools\rust-dos-src\src\main.rs`;
snapshot in `work/rustdos_vram_stream/instrumentation/rust-dos-src/src/main.rs`):

- env `HRC_FRAME_BINLOG=<path>` appends **the composed display RGBA frame**
  whenever it changed (inside the existing `HRC_IMAGE_LOG` block).
- env `HRC_FRAME_MIN_MS` throttles snapshots by emulated ms (30000 cycles/ms);
  unchanged frames are not written.
- binary record: `icount:u64, width:u32, height:u32, rgba_len:u32, rgba`.
- This is **display-level** support (any video mode). It does not yet rebuild
  planar-VRAM memory blocks for variant extraction; that remains separate.

Build succeeded (debug exe 2026-12-21 07:48).

Validation:

- **CMDJ2** direct `GAME.EXE` (work copy AUTOEXEC now `GAME.EXE`): menu at
  ~2 s, Enter → new game at ~3 s, dialogue from ~4 s. With
  `HRC_FRAME_MIN_MS=250`, captured **40 frames** over 0–15.77 s
  (`work/cmdj2/lazy_capture/hrc_frames.bin`, 40.96 MB). Frames are 640×400.
- **RICHW** `RICHVGA.EXE` (EGA 640×350 mode16): captured **9 frames** (first one
  640×400 text, then 8×640×350) in 8.2 MB
  (`work/richw/ega_capture/richw_frames.bin`). `ega_frame_7040.png` shows the
  expected RICHW title screen. EGA support is working at frame level.

## 2. Direct GAME.EXE for CMDJ2

Changed only `work/cmdj2/rustdos/c/AUTOEXEC.BAT` from `PLAY.BAT` to `GAME.EXE`.
That skips the ~4.5-minute `MARK/TITLE` intro: main menu at ~2 s, new game at
~3 s. `direct_game_cmdj2.py` / `capture_cmdj2_lazy_frames.py` use this route.

## 3. Lazy route policy demo

Script: `work/cmdj2/lazy_router_policy_demo.py`, data:
`work/cmdj2/lazy_capture/`.

Logic:

1. Nearest render is the immediate fallback (no AI blocking). The demo exports
   native 320×200 `lazy_nearest_3090.png` (derived from the 640×400 frame by
   nearest pixel sampling).
2. Background accumulates 16×16 `lap_norm` grids over consecutive frames.
3. A scene change is detected by mean abs pixel diff > 12; the accumulation
   buffer resets.
4. Once at least 2 frames of one scene are available, use the temporal median
   lap_norm grid and choose **threshold = median(grid)** (no labels, no game
   specific constant). This is the route policy for that scene.

At frame 3090 ms (scene stable for 2 frames):

- adaptive threshold = 2.5474
- predicted ground fraction 0.50
- against the crude warm-brown color proxy: **accuracy 0.942** (16×16 tiles).
  Proxy is evaluation only; the policy never reads it.
- artifacts: `lazy_router_overlay_3090.png`, `lazy_router_mask_3090.png`,
  `lazy_policy_history.json`

Important limitation found: taking the temporal median over **all 40 frames**
drops proxy accuracy to 0.692, because most frames are dialogue overlays
(different scene) with text. The scene-change reset is therefore mandatory;
multi-frame accumulation is useful only within a stable screen epoch.
After dialogue begins, thresholds jump to ~9.6 (policy re-calibrates for that
screen, but this has not been evaluated for gameplay quality).

## 4. Current interpretation

- EGA/planar capture is no longer a blocker for **frame-level** routing tests.
- The lazy policy with per-scene adaptive median works on the one clean CMDJ2
  town screen checked (94.2% vs proxy), but is still an experiment: one frame,
  color proxy, 16×16 resolution.
- For per-pixel/per-block EGA asset extraction we would still need planar
  VRAM write reconstruction; not done here.
