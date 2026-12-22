# CMDJ2 one-click live HD launcher

Double-click **`work\cmdj2\start_live.bat`** (same idea as
`work\rustdos_vram_stream\start_live.bat`).  It opens three windows:

1. **rust-dos (CMDJ2)** — normal real-time emulator window.  It runs
   `work\cmdj2\rustdos\c\GAME.EXE` directly (AUTOEXEC.BAT already loops straight
   to `GAME.EXE`; the original `assets\CMDJ2` is untouched).  Menu: Enter to
   start; arrow keys move; Enter talks; Esc closes the action menu.
2. **CMDJ2 live-view** — the existing `rustdos_vram_stream\live_view.py`
   watching `live_out\frames\latest.png` (1280×800).
3. **CMDJ2 live-render** — minimized console running
   `cmdj2_live_render.py`; tails the plane snapshots, keeps the latest one
   rendered, and writes `latest.png` / `latest.json`.

No debug HTTP server and no deterministic/step capture: this is normal
real-time play.  It is the CMDJ2 analogue of the SWORD launcher.

## What the launcher sets

```
HRC_IMAGE_LOG       = <run>\input\states.jsonl        (required outer HRC hook)
HRC_FRAME_BINLOG    = <run>\input\frames.bin          (needed by shared hook)
HRC_PLANE_BINLOG    = <run>\input\planes.bin           <- live renderer reads this
HRC_FRAME_MIN_MS    = 250
SDL_VIDEO_DRIVER    =                                  (clears, real window)
```

Each run gets a new directory
`work\cmdj2\live_runs\run_<yyyyMMdd_HHmmss>\` with `input\`, `live_out\` and
`run_info.txt`; old runs are not mixed in.  `live_runs/` is git-ignored.

Output contract is the one `live_view.py` already expects:
- `live_out\frames\latest.png` — 1280×800 HD frame
- `live_out\latest.json` — `icount`, `time_ms`, `palette_id`, `compose_ms`,
  `mode` (`route` / `uniform` / `nearest`), epoch, eta/tex stats
- `live_out\live_summary.json` — written when the renderer stops
- Console: `CMDJ2 live-render` window; close live-view when done and Ctrl+C
  or close the renderer console to stop it.

## Live renderer (`cmdj2_live_render.py`)

* Incrementally parses `HRC_PLANE_BINLOG` records (`HEADER` 44 B, palette 768 B,
  4×plane_size VRAM) — partial trailing records are left in a buffer.
* Decodes the palette-index frame from the four VGA planes exactly as
  `run_plane_diff.py` does, then palette→RGB.
* Scene epochs: a new epoch starts when mean abs RGB difference to the previous
  snapshot is > 12 (or size changes).
* Runs v3.1 `build_policy` on epoch frames: small epochs at n=2..8; larger
  epochs every 8 frames on the last 64 frames (so long play does not grow
  memory or take ever longer).  Epochs with fewer than 2 frames stay
  structure-only.
* Rendering (latest-wins coalescing):
  - writes nearest to `frames\latest.png` immediately ("nearest first");
  - structure = ScaleFX 9×→Lanczos 4×; if v3.1 says route, texture = masked
    de-dither → bicubic 4× and feathered composite; writes HD to latest.png;
  - if multiple snapshots arrive during a render, all update epoch state and
    only the newest pending frame is rendered.

Tested on the existing `work\cmdj2\plane_capture\hrc_planes.bin` replay:
308 snapshots ingested, 53 actual epochs (incl. single-frame ones), final
`latest.json`: `mode=route`, `tex_frac=.219`, `icount=1736999993`.  Replay
coalesces to one rendered frame because the file is already complete; live
follow reads new records as they are appended.

## Scope / caveats

* This first live path renders the **full-frame v3.1 route + classic dual
  backend** from plane snapshots.  It does not yet run the offline block-plan
  variant/owner-map composition in real time (that path is in
  `work\lazy_router\build_block_hd.py` and `planar_block_assets\hd\`).
* Live route calibration is necessarily online: short epochs get the exact
  full-epoch policy; long epochs use a sliding 64-frame window recomputed every
  8 frames, so it can differ slightly from an offline full-epoch policy.
* HD output is proxied asynchronously at roughly ScaleFX speed; viewer updates
  at the rate the renderer can produce.  It is not a 60 fps upscaler.
* The SWORD live path uses its memory write stream; CMDJ2 uses the present-time
  4-plane snapshot stream (`HRC_PLANE_BINLOG`) because planar VGA has no
  linear write stream.

## Fixes after first real run (Windows handle + nearest flicker)

Two live-only bugs reported during real play (the offline pipeline was
unaffected):

1. **Live view froze on the start menu after starting a new game.**
   The viewer (`live_view.py`) did `Image.open(p).convert("RGB")` without
   closing the source image, leaving `latest.png` open on Windows while the
   renderer tried `os.replace(tmp, latest.png)`.  That occasionally raised
   `PermissionError: [WinError 5]` and killed the renderer.  The old minimized
   console still showed the traceback (we read it from the console buffer).
   Fixes:
   - `live_view.py`: read with `with Image.open(p) as src: im = src.convert("RGB")`
     so the file handle is closed immediately (benefits the SWORD viewer too);
   - `cmdj2_live_render.py::_save`: retry `os.replace` on `PermissionError`
     for up to 3 s instead of raising;
   - live loop catches unexpected exceptions, logs traceback to
     `<out_dir>/live_errors.log`, skips the failing frame and keeps running.
2. **Static screens flickered between nearest and ScaleFX.**
   On every snapshot we wrote nearest into `latest.png`, then wrote the HD
   result ~1 s later; palette/blink snapshots keep arriving on static menus,
   so the viewer saw each nearest→HD transition again and again.  Fixes:
   - nearest now goes to `frames/latest_nearest.png` (debug artifact);
   - `frames/latest.png` is replaced only by completed HD frames (nearest is
     written there once at first paint only, before any HD exists);
   - identical `(rgb, mode, mask)` inputs (hash signature) are skipped, so
     repeated same-image snapshots do not touch `latest.png` at all.

Restart the launcher to use the fixed scripts.  If an old live-render
window from the failed run is still open, close it before re-running.
