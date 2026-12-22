"""CMDJ2 live HD renderer — tails HRC_PLANE_BINLOG and writes HD frames.

It reads the planar-VGA snapshots the instrumented rust-dos writes (four
VGA planes + palette + latched start address), reconstructs the 320x200
palette-index frame, then runs the same v3.1 routing + classic dual backend
used offline:

    structure = ScaleFX 9x -> Lanczos 4x
    texture   = masked de-dither (sigma 1.0) -> bicubic 4x, only where the
                v3.1 policy says route=texture
    composite = feathered mask blend

Live composition now goes through the block plan (offline
build_block_assets.py + build_block_hd.py):
  * changed 4-connected 8x8 tile components become block occurrences;
    owner map maps every 8x8 slot to its last block occurrence;
  * each visible block occurrence is rendered to HD (ScaleFX and, inside the
    v3.1 route mask, the de-dither texture branch) and cached by
    (block variant, local colour signature, route-mask hash, backend params);
  * the 1280x800 state HD is assembled strictly from owner map -> block HD
    tiles.  The first state / full-screen changes are one full-screen block
    occurrence (the offline builder called those baseline states instead).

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
from collections import OrderedDict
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
TS = 8
GH, GW = 25, 40
N_SLOTS = GH * GW
HD_CACHE_MAX_BYTES = 384 * 1024 * 1024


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
            "sw": sw, "sh": sh, "pal": pal_a, "dac_mask": int(dac_mask),
            "dac8": int(dac8)}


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


def _connected_components(mask: np.ndarray):
    """4-connected components of a 25x40 changed-tile mask, row-major order."""
    seen = np.zeros_like(mask, bool)
    out = []
    for y, x in zip(*np.where(mask)):
        if seen[y, x]:
            continue
        seen[y, x] = True
        st = [(int(y), int(x))]
        cells = []
        while st:
            cy, cx = st.pop()
            cells.append((cy, cx))
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = cy + dy, cx + dx
                if 0 <= ny < GH and 0 <= nx < GW and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    st.append((ny, nx))
        out.append(cells)
    return out


class OnlineBlockPlan:
    """Online version of work/lazy_router/build_block_assets.py.

    Compared to the offline builder, the live version has no "baseline state":
    the first snapshot (and every full-screen change) becomes one ordinary
    full-screen block occurrence, so after the first snapshot every tile slot
    has an owner.  Other transitions: 4-connected changed tile components are
    merged into blocks, payload = post-state index pixels of the component's
    bbox, identity = mb8_ + sha256("tile8_block_v1|"+u16 tw,th+payload)[:16].
    """

    def __init__(self):
        self.owner = np.full((GH, GW), -1, dtype=np.int32)
        self.occs = []                 # {variant_id, tile_x/y, tile_width/height, event_index}
        self.payloads = {}             # variant_id -> uint8[h*8, w*8]
        self.prev_tiles = None
        self.states = 0

    def ingest(self, s):
        idx = s["idx"]
        if idx.shape != (GH * TS, GW * TS):
            raise ValueError(f"unexpected index shape {idx.shape}")
        t = idx.reshape(GH, TS, GW, TS).transpose(0, 2, 1, 3)
        tiles = t.reshape(GH, GW, TS * TS).copy()
        if self.prev_tiles is None:
            changed = np.ones((GH, GW), dtype=bool)
        else:
            changed = np.any(tiles != self.prev_tiles, axis=2)
        self.prev_tiles = tiles
        self.states += 1
        if not changed.any():
            return 0
        n_events = 0
        for cells in _connected_components(changed):
            ys = [c[0] for c in cells]
            xs = [c[1] for c in cells]
            y0, y1, x0, x1 = min(ys), max(ys), min(xs), max(xs)
            th, tw = y1 - y0 + 1, x1 - x0 + 1
            blob = idx[y0 * TS:(y1 + 1) * TS, x0 * TS:(x1 + 1) * TS].tobytes()
            digest = hashlib.sha256(
                b"tile8_block_v1|" + struct.pack("<HH", tw, th) + blob
            ).hexdigest()
            bid = "mb8_" + digest[:16]
            if bid not in self.payloads:
                self.payloads[bid] = np.frombuffer(blob, dtype=np.uint8).reshape(
                    th * TS, tw * TS).copy()
            ev = len(self.occs)
            self.occs.append({
                "event_index": ev, "variant_id": bid,
                "tile_x": x0, "tile_y": y0, "tile_width": tw, "tile_height": th,
            })
            self.owner[y0:y1 + 1, x0:x1 + 1] = ev
            n_events += 1
        return n_events

    def visible_events(self):
        return np.unique(self.owner)

    def stats(self):
        return {"block_occurrences": len(self.occs),
                "block_variants": len(self.payloads)}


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
        self.plan = OnlineBlockPlan()
        self.hd_cache = OrderedDict()
        self.hd_cache_bytes = 0
        self.hd_hits = 0
        self.hd_misses = 0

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
        self.plan.ingest(s)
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
    def _palette8(s):
        a = s["pal"].astype(np.int32)
        if not s["dac8"]:
            a = np.minimum(255, a << 2)
        return a.astype(np.uint8)

    def _route_grid(self):
        pol = self.policy
        if pol is not None and pol.mode == "route" and pol.cells:
            return np.asarray(pol.cells["final"][:GH, :GW], dtype=bool)
        return np.zeros((GH, GW), dtype=bool)

    @staticmethod
    def _block_colour_sig(payload, pal8, dac_mask, dac8):
        h = hashlib.blake2b(digest_size=12)
        for u in np.unique(payload):
            j = int(u) & dac_mask
            r, g, b = (int(x) for x in pal8[j])
            h.update(bytes((j, r, g, b)))
        h.update(bytes((int(dac8), int(dac_mask))))
        return h.hexdigest()

    def _get_block_hd(self, ev, s, pal8, route):
        q = self.plan.occs[ev]
        bid = q["variant_id"]
        payload = self.plan.payloads[bid]
        y0, x0 = q["tile_y"], q["tile_x"]
        th, tw = q["tile_height"], q["tile_width"]
        mp = route[y0:y0 + th, x0:x0 + tw]
        mask_sha = hashlib.sha256(mp.tobytes()).hexdigest()[:16]
        csig = self._block_colour_sig(payload, pal8, s["dac_mask"], s["dac8"])
        key = hashlib.sha256(
            b"block_hd_live_v1|" + bid.encode() + b"|" + csig.encode() + b"|" +
            mask_sha.encode() + b"|" + f"sfx{SCALE}_dedither{SIGMA}_feather{FEATHER}".encode()
        ).hexdigest()[:24]
        hd = self.hd_cache.get(key)
        if hd is not None:
            self.hd_hits += 1
            self.hd_cache.move_to_end(key)
            return hd
        self.hd_misses += 1
        rgb_block = s["rgb"][y0 * TS:(y0 + th) * TS, x0 * TS:(x0 + tw) * TS]
        sfx = B.structure_backend(rgb_block, SCALE)
        if mp.any():
            mpix = np.repeat(np.repeat(mp, TS, 0), TS, 1)
            tex = B.texture_backend(rgb_block, mpix, SCALE, sigma=SIGMA)
            hd, _ = B.composite(sfx, tex, mpix, SCALE, feather=FEATHER)
            hd = np.asarray(hd, dtype=np.uint8)
        else:
            hd = sfx.astype(np.uint8, copy=False)
        self.hd_cache[key] = hd
        self.hd_cache_bytes += hd.nbytes
        while self.hd_cache_bytes > HD_CACHE_MAX_BYTES and len(self.hd_cache) > 1:
            old_key, old_hd = self.hd_cache.popitem(last=False)
            self.hd_cache_bytes -= old_hd.nbytes
        return hd

    def _compose_block_hd(self, s):
        """Assemble the HD state only from owner map -> block HD tiles."""
        if (self.plan.owner < 0).any():
            raise RuntimeError("block plan has no owner for some slots")
        route = self._route_grid()
        pal8 = self._palette8(s)
        evs = np.unique(self.plan.owner).tolist()
        hd_by_ev = {}
        for ev in evs:
            hd_by_ev[ev] = self._get_block_hd(int(ev), s, pal8, route)
        H, W = s["sh"] * SCALE, s["sw"] * SCALE
        out = np.empty((H, W, 3), dtype=np.uint8)
        for pos, ev in enumerate(self.plan.owner.reshape(-1).tolist()):
            y, x = divmod(pos, GW)
            q = self.plan.occs[ev]
            ry, rx = y - q["tile_y"], x - q["tile_x"]
            hd = hd_by_ev[ev]
            sy = slice(ry * TS * SCALE, (ry + 1) * TS * SCALE)
            sx = slice(rx * TS * SCALE, (rx + 1) * TS * SCALE)
            out[y * TS * SCALE:(y + 1) * TS * SCALE, x * TS * SCALE:(x + 1) * TS * SCALE] = hd[sy, sx]
        return out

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

        # block-plan HD composition: owner map -> block occurrences -> cached
        # block HD tiles.  This is the same composition as offline
        # build_block_hd.py, with the HD key extended to the block's local
        # colour signature (so palette changes do not force re-rendering when
        # the actual colours a block uses are unchanged).
        out = self._compose_block_hd(s)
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
            "visible_blocks": int(len(np.unique(self.plan.owner))),
            "hd_cache_entries": len(self.hd_cache),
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
        out = {"states_seen": self.states, "epochs": self.epochs,
               "frames_rendered": self.render_count,
               "elapsed_s": round(time.time() - self.t0, 1),
               "hd_cache_hits": self.hd_hits, "hd_cache_misses": self.hd_misses,
               "hd_cache_entries": len(self.hd_cache),
               "hd_cache_bytes": int(self.hd_cache_bytes)}
        out.update(self.plan.stats())
        return out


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
