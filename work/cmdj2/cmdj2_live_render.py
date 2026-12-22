"""CMDJ2 live HD renderer — tails HRC_PLANE_BINLOG and writes HD frames.

It reads the planar-VGA snapshots the instrumented rust-dos writes (four
VGA planes + palette + latched start address), reconstructs the 320x200
palette-index frame, then runs the same v3.1 routing + classic dual backend
used offline:

    structure = ScaleFX 9x -> Lanczos 4x
    texture   = masked de-dither (sigma 1.0) -> bicubic 4x, only where the
                v3.1 policy says route=texture
    composite = feathered mask blend

A scene epoch is started when the mean abs RGB difference to the previous
snapshot is > 12 or the size changes.  The v3.1 policy is recomputed on the
epoch frames with a bounded cadence (small epochs get exact final policy;
large epochs are recomputed every few frames on a sliding window of up to 64
frames).  Epochs with fewer than 2 frames render structure-only for now.

Output follows the contract expected by work/rustdos_vram_stream/live_view.py:
    <out_dir>/frames/latest.png      1280x800 HD frame
    <out_dir>/latest.json            metadata incl. icount, palette_id, compose_ms
    <out_dir>/live_summary.json      on exit
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
import time
import traceback
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "work" / "lazy_router"))

from lr import backends as B          # noqa: E402
from lr.policy import build_policy      # noqa: E402

HEADER = struct.Struct("<QIIIIIIHHBBBBI")   # same as run_plane_diff.py
PAL_N = 768
SCALE = 4
SIGMA = 1.0
FEATHER = 0.6
SCENE_DIFF = 12.0
MAX_POLICY_FRAMES = 64


def decode_record(header_bytes: bytes, pal: bytes, vram: bytes) -> dict:
    (ic, cw, ch, sw, sh, start, mask, stride, split, pan, split_pan,
     dac_mask, dac8, psz) = HEADER.unpack_from(header_bytes, 0)
    pal_a = np.frombuffer(pal, dtype=np.uint8).reshape(256, 3).copy()
    v = np.frombuffer(vram, dtype=np.uint8).reshape(4, psz)
    ys = np.arange(sh)[:, None]
    xs = np.arange(sw)[None, :]
    row = np.where(ys < split, start + ys * stride, (ys - split) * stride)
    p = np.where(ys < split, pan, split_pan)
    px = xs + p
    idx = v[px & 3, (row + (px >> 2)) & mask].astype(np.uint8)
    rgb = pal_a[idx.astype(np.int32) & dac_mask]
    if not dac8:
        rgb = np.minimum(255, rgb.astype(np.int32) << 2).astype(np.uint8)
    pid = "pal_" + __import__("hashlib").sha256(
        pal + bytes([dac_mask, dac8])).hexdigest()[:12]
    return {"icount": int(ic), "ms": round(ic / 30000.0, 2), "idx": idx,
            "rgb": rgb.astype(np.uint8), "palette_id": pid, "start_addr": int(start),
            "sw": sw, "sh": sh}


class TailPlanes:
    """Incremental reader for the fixed-record HRC_PLANE_BINLOG binary file."""

    def __init__(self, path: Path):
        self.path = path
        self.pos = 0
        self.buf = bytearray()
        self.n = 0

    def poll(self):
        """Return newly available complete snapshots."""
        try:
            with self.path.open("rb") as f:
                f.seek(self.pos)
                data = f.read()
                self.pos = f.tell()
        except FileNotFoundError:
            return []
        if not data:
            return []
        self.buf += data
        out = []
        buf = self.buf
        at = 0
        n = len(buf)
        while n - at >= HEADER.size:
            vals = HEADER.unpack_from(buf, at)
            psz = vals[-1]
            rec_len = HEADER.size + PAL_N + psz * 4
            if n - at < rec_len:
                break
            hdr = bytes(buf[at:at + HEADER.size])
            pal = bytes(buf[at + HEADER.size:at + HEADER.size + PAL_N])
            vram = bytes(buf[at + HEADER.size + PAL_N:at + rec_len])
            out.append(decode_record(hdr, pal, vram))
            at += rec_len
            self.n += 1
        if at:
            del buf[:at]
        return out


class LiveRouter:
    """Scene epochs + v3.1 policy + cached HD frame output."""

    def __init__(self, out_dir: Path):
        self.out = out_dir
        self.frames_dir = out_dir / "frames"
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        self.prev_rgb = None
        self.epoch_index = -1
        self.epoch_frames = []
        self.epoch_total = 0
        self.policy = None
        self.policy_n = 0
        self.epoch_ms_first = None
        self.pending = None
        self.rendered_ic = None
        self.states = 0
        self.epochs = 0
        self.render_count = 0
        self.last_render_sig = None
        self.last_write = 0.0
        self.t0 = time.time()

    # ---- epoch management ----
    def ingest(self, s):
        rgb = s["rgb"]
        new_epoch = False
        if self.prev_rgb is None:
            new_epoch = True
        elif rgb.shape != self.prev_rgb.shape:
            new_epoch = True
        else:
            d = float(np.abs(rgb.astype(np.int16) - self.prev_rgb.astype(np.int16)).mean())
            if d > SCENE_DIFF:
                new_epoch = True
        if new_epoch:
            self.epoch_index += 1
            self.epochs += 1
            self.epoch_frames = []
            self.epoch_total = 0
            self.policy = None
            self.policy_n = 0
            self.epoch_ms_first = s["ms"]
        self.epoch_frames.append(rgb)
        if len(self.epoch_frames) > MAX_POLICY_FRAMES:
            self.epoch_frames = self.epoch_frames[-MAX_POLICY_FRAMES:]
        self.epoch_total += 1
        self.prev_rgb = rgb
        self.states += 1
        self.pending = s
        self._maybe_policy(s)

    def _maybe_policy(self, s):
        n = self.epoch_total
        # small epochs: recompute on every new frame (cheap, exact final mask)
        # large epochs: every 8 frames on the last 64 frames
        do = False
        if n >= 2 and n <= 8 and n != self.policy_n:
            do = True
        elif n > 8 and n - self.policy_n >= 8:
            do = True
        if not do:
            return
        frames = self.epoch_frames[-MAX_POLICY_FRAMES:]
        t0 = time.time()
        try:
            pol = build_policy(frames)
        except Exception as e:            # never kill live rendering on a policy bug
            print("policy error:", e, flush=True)
            return
        self.policy = pol
        self.policy_n = n
        print(f"policy epoch {self.epoch_index} n={n} mode={pol.mode} eta={pol.eta:.3f} tex={pol.tex_frac:.3f} "
              f"({time.time()-t0:.1f}s)", flush=True)

    # ---- rendering ----
    @staticmethod
    def _save(png: Image.Image, path: Path):
        tmp = path.with_name(".latest.tmp.png")
        png.save(tmp, compress_level=1)
        # Windows: the viewer may still have the previous latest.png open for
        # a few ms (or Virus scanning/Explorer preview may).  os.replace then
        # raises WinError 5.  Retry briefly instead of dying or falling back to
        # a half-written picture.
        last_exc = None
        for _ in range(300):
            try:
                os.replace(tmp, path)
                return
            except PermissionError as e:
                last_exc = e
                time.sleep(0.01)
        raise last_exc

    def render(self, s):
        rgb = s["rgb"]
        H, W = rgb.shape[0] * SCALE, rgb.shape[1] * SCALE
        pol = self.policy
        mode = pol.mode if pol is not None else "uniform"
        mask = pol.mask if (pol is not None and pol.mode == "route") else None
        # A snapshot can be periodically emitted for the same visible result
        # (palette cycling, blink, identical redraw).  Never re-write the
        # viewer's latest.png for an identical (rgb, mode, mask) input.
        hs = hashlib.sha256()
        hs.update(rgb.tobytes())
        hs.update(mode.encode())
        if mask is not None:
            hs.update(mask.tobytes())
        sig = hs.hexdigest()
        if sig == self.last_render_sig:
            self.pending = None
            return
        t0 = time.time()
        # The nearest frame is only a debug artifact / first-paint.  It must
        # never overwrite latest.png after HD exists: doing so made the viewer
        # oscillate between nearest and ScaleFX on a static screen.
        near = Image.fromarray(rgb).resize((W, H), Image.Resampling.NEAREST)
        self._save(near, self.frames_dir / "latest_nearest.png")
        if not (self.frames_dir / "latest.png").exists():
            self._save(near, self.frames_dir / "latest.png")
            self._write_meta(s, "nearest", 0, t0)

        # structure / dual HD
        sfx = B.structure_backend(rgb, SCALE)
        if mask is not None and mask.any():
            tex = B.texture_backend(rgb, mask, SCALE, sigma=SIGMA)
            hd, _ = B.composite(sfx, tex, mask, SCALE, feather=FEATHER)
            out = hd.astype("uint8")
        else:
            out = sfx
        self._save(Image.fromarray(out), self.frames_dir / "latest.png")
        self._write_meta(s, mode, time.time() - t0, t0)
        self.rendered_ic = s["icount"]
        self.render_count += 1
        self.last_render_sig = sig
        self.pending = None

    def _write_meta(self, s, mode, compose_ms, t0):
        meta = {
            "icount": s["icount"], "time_ms": s["ms"], "palette_id": s["palette_id"],
            "compose_ms": round(compose_ms * 1000, 1),
            "mode": mode,
            "epoch": self.epoch_index,
            "epoch_frames": self.epoch_total,
            "frame_size": [int(s["sw"] * SCALE), int(s["sh"] * SCALE)],
            "wall_ms": round((time.time() - t0) * 1000, 1),
        }
        if self.policy is not None:
            meta.update({"eta": round(self.policy.eta, 3),
                         "tex_frac": round(self.policy.tex_frac, 3),
                         "threshold": round(self.policy.threshold, 3)})
        (self.out / "latest.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")

    def flush(self, compose_all=False):
        # coalesce: read all new snapshots, render only latest (unless replay-all)
        if self.pending is not None:
            self.render(self.pending)

    def summary(self):
        return {"states_seen": self.states, "epochs": self.epochs,
                "frames_rendered": self.render_count,
                "elapsed_s": round(time.time() - self.t0, 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--follow", action="store_true")
    ap.add_argument("--idle-seconds", type=float, default=0.5)
    ap.add_argument("--max-seconds", type=float, default=0)
    ap.add_argument("--plane-file", default="planes.bin")
    args = ap.parse_args()

    inp = Path(args.input_dir)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "frames").mkdir(exist_ok=True)
    tail = TailPlanes(inp / args.plane_file)
    eng = LiveRouter(out)
    t0 = time.time()
    last_new = time.time()
    last_seen = 0
    err_log = out / "live_errors.log"
    try:
        while True:
            try:
                snapshots = tail.poll()
                if snapshots:
                    for s in snapshots:
                        eng.ingest(s)
                    last_new = time.time()
                # latest-wins coalescing: all new snapshots update epoch state,
                # then only the newest pending snapshot is rendered.
                if eng.pending is not None:
                    eng.flush()
            except Exception:
                # A transient Windows file handle error must not silently
                # freeze the live view for the rest of the session.
                tb = traceback.format_exc()
                print(tb, flush=True)
                try:
                    with err_log.open("a", encoding="utf-8") as lf:
                        lf.write(tb + "\n")
                except OSError:
                    pass
                eng.pending = None
                time.sleep(0.2)
                continue
            if args.follow:
                if args.max_seconds and time.time() - t0 >= args.max_seconds:
                    break
                time.sleep(0.05)
            else:
                if time.time() - last_new >= args.idle_seconds:
                    break
                time.sleep(0.03)
    except KeyboardInterrupt:
        pass
    finally:
        summary = eng.summary()
        (out / "live_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print("summary", summary, flush=True)


if __name__ == "__main__":
    main()
