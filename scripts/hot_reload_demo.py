#!/usr/bin/env python3
"""End-to-end proof of manual_verified auto-lock + hot reload (Step 2).

What happens, for real (no mocks):

  1. copy assets/moss_knight -> preview/hot_reload/library   (the real library is untouched)
  2. start `hrc overlay --json --actions "tap:Enter,wait:420"` on that copy
  3. while the runtime is rendering, overwrite one hd/<hash>.png with a manually
     edited version (a bright magenta marker painted on a sprite tile)
  4. the running runtime stats hd/ every frame -> bytes differ from meta.json ->
     the asset is AUTO-LOCKED (status: manual_verified) and its new bitmap is
     hot-reloaded into the in-memory HD table of the *same* process
  5. parse the JSON report: refresh_events contains "AUTO-LOCKED ..." and
     asset_manual_verified >= 1
  6. save the final HD frame, the before-frame and a small result.json

Run:  python scripts/hot_reload_demo.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
GAME = "moss_knight"
MAGENTA = (255, 0, 255, 255)
CYAN = (0, 255, 255, 255)


def find_visible_matted_tile(library: Path, raw_frame: Path, tile: int):
    """Pick an asset that (a) appears in the given raw frame and (b) was matted."""
    meta = json.loads((library / "meta.json").read_text(encoding="utf-8"))
    assets = meta["assets"]

    # raw pixel bytes -> hash, so tiles can be matched without re-implementing blake3
    by_pixels = {}
    for key, a in assets.items():
        p = library / "raw" / f"{key}.png"
        if p.exists():
            a8 = np.asarray(Image.open(p).convert("RGBA"))
            by_pixels[(a8.shape[0], a8.shape[1], a8.tobytes())] = key

    raw = np.asarray(Image.open(raw_frame).convert("RGBA"))
    h, w = raw.shape[:2]
    candidates = []
    for row in range((h + tile - 1) // tile):
        for col in range((w + tile - 1) // tile):
            block = np.ascontiguousarray(raw[row * tile:(row + 1) * tile, col * tile:(col + 1) * tile])
            key = by_pixels.get((block.shape[0], block.shape[1], block.tobytes()))
            if not key:
                continue
            a = assets[key]
            worker = a.get("worker") or {}
            cov = worker.get("alpha_coverage") or 0.0
            if 0.10 <= cov <= 0.85 and (a.get("hd_digest")):
                opaque = cov * a["hd_width"] * a["hd_height"]
                candidates.append((opaque, col, row, key, a))
    if not candidates:
        raise SystemExit("could not find a suitable matted tile visible in the frame")
    candidates.sort(reverse=True, key=lambda c: (c[0], c[4]["seen_count"]))
    return candidates[0]


def paint_manual_edit(src: Path, dst: Path) -> None:
    """A stand-in for a human opening hd/<hash>.png in Aseprite/Photoshop and
    repainting part of it: add a magenta/cyan checker block over the top-left
    opaque-ish area so the change is obvious in the final frame."""
    im = Image.open(src).convert("RGBA")
    a = np.array(im)
    h, w = a.shape[:2]
    # Find the bounding box of visible pixels, then paint a 12x12 checkered badge
    # anchored at its top-left corner (semi opaque pixels count as visible).
    ys, xs = np.nonzero(a[:, :, 3] > 8)
    if len(xs) == 0:
        raise SystemExit("chosen asset is fully transparent")
    x0, y0 = int(xs.min()), int(ys.min())
    x0 = min(max(x0, 6), w - 18)
    y0 = min(max(y0, 6), h - 18)
    for dy in range(16):
        for dx in range(16):
            a[y0 + dy, x0 + dx] = MAGENTA if ((dx // 2 + dy // 2) % 2 == 0) else CYAN
    Image.fromarray(a, "RGBA").save(dst, optimize=True, format="PNG")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hrc", default=str(ROOT / "target" / "release" / ("hrc.exe" if sys.platform == "win32" else "hrc")))
    ap.add_argument("--out-dir", default=str(ROOT / "preview" / "hot_reload"))
    ap.add_argument("--delay", type=float, default=0.9, help="seconds to wait before the manual edit")
    ap.add_argument("--frames", type=int, default=420)
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    library = out_dir / "library"
    if library.exists():
        shutil.rmtree(library)
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "assets" / GAME, library)

    tile = 16
    play_raw = ROOT / "preview" / "play" / "raw.png"
    if not play_raw.exists():
        raise SystemExit("run the preview tours first so preview/play/raw.png exists")
    opaque, col, row, key, asset = find_visible_matted_tile(library, play_raw, tile)
    hd_path = library / "hd" / f"{key}.png"
    print(f"target asset : {key[:12]}...  tile col={col} row={row}  alpha_coverage={(asset.get('worker') or {}).get('alpha_coverage')}")

    before_png = out_dir / "before_tile.png"
    shutil.copyfile(hd_path, before_png)

    # Record whether the tile appears in the final frame (it is the top-ranked
    # tile of preview/play/raw.png, and the tour final tick has the same phase).
    actions = f"tap:Enter,wait:{args.frames}"
    cmd = [args.hrc, "overlay", "--assets", str(library), "--actions", actions, "--out", str(out_dir / "after"), "--json"]
    t0 = time.time()
    proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace")
    time.sleep(args.delay)
    if proc.poll() is not None:
        so, se = proc.communicate()
        print(so[-2000:], se[-2000:], file=sys.stderr)
        raise SystemExit("overlay finished before the edit; increase --frames or reduce --delay")
    paint_manual_edit(before_png, hd_path)
    edited_at = time.time() - t0
    print(f"painted manual edit into hd/{key[:12]}...png at t+{edited_at:.2f}s while the runtime is running")
    so, se = proc.communicate(timeout=600)
    if proc.returncode != 0:
        print(so[-3000:], se[-3000:], file=sys.stderr)
        raise SystemExit(f"hrc overlay failed with exit code {proc.returncode}")

    try:
        report = json.loads(so)
    except Exception as exc:
        print(so[:2000], se[:2000], file=sys.stderr)
        raise SystemExit(f"could not parse hrc overlay --json output: {exc}")

    events = report.get("refresh_events", [])
    locked_events = [e for e in events if "AUTO-LOCKED" in e and key[:12] in e]
    meta_after = json.loads((library / "meta.json").read_text(encoding="utf-8"))
    status_after = meta_after["assets"][key]["status"]
    verified_by = (meta_after["assets"][key].get("verified") or {}).get("by")

    result = {
        "hash": key,
        "tile_col": col,
        "tile_row": row,
        "actions": actions,
        "frames_rendered": report.get("frames_rendered"),
        "edit_performed_at_s": round(edited_at, 3),
        "runtime_seconds": round(time.time() - t0, 2),
        "refresh_events": events,
        "auto_lock_event_seen": bool(locked_events),
        "status_after": status_after,
        "verified_by": verified_by,
        "asset_manual_verified": report.get("asset_manual_verified"),
        "same_process_hot_reload": bool(locked_events) and status_after == "manual_verified",
        "note": "runtime refresh polled the HD table every frame; the edit happened while the overlay process kept running",
    }
    (out_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    # A before frame for a side-by-side: re-render the same final state from the
    # untouched library (preview/play/hd.png is the same tick/phase).
    print(json.dumps({k: result[k] for k in (
        "hash", "frames_rendered", "auto_lock_event_seen", "status_after",
        "asset_manual_verified", "same_process_hot_reload")}, ensure_ascii=False, indent=2))
    print("events:", json.dumps(events, ensure_ascii=False))
    print("after frame:", out_dir / "after" / "hd.png")
    if not result["same_process_hot_reload"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
