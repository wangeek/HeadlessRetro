"""Live incremental renderer: environment-variable files -> block-HD PNGs.

It does NOT launch rust-dos, use the debug HTTP API, take screenshots, or read
the game window. It only tails the append-only files the instrumented emulator
writes because the user set HRC_* environment variables:

  HRC_IMAGE_LOG      -> <prefix>.jsonl
  HRC_VRAM_STREAM    -> <prefix>_vram.bin
  HRC_PALETTE_BINLOG -> <prefix>_palette.bin
  HRC_CONTENT_DUMP   -> content/*.bin

The engine keeps the same memory-block semantics as the offline batch:
catalog variants (content+mask identity), last-writer owner map, block HD cache,
and full-screen linear sequences.  It then composes 2880x1800 frames from the
visible block HD layers and writes them atomically for live_view.py to watch.

This is a prototype "live" path: it processes catalog/owner incrementally and
composes from HD caches; it is not a full-frame ScaleFX shortcut.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import struct
import subprocess
import sys
import time
import zlib
from collections import OrderedDict
from pathlib import Path

import numpy as np
from PIL import Image

import build_memory_assets as bma

# Reuse the offline per-state block extractors over the whole session rather
# than the 6000-13500 ms experimental window.
bma.WINDOW_START = 0
bma.WINDOW_END = 1 << 62

W, H = 320, 200
SCALE = 9
SCALEFX = (
    Path(__file__).resolve().parent.parent
    / "upscale_methods"
    / "scalefx-rs"
    / "target"
    / "release"
    / "scalefx-rs.exe"
)


def sha(*parts: bytes) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p)
    return h.hexdigest()


class TailLines:
    def __init__(self, path: Path):
        self.path = path
        self.pos = 0
        self.partial = b""

    def poll(self):
        try:
            with self.path.open("rb") as f:
                f.seek(self.pos)
                data = f.read()
                self.pos = f.tell()
        except FileNotFoundError:
            return []
        if not data:
            return []
        buf = self.partial + data
        lines = buf.split(b"\n")
        self.partial = lines.pop()
        return [l.strip() for l in lines if l.strip()]


class TailStream:
    """Incremental parser for HRC_VRAM_STREAM binary records."""

    def __init__(self, path: Path):
        self.path = path
        self.pos = 0
        self.buf = b""

    @staticmethod
    def _parse_from(buf: bytes):
        if len(buf) < 12:
            return None, None
        ic, n = struct.unpack_from("<QI", buf, 0)
        p = 12
        ev = []
        for _ in range(n):
            if p >= len(buf):
                return None, None
            tag = buf[p]
            p += 1
            if tag == 1:
                if p + 5 > len(buf):
                    return None, None
                off = struct.unpack_from("<I", buf, p)[0]
                p += 4
                val = buf[p]
                p += 1
                ev.append((1, off, val))
            elif tag == 2:
                if p + 24 > len(buf):
                    return None, None
                src, dst, ln, h = struct.unpack_from("<QIIQ", buf, p)
                p += 24
                ev.append((2, src, dst, ln, h))
            elif tag == 3:
                if p + 17 > len(buf):
                    return None, None
                off, ln = struct.unpack_from("<II", buf, p)
                p += 8
                unit = buf[p]
                p += 1
                value = struct.unpack_from("<I", buf, p)[0]
                p += 4
                ev.append((3, off, ln, unit, value))
            else:
                raise ValueError(f"unknown stream op tag {tag}")
        return (ic, ev), p

    def poll(self):
        try:
            with self.path.open("rb") as f:
                f.seek(self.pos)
                data = f.read()
                self.pos = f.tell()
        except FileNotFoundError:
            return []
        if data:
            self.buf += data
        out = []
        while True:
            rec, used = self._parse_from(self.buf)
            if rec is None:
                break
            out.append(rec)
            self.buf = self.buf[used:]
        return out


class TailPalette:
    REC = 777

    def __init__(self, path: Path):
        self.path = path
        self.pos = 0
        self.buf = b""

    def poll(self):
        try:
            with self.path.open("rb") as f:
                f.seek(self.pos)
                data = f.read()
                self.pos = f.tell()
        except FileNotFoundError:
            return []
        if data:
            self.buf += data
        out = []
        while len(self.buf) >= self.REC:
            rec = self.buf[: self.REC]
            self.buf = self.buf[self.REC :]
            (ic,) = struct.unpack_from("<Q", rec, 0)
            dac8 = rec[8]
            raw = rec[9:777]
            pid = "pal_" + hashlib.sha256(bytes([dac8]) + raw).hexdigest()[:12]
            out.append({"icount": ic, "dac8": dac8, "raw": raw, "id": pid})
        return out


def color_lut(pal):
    rgb = bma.palette_rgb(pal["raw"], pal["dac8"])
    return np.frombuffer(rgb, dtype=np.uint8).reshape(256, 3)


class LiveEngine:
    def __init__(self, input_dir: Path, prefix: str, out_dir: Path, seed_root: Path | None = None):
        self.input_dir = input_dir
        self.out_dir = out_dir
        if prefix:
            self.states_path = input_dir / (prefix + ".jsonl")
            self.stream_path = input_dir / (prefix + "_vram.bin")
            self.palette_path = input_dir / (prefix + "_palette.bin")
        else:
            self.states_path = input_dir / "states.jsonl"
            self.stream_path = input_dir / "vram.bin"
            self.palette_path = input_dir / "palette.bin"
        self.content = bma.SourceContent(input_dir / "content")

        self.t_states = TailLines(self.states_path)
        self.t_stream = TailStream(self.stream_path)
        self.t_palette = TailPalette(self.palette_path)

        self.rows = []
        self.row_pos = 0
        self.seen_ic = set()
        self.stream_by_ic = {}
        self.pal_rows = []
        self.pal_pos = 0
        self.current_palette = None
        self.current_palette_id = None

        self.variants = {}
        self.variant_keys = {}
        self.occurrences = []
        self.owner = np.full((H, W), -1, dtype=np.int32)
        self.occ_to_seq = {}
        self.sequences = {}
        self.pending_seq = None
        self.seq_gen = 0
        self.seq_hd_paths = {}
        self.hd_paths = {}

        self.hd_cache = OrderedDict()
        self.hd_cache_limit = 24
        self.canvas = None
        self.canvas_pid = None
        self.display_owner = None
        self.display_seq_gen = 0
        self.display_pid = None
        self.pending_display_ic = None
        self.compose_all = False
        self.frames = 0
        self.states_seen = 0
        self.states_graphics = 0
        self.frames_dir = out_dir / "frames"
        self.cat_dir = out_dir / "catalog"
        self.hd_dir = out_dir / "hd_cache"
        self.native_dir = out_dir / "native_rgba"
        for d in (self.frames_dir, self.cat_dir, self.hd_dir, self.native_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.variants_log = (self.cat_dir / "variants.jsonl").open("w", encoding="utf-8")
        self.occ_log = (self.cat_dir / "occurrences.jsonl").open("w", encoding="utf-8")
        self.frame_log = (out_dir / "live_index.jsonl").open("w", encoding="utf-8")
        self.owner_dir = out_dir / "owners"
        self.owner_dir.mkdir(exist_ok=True)

        self.seed_block_hd = {}
        self.seed_seq_hd = {}
        if seed_root is not None:
            self._load_seed(seed_root)

    def _load_seed(self, root: Path):
        for p in (root / "memory_assets" / "hd_renders.jsonl",):
            if p.exists():
                for line in p.open(encoding="utf-8"):
                    if not line.strip():
                        continue
                    r = json.loads(line)
                    self.seed_block_hd[(r["variant_id"], r["palette_id"])] = root / "memory_assets" / r["path"]
        p = root / "screen_sequences" / "hd_renders.jsonl"
        if p.exists():
            for line in p.open(encoding="utf-8"):
                if line.strip():
                    r = json.loads(line)
                    self.seed_seq_hd[(r["target_id"], r["palette_id"])] = root / "screen_sequences" / r["path"]

    # ── palettes ─────────────────────────────────────────────────────────────
    def poll_palettes(self):
        self.pal_rows.extend(self.t_palette.poll())

    def advance_palettes(self, up_to: int):
        while self.pal_pos < len(self.pal_rows) and self.pal_rows[self.pal_pos]["icount"] <= up_to:
            p = self.pal_rows[self.pal_pos]
            self.pal_pos += 1
            self.current_palette = p
            self.current_palette_id = p["id"]

    def palette_by_id(self, pid):
        for p in self.pal_rows:
            if p["id"] == pid:
                return p
        return None

    # ── catalog primitives ───────────────────────────────────────────────────
    def _new_variant(self, variant):
        vid = variant["variant_id"]
        if vid in self.variants:
            return self.variants[vid]
        self.variants[vid] = variant
        self.variant_keys[(variant["shape"], variant["block_hash"])] = vid
        if variant["shape"] == "rect":
            b = struct.pack("<HH", variant["width"], variant["height"]) + variant["mask"] + variant["payload"]
            (self.cat_dir / "native_index").mkdir(exist_ok=True)
            (self.cat_dir / "native_index" / f"{vid}.bin").write_bytes(b)
        elif variant["shape"] == "write8":
            b = struct.pack("<HH", variant["width"], variant["height"]) + variant["mask"] + variant["payload"]
            (self.cat_dir / "native_index").mkdir(exist_ok=True)
            (self.cat_dir / "native_index" / f"{vid}.bin").write_bytes(b)
        row = {k: variant[k] for k in (
            "variant_id", "block_hash", "shape", "width", "height",
            "total_pixels", "covered_pixels", "fill_ratio",
            "mask_sha256", "payload_sha256",
        )}
        self.variants_log.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.variants_log.flush()
        return variant

    def _ingest_occ(self, o, icount, palette_id):
        """Turn a per-state block object from build_memory_assets into catalog records."""
        k = o["kind"]
        if k == "rect":
            W_, H_ = o["W"], o["H"]
            payload = bytearray(W_ * H_)
            mask = bytearray(W_ * H_)
            for r, segs in o["row_data"].items():
                for c, s, ln, h in segs:
                    data = self.content.get(h, ln)
                    base = r * W_ + c
                    for q, val in enumerate(data):
                        payload[base + q] = val
                        mask[base + q] = 1
            maskb = bytes(mask)
            payloadb = bytes(payload)
            full = sha(b"HRC-MEMORY-RECT-v1\0", struct.pack("<HH", W_, H_), maskb, payloadb)
            shapes = "rect"
            mask_sha = sha(b"HRC-MEMORY-MASK-v1\0", maskb)
            total = W_ * H_
            covered = sum(mask)
            fill = covered / total
            payload_sha = sha(payloadb)
            variant = {
                "variant_id": "mb_" + full[:12], "block_hash": full, "shape": shapes,
                "width": W_, "height": H_, "total_pixels": total,
                "covered_pixels": covered, "fill_ratio": fill,
                "mask_sha256": mask_sha, "payload_sha256": payload_sha,
                "payload": payloadb, "mask": maskb,
            }
            occ = {
                "occurrence_index": len(self.occurrences), "icount": icount, "shape": k,
                "variant_id": variant["variant_id"], "src_base": o["src_base"],
                "dest_x": o["x0"], "dest_y": o["y0"],
                "dest_width": W_, "dest_height": H_,
                "dest_bbox": [o["x0"], o["y0"], o["x0"] + W_ - 1, o["y0"] + H_ - 1],
                "covered_pixels": covered, "total_pixels": total,
                "copy_ops": o["ops"], "palette_id": palette_id,
            }
        elif k == "linear":
            data = b"".join(self.content.get(h, ln) for _, _, _, ln, h in o["chain"])
            full = sha(b"HRC-MEMORY-LINEAR-v1\0", struct.pack("<I", len(data)), data)
            variant = {
                "variant_id": "mb_" + full[:12], "block_hash": full, "shape": "linear",
                "width": None, "height": None, "total_pixels": None,
                "covered_pixels": len(data), "fill_ratio": None,
                "mask_sha256": None, "payload_sha256": sha(data),
                "payload": data, "mask": None,
            }
            occ = {
                "occurrence_index": len(self.occurrences), "icount": icount, "shape": k,
                "variant_id": variant["variant_id"], "src_base": o["src_base"],
                "dest_start": o["dst_start"], "length": o["len"],
                "dest_span_linear": [o["dst_start"], o["dst_start"] + o["len"] - 1],
                "copy_ops": o["ops"], "palette_id": palette_id,
            }
        else:  # write8
            W_, H_ = o["W"], o["H"]
            maskb = bytes(o["mask"])
            payloadb = bytes(o["payload"])
            full = o["fullhash"]
            variant = {
                "variant_id": "mb_" + full[:12], "block_hash": full, "shape": "write8",
                "width": W_, "height": H_, "total_pixels": W_ * H_,
                "covered_pixels": sum(maskb), "fill_ratio": sum(maskb) / (W_ * H_),
                "mask_sha256": sha(b"HRC-MEMORY-MASK-v1\0", maskb),
                "payload_sha256": sha(payloadb),
                "payload": payloadb, "mask": maskb,
            }
            occ = {
                "occurrence_index": len(self.occurrences), "icount": icount, "shape": k,
                "variant_id": variant["variant_id"], "dest_x": o["x0"], "dest_y": o["y0"],
                "dest_width": W_, "dest_height": H_,
                "dest_bbox": [o["x0"], o["y0"], o["x0"] + W_ - 1, o["y0"] + H_ - 1],
                "covered_pixels": sum(maskb), "total_pixels": W_ * H_,
                "write_ops": o["write_ops"], "palette_id": palette_id,
            }
        self._new_variant(variant)
        self.occurrences.append(occ)
        self.occ_log.write(json.dumps(occ, ensure_ascii=False) + "\n")
        self.occ_log.flush()
        o["_occurrence_index"] = occ["occurrence_index"]
        o["variant_id"] = variant["variant_id"]
        return variant["shape"], variant["variant_id"]

    # ── HD generation ────────────────────────────────────────────────────────
    def _hd_array(self, path: Path):
        key = str(path)
        if key in self.hd_cache:
            self.hd_cache.move_to_end(key)
            return self.hd_cache[key]
        arr = np.array(Image.open(path).convert("RGB"))
        self.hd_cache[key] = arr
        if len(self.hd_cache) > self.hd_cache_limit:
            self.hd_cache.popitem(last=False)
        return arr

    def ensure_block_hd(self, vid, pid):
        k = (vid, pid)
        if k in self.seed_block_hd and self.seed_block_hd[k].exists():
            return self.seed_block_hd[k]
        if k in self.hd_paths:
            return self.hd_paths[k]
        v = self.variants[vid]
        if v["shape"] not in ("rect", "write8"):
            raise ValueError("ensure_block_hd on non-rect")
        png = self.native_dir / f"{vid}__{pid}.png"
        hd = self.hd_dir / f"{vid}__{pid}.png"
        if hd.exists():
            self.hd_paths[k] = hd
            return hd
        pal = self.palette_by_id(pid)
        assert pal is not None
        W_, H_ = v["width"], v["height"]
        rgb = bma.palette_rgb(pal["raw"], pal["dac8"])
        rgba = bytearray(W_ * H_ * 4)
        for i in range(W_ * H_):
            if v["mask"][i]:
                b = v["payload"][i] * 3
                rgba[i * 4 : i * 4 + 3] = rgb[b : b + 3]
                rgba[i * 4 + 3] = 255
        Image.frombytes("RGBA", (W_, H_), bytes(rgba)).save(png)
        proc = subprocess.run([str(SCALEFX), str(png), str(hd)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if proc.returncode != 0 or not hd.exists():
            raise RuntimeError(f"ScaleFX failed {vid}/{pid}: {proc.stderr[:300]!r}")
        self.hd_paths[k] = hd
        return hd

    def ensure_sequence_hd(self, sid, pid):
        k = (sid, pid)
        if k in self.seed_seq_hd and self.seed_seq_hd[k].exists():
            return self.seed_seq_hd[k]
        if k in self.seq_hd_paths:
            return self.seq_hd_paths[k]
        seq = self.sequences[sid]
        png = self.native_dir / f"{sid}__{pid}.png"
        hd = self.hd_dir / f"{sid}__{pid}.png"
        if hd.exists():
            self.seq_hd_paths[k] = hd
            return hd
        pal = self.palette_by_id(pid)
        assert pal is not None
        rgb = bma.palette_rgb(pal["raw"], pal["dac8"])
        payload = seq["payload"]
        rgba = bytearray(W * H * 4)
        for i, b in enumerate(payload):
            rgba[i * 4 : i * 4 + 3] = rgb[b * 3 : b * 3 + 3]
            rgba[i * 4 + 3] = 255
        Image.frombytes("RGBA", (W, H), bytes(rgba)).save(png)
        proc = subprocess.run([str(SCALEFX), str(png), str(hd)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if proc.returncode != 0 or not hd.exists():
            raise RuntimeError(f"ScaleFX seq failed {sid}/{pid}: {proc.stderr[:300]!r}")
        self.seq_hd_paths[k] = hd
        return hd

    # ── sequences ────────────────────────────────────────────────────────────
    def _feed_linear_sequence(self, lin_occs):
        for o in sorted(lin_occs, key=lambda x: x["dst_start"]):
            start, length = o["dst_start"], o["len"]
            oid = o["_occurrence_index"]
            v = self.variants[o["variant_id"]]
            payload = v["payload"]
            if self.pending_seq is None:
                if start != 0:
                    continue
                self.pending_seq = {"parts": [], "end": 0, "start_ic": o["icount"]}
            elif start != self.pending_seq["end"]:
                # Keep the pending list intact; a non-contiguous linear block is
                # not part of this screen sequence (it may start a new one).
                if start == 0:
                    # A new screen sequence begins; close (drop incomplete) old pending.
                    self.pending_seq = {"parts": [], "end": 0, "start_ic": o["icount"]}
                else:
                    continue
            self.pending_seq["parts"].append(oid)
            self.pending_seq["end"] += length
            if self.pending_seq["end"] == W * H:
                ids = list(self.pending_seq["parts"])
                payload_all = b"".join(self.variants[self.occurrences[i]["variant_id"]]["payload"] for i in ids)
                if len(payload_all) != W * H:
                    raise ValueError("sequence payload size mismatch")
                h = sha(b"HRC-LINEAR-SCREEN-v1\0", struct.pack("<HH", W, H), payload_all)
                sid = "seq_" + h[:12]
                if sid not in self.sequences:
                    self.sequences[sid] = {
                        "sequence_id": sid, "sequence_hash": h,
                        "width": W, "height": H, "payload": payload_all,
                        "occurrence_indices": [], "first_icount": self.occurrences[ids[0]]["icount"],
                        "last_icount": self.occurrences[ids[-1]]["icount"],
                    }
                self.sequences[sid]["occurrence_indices"].extend(ids)
                self.sequences[sid]["last_icount"] = max(
                    self.sequences[sid]["last_icount"], self.occurrences[ids[-1]]["icount"]
                )
                for i in ids:
                    self.occ_to_seq[i] = sid
                self.pending_seq = None
                self.seq_gen += 1

    # ── per-state ingest ─────────────────────────────────────────────────────
    def ingest_state(self, row, events):
        ic = row["icount"]
        pid = self.current_palette_id
        if pid is None:
            return
        self.states_graphics += 1
        # Per-state copy-block extraction: reuse the same parser as the batch.
        copy_occs = bma.build_blocks({ic: events}, self.content)
        write_occs = bma.build_write8_overlays({ic: events})

        c_info = []
        w_info = []
        for o in copy_occs:
            _, vid = self._ingest_occ(o, ic, pid)
            c_info.append(o)
        for o in write_occs:
            _, vid = self._ingest_occ(o, ic, pid)
            w_info.append(o)

        # Event -> occurrence mapping and last-writer owner update.
        ci = 0
        crem = c_info[0]["ops"] if c_info else 0
        wrem = w_info[0]["write_ops"] if w_info else 0
        w_occ = w_info[0]["_occurrence_index"] if w_info else None
        for e in events:
            if e[0] == 1:
                if w_occ is None:
                    raise ValueError(f"state {ic}: Store8 with no write8 occurrence")
                self.owner[e[1] // W, e[1] % W] = w_occ
                wrem -= 1
            elif e[0] == 2:
                if ci >= len(c_info):
                    raise ValueError(f"state {ic}: Copy with no copy occurrence")
                o = c_info[ci]
                oi = o["_occurrence_index"]
                _, src, dst, ln, h = e
                flat = self.owner.reshape(-1)
                flat[dst : dst + ln] = oi
                crem -= 1
                if crem == 0:
                    ci += 1
                    crem = c_info[ci]["ops"] if ci < len(c_info) else 0
            elif e[0] == 3:
                _, off, ln, unit, val = e
                pat = val.to_bytes(4, "little")[:unit]
                for q in range(ln):
                    self.owner[(off + q) // W, (off + q) % W] = w_occ
            else:
                raise ValueError("bad event")
        if ci != len(c_info) or (w_info and wrem != 0):
            raise ValueError(f"state {ic}: event/occurrence mapping mismatch ci={ci}/{len(c_info)} wrem={wrem}")
        self._feed_linear_sequence([o for o in c_info if o["kind"] == "linear"])

    # ── composition from visible HD layers ───────────────────────────────────
    def compose(self, icount, pid):
        counts = np.bincount(self.owner.reshape(-1) + 1, minlength=len(self.occurrences) + 1)
        unowned = int(counts[0])
        counts[0] = 0
        canvas = np.zeros((H * SCALE, W * SCALE, 3), dtype=np.uint8)
        painted = np.zeros((H, W), dtype=bool)

        # linear layers grouped by completed sequence (pending linear stays unpainted)
        seq_ids = collections.defaultdict(list)
        other = []
        for oi, n in enumerate(counts):
            if n == 0:
                continue
            occ = self.occurrences[oi - 1]
            if occ["shape"] == "linear":
                sid = self.occ_to_seq.get(oi - 1)
                if sid is not None:
                    seq_ids[sid].append(oi - 1)
                continue
            other.append(oi - 1)

        for sid, ids in seq_ids.items():
            hdp = self.ensure_sequence_hd(sid, pid)
            arr = self._hd_array(hdp)
            mask = np.isin(self.owner, np.array(ids, dtype=np.int32))
            wanted = sum(int(counts[i + 1]) for i in ids)
            if int(mask.sum()) != wanted:
                raise ValueError("sequence mask count mismatch")
            m9 = np.repeat(np.repeat(mask, SCALE, axis=0), SCALE, axis=1)
            canvas[m9] = arr[m9]
            painted |= mask

        for oi in other:
            occ = self.occurrences[oi]
            v = self.variants[occ["variant_id"]]
            if v["shape"] not in ("rect", "write8"):
                continue
            x0, y0 = occ["dest_x"], occ["dest_y"]
            w, h = occ["dest_width"], occ["dest_height"]
            mask = self.owner == oi
            if not mask.any():
                continue
            hdp = self.ensure_block_hd(occ["variant_id"], pid)
            arr = self._hd_array(hdp)
            sub = mask[y0 : y0 + h, x0 : x0 + w]
            m9 = np.repeat(np.repeat(sub, SCALE, axis=0), SCALE, axis=1)
            patch = arr[: h * SCALE, : w * SCALE, :3]
            canvas[y0 * SCALE : (y0 + h) * SCALE, x0 * SCALE : (x0 + w) * SCALE][m9] = patch[m9]
            painted[y0 : y0 + h, x0 : x0 + w] |= sub

        pending = int(((self.owner >= 0) & (~painted)).sum())
        return canvas, {
            "icount": icount, "palette_id": pid,
            "unowned_pixels": unowned,
            "visible_owner_count": int(sum(1 for n in counts if n > 0)),
            "painted_pixels": int(painted.sum()),
            "pending_linear_pixels": pending,
            "hidden_owner_count": int(len(self.occurrences) - sum(1 for n in counts if n > 0)),
        }

    def owner_stats(self, icount, pid):
        counts = np.bincount(self.owner.reshape(-1) + 1, minlength=len(self.occurrences) + 1)
        unowned = int(counts[0])
        visible = int(np.count_nonzero(counts[1:]))
        pending = 0
        for oi, occ in enumerate(self.occurrences):
            if counts[oi + 1] and occ["shape"] == "linear" and oi not in self.occ_to_seq:
                pending += int(counts[oi + 1])
        return {
            "icount": icount, "palette_id": pid,
            "unowned_pixels": unowned,
            "visible_owner_count": visible,
            "painted_pixels": W * H - unowned - pending,
            "pending_linear_pixels": pending,
            "hidden_owner_count": len(self.occurrences) - visible,
        }

    def update_canvas(self, icount, pid, prev_owner, seq_gen_before):
        """Incremental tile update: reuse old 2880x1800 canvas except changed owner tiles."""
        if self.canvas is None or pid != self.canvas_pid or self.seq_gen != seq_gen_before:
            canvas, _ = self.compose(icount, pid)
            self.canvas = canvas
            self.canvas_pid = pid
            return canvas, self.owner_stats(icount, pid)

        changed = self.owner != prev_owner
        if changed.any():
            canvas = self.canvas
            vals = np.unique(self.owner[changed]).tolist()
            seq_groups = collections.defaultdict(list)
            others = []
            for v in vals:
                if v < 0:
                    continue
                occ = self.occurrences[v]
                if occ["shape"] == "linear":
                    sid = self.occ_to_seq.get(v)
                    if sid is not None:
                        seq_groups[sid].append(v)
                else:
                    others.append(v)

            for sid, ids in seq_groups.items():
                m = changed & np.isin(self.owner, np.array(ids, dtype=np.int32))
                if not m.any():
                    continue
                arr = self._hd_array(self.ensure_sequence_hd(sid, pid))
                m9 = np.repeat(np.repeat(m, SCALE, axis=0), SCALE, axis=1)
                canvas[m9] = arr[m9]

            for oi in others:
                m = changed & (self.owner == oi)
                if not m.any():
                    continue
                occ = self.occurrences[oi]
                v = self.variants[occ["variant_id"]]
                if v["shape"] not in ("rect", "write8"):
                    continue
                x0, y0 = occ["dest_x"], occ["dest_y"]
                w, h = occ["dest_width"], occ["dest_height"]
                sub = m[y0 : y0 + h, x0 : x0 + w]
                arr = self._hd_array(self.ensure_block_hd(occ["variant_id"], pid))
                m9 = np.repeat(np.repeat(sub, SCALE, axis=0), SCALE, axis=1)
                patch = arr[: h * SCALE, : w * SCALE, :3]
                canvas[y0 * SCALE : (y0 + h) * SCALE, x0 * SCALE : (x0 + w) * SCALE][m9] = patch[m9]

            bad = changed & (self.owner < 0)
            if bad.any():
                b9 = np.repeat(np.repeat(bad, SCALE, axis=0), SCALE, axis=1)
                canvas[b9] = 0

        return self.canvas, self.owner_stats(icount, pid)

    # ── main loop helper ─────────────────────────────────────────────────────
    def _render_latest(self, icount):
        if self.current_palette_id is None:
            return False
        t0 = time.perf_counter()
        canvas, stats = self.update_canvas(
            icount, self.current_palette_id, self.display_owner, self.display_seq_gen
        )
        out = self.frames_dir / f"frame_{icount}__{self.current_palette_id}.png"
        tmp = self.frames_dir / ".latest.tmp.png"
        Image.fromarray(canvas).save(tmp, compress_level=1)
        os.replace(tmp, self.frames_dir / "latest.png")
        if out.exists():
            out.unlink()
        try:
            os.link(self.frames_dir / "latest.png", out)
        except OSError:
            Image.fromarray(canvas).save(out, compress_level=1)
        # owner map and plan summary for audit / validation
        owner_raw = struct.pack(
            "<" + "h" * (W * H), *[int(x) + 1 for x in self.owner.reshape(-1)]
        )
        (self.owner_dir / f"{icount}.i16.z").write_bytes(zlib.compress(owner_raw, 6))
        stats2 = dict(stats)
        stats2.update(
            {"file": out.name, "compose_ms": round((time.perf_counter() - t0) * 1000, 1)}
        )
        self.frame_log.write(json.dumps(stats2, ensure_ascii=False) + "\n")
        self.frame_log.flush()
        (self.out_dir / "latest.json").write_text(
            json.dumps(stats2, ensure_ascii=False), encoding="utf-8"
        )
        self.display_owner = self.owner.copy()
        self.display_seq_gen = self.seq_gen
        self.display_pid = self.current_palette_id
        self.frames += 1
        return True

    def process_available_rows(self):
        """Process catalog/owner state incrementally; compose latest visible state.

        In default live mode, multiple new rows read in one poll are coalesced:
        all catalog/owner updates happen, but only one frame (the newest) is
        composed. --compose-all disables this for replay/regression runs.
        """
        made = 0
        while self.row_pos < len(self.rows):
            row = self.rows[self.row_pos]
            ic = row["icount"]
            if ic in self.seen_ic:
                self.row_pos += 1
                continue
            self.poll_palettes()
            self.advance_palettes(ic)
            mode = row.get("mode")
            has_writes = int(row.get("mode13_write_calls", 0) or 0) > 0
            if has_writes and ic not in self.stream_by_ic:
                break
            # Palette records are written before the JSON line by the emulator.
            # Do not require a new record: a palette write that doesn't change
            # the net hash produces no snapshot.
            self.seen_ic.add(ic)
            self.row_pos += 1
            self.states_seen += 1
            if mode != "Graphics320x200":
                continue
            prev_owner = self.owner.copy()
            seq_gen_before = self.seq_gen
            events = self.stream_by_ic.pop(ic, None)
            if events:
                self.ingest_state(row, events)
            owner_changed = bool((self.owner != prev_owner).any())
            palette_changed = self.current_palette_id != self.display_pid
            qualifies = (
                bool(row.get("changed_pixels", 0) or 0)
                or bool(row.get("palette_writes", 0) or 0)
                or owner_changed
                or self.seq_gen != seq_gen_before
                or palette_changed
            )
            if not qualifies:
                continue
            self.pending_display_ic = ic
            if self.compose_all:
                if self._render_latest(ic):
                    made += 1
                self.pending_display_ic = None

        if self.pending_display_ic is not None and not self.compose_all:
            if self._render_latest(self.pending_display_ic):
                made += 1
            self.pending_display_ic = None
        return made

    def poll_once(self):
        for line in self.t_states.poll():
            if line.startswith(b"HRC_IMAGE_OP "):
                line = line[len(b"HRC_IMAGE_OP ") :]
            try:
                o = json.loads(line)
            except Exception:
                continue
            if "icount" in o:
                self.rows.append(o)
        for ic, ev in self.t_stream.poll():
            self.stream_by_ic[ic] = ev
        self.poll_palettes()
        return self.process_available_rows()

    def close(self):
        for f in (self.variants_log, self.occ_log, self.frame_log):
            f.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--prefix", default="")
    ap.add_argument("--seed-root", default=None,
                    help="optional previously built sword root for block/sequence HD reuse")
    ap.add_argument("--follow", action="store_true", help="keep watching files (default: replay current contents once)")
    ap.add_argument("--idle-seconds", type=float, default=0.5,
                    help="after this long with no new file data, replay mode exits")
    ap.add_argument("--max-seconds", type=float, default=0,
                    help="optional wall-clock limit for --follow (0 = unlimited)")
    ap.add_argument("--compose-all", action="store_true",
                    help="compose every qualifying state instead of latest-wins coalescing")
    args = ap.parse_args()
    inp = Path(args.input_dir)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    seed = Path(args.seed_root) if args.seed_root else None
    eng = LiveEngine(inp, args.prefix, out, seed)
    eng.compose_all = args.compose_all
    t0 = time.time()
    last_new = time.time()
    try:
        while True:
            before = eng.states_seen, eng.frames
            eng.poll_once()
            if (eng.states_seen, eng.frames) != before:
                last_new = time.time()
            if args.follow:
                if args.max_seconds and time.time() - t0 >= args.max_seconds:
                    break
                time.sleep(0.05)
            else:
                # replay mode: stop once all currently complete data is consumed
                if time.time() - last_new >= args.idle_seconds:
                    break
                time.sleep(0.02)
    except KeyboardInterrupt:
        pass
    finally:
        eng.close()
    summary = {
        "states_seen": eng.states_seen,
        "states_graphics": eng.states_graphics,
        "frames_composed": eng.frames,
        "variants": len(eng.variants),
        "occurrences": len(eng.occurrences),
        "sequences": len(eng.sequences),
        "pending_sequence": eng.pending_seq is not None,
        "hd_block_files": len(eng.hd_paths) + len(eng.seed_block_hd),
        "hd_sequence_files": len(eng.seq_hd_paths) + len(eng.seed_seq_hd),
        "elapsed_s": round(time.time() - t0, 2),
        "last_icount": eng.rows[eng.row_pos - 1]["icount"] if eng.row_pos else None,
        "last_palette": eng.current_palette_id,
        "owner_owned_pixels": int((eng.owner >= 0).sum()),
        "owner_unowned_pixels": int((eng.owner < 0).sum()),
    }
    (out / "live_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
