"""Build memory-first block assets from the instrumented VRAM write stream.

Inputs are only emulator output from one SWORD GAME.EXE run:
  sword_v13.jsonl        state boundaries / counters
  sword_v13_vram.bin     ordered writes into mode-13h VRAM
  sword_v13_palette.bin  full DAC snapshots whenever the palette changes
  content/               raw bytes of every distinct RAM copy-source content

No asset/SFM/CMP file is read here. A block is either:
  rect   - a packed row-major rectangle in RAM copied with screen stride 320
           (rows may be split between several copy calls; uncovered pixels stay
           transparent in the block mask)
  linear - a run of copy calls contiguous in both RAM and the linear VRAM
           destination (used where the program uses a streaming/staging window)
Each distinct block content+mask gets one content-addressed variant_id.
"""

from __future__ import annotations

import bisect
import collections
import csv
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
OUT = HERE / "sword"
ASSETS = OUT / "memory_assets"
SCALE9 = HERE.parent / "upscale_methods" / "scalefx-rs" / "target" / "release" / "scalefx-rs.exe"

WINDOW_START = 180_000_000
WINDOW_END = 405_000_000
CYC_PER_MS = 30_000


def read_json_rows(path: Path):
    rows = []
    for line in path.open(encoding="utf-8", errors="ignore"):
        if line.startswith("HRC_IMAGE_OP "):
            line = line[len("HRC_IMAGE_OP ") :]
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "icount" in o:
            rows.append(o)
    return rows


def read_stream(path: Path):
    data = path.read_bytes()
    pos = 0
    recs = {}
    total = 0
    while pos < len(data):
        icount, n = struct.unpack_from("<QI", data, pos)
        pos += 12
        events = []
        for _ in range(n):
            tag = data[pos]
            pos += 1
            if tag == 1:  # raw write_8 (offset, value)
                (offset,) = struct.unpack_from("<I", data, pos)
                pos += 4
                events.append((1, offset, data[pos]))
                pos += 1
            elif tag == 2:  # RAM -> VRAM copy + FNV content hash
                src, dst, ln, h = struct.unpack_from("<QIIQ", data, pos)
                pos += 24
                events.append((2, src, dst, ln, h))
            elif tag == 3:  # repeated fill: unit, value (not used by this game)
                offset, ln = struct.unpack_from("<II", data, pos)
                pos += 8
                unit = data[pos]
                pos += 1
                (value,) = struct.unpack_from("<I", data, pos)
                pos += 4
                events.append((3, offset, ln, unit, value))
            else:
                raise ValueError(f"unknown VRAM op tag {tag} at {pos - 1}")
        if icount in recs:
            raise ValueError(f"duplicate stream icount {icount}")
        recs[icount] = events
        total += len(events)
    if pos != len(data):
        raise ValueError("stream parse ended off the end")
    return recs, total


def read_palettes(path: Path):
    data = path.read_bytes()
    assert len(data) % 777 == 0
    out = []
    for pos in range(0, len(data), 777):
        (icount,) = struct.unpack_from("<Q", data, pos)
        dac8 = data[pos + 8]
        raw = data[pos + 9 : pos + 777]
        pid = hashlib.sha256(bytes([dac8]) + raw).hexdigest()[:12]
        out.append({"icount": icount, "dac8": dac8, "raw": raw, "id": f"pal_{pid}"})
    return out


class SourceContent:
    def __init__(self, directory: Path):
        self.directory = directory
        self.cache = {}

    def get(self, h: int, ln: int) -> bytes:
        key = (h, ln)
        if key not in self.cache:
            p = self.directory / f"{h:016x}_{ln}.bin"
            b = p.read_bytes()
            if len(b) < ln:
                raise ValueError(f"content dump {p} is shorter than {ln}")
            self.cache[key] = b[:ln]
        return self.cache[key]


def build_blocks(stream, content: SourceContent):
    """Return list of occurrences in stream order, each with its block dict."""
    occurrences = []
    for icount in sorted(stream):
        if icount < WINDOW_START or icount > WINDOW_END:
            continue
        copies = [e for e in stream[icount] if e[0] == 2]
        k = 0
        while k < len(copies):
            e = copies[k]
            _, src, dst, ln, h = e
            remaining_in_row = 320 - (dst % 320)
            if ln <= remaining_in_row:
                # Start a packed rectangle. W starts as the first copy; it can
                # widen while the block is still one row.
                b = {
                    "kind": "rect",
                    "W": ln,
                    "H": 1,
                    "src_base": src,
                    "x0": dst % 320,
                    "y0": dst // 320,
                    "bytes": ln,
                    "ops": 1,
                    "row_segments": {0: [(0, ln)]},
                    "row_data": {0: [(0, src, ln, h)]},
                }
                k += 1

                def accept(op):
                    _, s, d, l, hh = op
                    off = s - b["src_base"]
                    if off < 0:
                        return None
                    row, col = divmod(off, b["W"])
                    if col + l > b["W"] or row >= 200:
                        return None
                    if (b["y0"] + row) * 320 + b["x0"] + col != d:
                        return None
                    # A second pass over a covered pixel starts a new occurrence,
                    # not part of this block occurrence.
                    for c0, l0 in b["row_segments"].get(row, []):
                        if col < c0 + l0 and c0 < col + l:
                            return None
                    return row, col

                while k < len(copies):
                    e2 = copies[k]
                    r = accept(e2)
                    if r is not None:
                        row, col = r
                        b["row_segments"].setdefault(row, []).append((col, e2[3]))
                        b["row_data"].setdefault(row, []).append(
                            (col, e2[1], e2[3], e2[4])
                        )
                        b["H"] = max(b["H"], row + 1)
                        b["bytes"] += e2[3]
                        b["ops"] += 1
                        k += 1
                        continue
                    # Widen a still-single-row block when the next copy is its
                    # immediate horizontal continuation in both RAM and VRAM.
                    if (
                        b["H"] == 1
                        and e2[2] == b["y0"] * 320 + b["x0"] + b["W"]
                        and e2[1] == b["src_base"] + b["W"]
                        and b["W"] + e2[3] <= 320 - b["x0"]
                    ):
                        col = b["W"]
                        b["row_segments"].setdefault(0, []).append((col, e2[3]))
                        b["row_data"].setdefault(0, []).append(
                            (col, e2[1], e2[3], e2[4])
                        )
                        b["W"] += e2[3]
                        b["bytes"] += e2[3]
                        b["ops"] += 1
                        k += 1
                        continue
                    break
                occurrences.append({"icount": icount, **b})
            else:
                # A copy that crosses a screen-row boundary. Chain maximal
                # runs that are contiguous in RAM and in linear VRAM.
                chain = [e]
                total = ln
                k += 1
                while (
                    k < len(copies)
                    and copies[k][1] == chain[-1][1] + chain[-1][3]
                    and copies[k][2] == chain[-1][2] + chain[-1][3]
                ):
                    chain.append(copies[k])
                    total += copies[k][3]
                    k += 1
                occurrences.append(
                    {
                        "icount": icount,
                        "kind": "linear",
                        "len": total,
                        "src_base": src,
                        "dst_start": dst,
                        "ops": len(chain),
                        "chain": chain,
                    }
                )
    return occurrences


def sha256_join(*parts: bytes) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p)
    return h.hexdigest()


def build_write8_overlays(stream):
    """Collapse one state's raw write_8 stream to its final per-offset values.

    The raw stream is preserved in sword_v13_vram.bin (every offset/value in
    order). For the asset table, a state's direct stores are represented by the
    mask of offsets it wrote and the last value written to each. This is a
    sparse overlay block: it includes direct pixel stores that have no RAM copy
    source, for example the repeated 16x16 animated tile after 8.1 s.
    """
    out = []
    for ic in sorted(stream):
        if not (WINDOW_START <= ic <= WINDOW_END):
            continue
        stores = [e for e in stream[ic] if e[0] == 1]
        if not stores:
            continue
        last = {}
        for _, off, val in stores:
            last[off] = val
        offsets = sorted(last)
        xs = [off % 320 for off in offsets]
        ys = [off // 320 for off in offsets]
        x0, y0 = min(xs), min(ys)
        w = max(xs) - x0 + 1
        h = max(ys) - y0 + 1
        mask = bytearray(w * h)
        payload = bytearray(w * h)
        for off, val in last.items():
            i = (off // 320 - y0) * w + (off % 320 - x0)
            mask[i] = 1
            payload[i] = val
        full = sha256_join(
            b"HRC-MEMORY-WRITE8-v1\0",
            struct.pack("<HH", w, h),
            bytes(mask),
            bytes(payload),
        )
        out.append(
            {
                "icount": ic,
                "kind": "write8",
                "W": w,
                "H": h,
                "x0": x0,
                "y0": y0,
                "mask": bytes(mask),
                "payload": bytes(payload),
                "fullhash": full,
                "write_ops": len(stores),
                "covered_pixels": len(offsets),
            }
        )
    return out


def finalize_variants(occurrences, content: SourceContent):
    variants = {}
    for oi, o in enumerate(occurrences):
        if o["kind"] == "rect":
            W, H = o["W"], o["H"]
            payload = bytearray(W * H)
            mask = bytearray(W * H)
            for r, segs in o["row_data"].items():
                for c, s, ln, h in segs:
                    data = content.get(h, ln)
                    base = r * W + c
                    for q, val in enumerate(data):
                        if mask[base + q] and payload[base + q] != val:
                            raise ValueError("conflicting bytes in one masked block")
                        payload[base + q] = val
                        mask[base + q] = 1
            mask_sha = sha256_join(b"HRC-MEMORY-MASK-v1\0", bytes(mask))
            full = sha256_join(
                b"HRC-MEMORY-RECT-v1\0",
                struct.pack("<HH", W, H),
                bytes(mask),
                bytes(payload),
            )
            key = ("rect", full)
            vid = "mb_" + full[:12]
            variant = variants.get(key)
            if variant is None:
                variant = variants[key] = {
                    "variant_id": vid,
                    "block_hash": full,
                    "shape": "rect",
                    "width": W,
                    "height": H,
                    "total_pixels": W * H,
                    "covered_pixels": sum(mask),
                    "fill_ratio": sum(mask) / (W * H),
                    "mask_sha256": mask_sha,
                    "payload_sha256": sha256_join(bytes(payload)),
                    "payload": bytes(payload),
                    "mask": bytes(mask),
                    "occurrences": [],
                    "states": set(),
                    "palettes": collections.OrderedDict(),
                    "src_bases": set(),
                    "dest_boxes": set(),
                    "first_icount": o["icount"],
                    "last_icount": o["icount"],
                }
            occ = {
                "variant_id": vid,
                "icount": o["icount"],
                "shape": "rect",
                "src_base": o["src_base"],
                "dest_x": o["x0"],
                "dest_y": o["y0"],
                "dest_width": W,
                "dest_height": H,
                "dest_bbox": [o["x0"], o["y0"], o["x0"] + W - 1, o["y0"] + H - 1],
                "covered_pixels": sum(mask),
                "total_pixels": W * H,
                "copy_ops": o["ops"],
            }
        elif o["kind"] == "linear":
            data = b"".join(content.get(h, ln) for _, _, _, ln, h in o["chain"])
            full = sha256_join(
                b"HRC-MEMORY-LINEAR-v1\0", struct.pack("<I", len(data)), data
            )
            key = ("linear", full)
            vid = "mb_" + full[:12]
            variant = variants.get(key)
            if variant is None:
                variant = variants[key] = {
                    "variant_id": vid,
                    "block_hash": full,
                    "shape": "linear",
                    "width": None,
                    "height": None,
                    "total_pixels": None,
                    "covered_pixels": len(data),
                    "fill_ratio": None,
                    "mask_sha256": None,
                    "payload_sha256": sha256_join(data),
                    "payload": data,
                    "mask": None,
                    "occurrences": [],
                    "states": set(),
                    "palettes": collections.OrderedDict(),
                    "src_bases": set(),
                    "dest_boxes": set(),
                    "first_icount": o["icount"],
                    "last_icount": o["icount"],
                }
            occ = {
                "variant_id": vid,
                "icount": o["icount"],
                "shape": "linear",
                "src_base": o["src_base"],
                "dest_start": o["dst_start"],
                "length": o["len"],
                "dest_span_bbox_linear": [o["dst_start"], o["dst_start"] + o["len"] - 1],
                "copy_ops": o["ops"],
            }
        else:  # write8 sparse overlay
            W, H = o["W"], o["H"]
            mask = o["mask"]
            payload = o["payload"]
            full = o["fullhash"]
            key = ("write8", full)
            vid = "mb_" + full[:12]
            variant = variants.get(key)
            if variant is None:
                variant = variants[key] = {
                    "variant_id": vid,
                    "block_hash": full,
                    "shape": "write8",
                    "width": W,
                    "height": H,
                    "total_pixels": W * H,
                    "covered_pixels": sum(mask),
                    "fill_ratio": sum(mask) / (W * H),
                    "mask_sha256": sha256_join(b"HRC-MEMORY-MASK-v1\0", mask),
                    "payload_sha256": sha256_join(payload),
                    "payload": payload,
                    "mask": mask,
                    "occurrences": [],
                    "states": set(),
                    "palettes": collections.OrderedDict(),
                    "src_bases": set(),
                    "dest_boxes": set(),
                    "first_icount": o["icount"],
                    "last_icount": o["icount"],
                }
            occ = {
                "variant_id": vid,
                "icount": o["icount"],
                "shape": "write8",
                "dest_x": o["x0"],
                "dest_y": o["y0"],
                "dest_width": W,
                "dest_height": H,
                "dest_bbox": [o["x0"], o["y0"], o["x0"] + W - 1, o["y0"] + H - 1],
                "covered_pixels": sum(mask),
                "total_pixels": W * H,
                "write_ops": o["write_ops"],
            }
        occ["occurrence_index"] = oi
        variant["occurrences"].append(oi)
        variant["states"].add(o["icount"])
        if "src_base" in o:
            variant["src_bases"].add(o["src_base"])
        if "dest_bbox" in occ:
            variant["dest_boxes"].add(tuple(occ["dest_bbox"]))
        variant["first_icount"] = min(variant["first_icount"], o["icount"])
        variant["last_icount"] = max(variant["last_icount"], o["icount"])
        o["variant_id"] = vid
        o["occurrence_index"] = oi
        o["_variant_key"] = key
    return variants


def palette_rgb(raw: bytes, dac8: int) -> bytes:
    if dac8:
        return raw
    return bytes(min(255, v << 2) for v in raw)


def main():
    rows = read_json_rows(OUT / "sword_v13.jsonl")
    stream, n_events = read_stream(OUT / "sword_v13_vram.bin")
    palettes = read_palettes(OUT / "sword_v13_palette.bin")
    content = SourceContent(OUT / "content")

    # Sanity: JSON's per-state video_write_bytes is fully accounted for by the
    # ordered stream in the gameplay window (mode 13h linear screen only).
    json_by_ic = collections.defaultdict(lambda: {"m13": 0, "copies": 0})
    for r in rows:
        if r.get("mode") != "Graphics320x200":
            continue
        if not (WINDOW_START <= r["icount"] <= WINDOW_END):
            continue
        k = r["icount"]
        json_by_ic[k]["m13"] += r.get("mode13_write_calls", 0)
        json_by_ic[k]["copies"] += r.get("video_copy_calls", 0)
    stream_m13 = {}
    stream_copies = {}
    for ic, evs in stream.items():
        if not (WINDOW_START <= ic <= WINDOW_END):
            continue
        b = 0
        c = 0
        for e in evs:
            if e[0] == 1:
                b += 1
            elif e[0] == 2:
                b += e[3]
                c += 1
            elif e[0] == 3:
                b += e[2]
        stream_m13[ic] = b
        stream_copies[ic] = c
    assert stream_m13 == {k: v["m13"] for k, v in json_by_ic.items() if v["m13"]}
    assert stream_copies == {k: v["copies"] for k, v in json_by_ic.items() if v["m13"]}

    copy_occurrences = build_blocks(stream, content)
    # Cover check: all copy ops in the window are in exactly one block.
    copy_ops = sum(
        1
        for ic, evs in stream.items()
        if WINDOW_START <= ic <= WINDOW_END
        for e in evs
        if e[0] == 2
    )
    used_ops = sum(o["ops"] for o in copy_occurrences)
    assert used_ops == copy_ops, (used_ops, copy_ops)

    write8_occurrences = build_write8_overlays(stream)
    occurrences = copy_occurrences + write8_occurrences
    variants = finalize_variants(occurrences, content)

    # Map each occurrence to the palette in force at that state.
    pal_ics = [p["icount"] for p in palettes]
    pal_index = {}

    def palette_for(ic):
        j = bisect.bisect_right(pal_ics, ic) - 1
        if j < 0:
            raise ValueError(f"no palette snapshot before icount {ic}")
        return palettes[j]

    for o in occurrences:
        p = palette_for(o["icount"])
        o["palette_id"] = p["id"]
        o["palette_icount"] = p["icount"]
        o["dac8"] = p["dac8"]
        variants[o["_variant_key"]]["palettes"].setdefault(p["id"], p)

    # Emit palette-neutral payloads and rendered native + 9x ScaleFX HD images.
    for d in ("native_index", "native_linear", "native_rgba", "hd9"):
        p = ASSETS / d
        # Do not delete the whole directory: compose-on-demand HD renders live
        # alongside the catalog defaults and are described in
        # hd_renders_extra.jsonl. We overwrite only the files we regenerate.
        p.mkdir(parents=True, exist_ok=True)
    ASSETS.mkdir(parents=True, exist_ok=True)

    hd_stats = {"generated": 0, "failed": 0, "rect_occurrence_pairs": 0}
    for v in variants.values():
        if v["shape"] == "linear":
            # Linear blocks have no 2-D crop, but their RAM bytes are still
            # preserved so a full-screen fill sequence can be rebuilt.
            (ASSETS / "native_linear" / (v["variant_id"] + ".bin")).write_bytes(
                v["payload"]
            )
        if v["shape"] in ("rect", "write8"):
            dims = struct.pack("<HH", v["width"], v["height"])
            (ASSETS / "native_index" / (v["variant_id"] + ".bin")).write_bytes(
                dims + bytes(v["mask"]) + v["payload"]
            )
            for pid, p in v["palettes"].items():
                rgb = palette_rgb(p["raw"], p["dac8"])
                w, h = v["width"], v["height"]
                rgba = bytearray(w * h * 4)
                for i in range(w * h):
                    if v["mask"][i]:
                        b = v["payload"][i] * 3
                        rgba[i * 4 : i * 4 + 3] = rgb[b : b + 3]
                        rgba[i * 4 + 3] = 255
                native = ASSETS / "native_rgba" / f"{v['variant_id']}__{pid}.png"
                Image.frombytes("RGBA", (w, h), bytes(rgba)).save(native)
                hd = ASSETS / "hd9" / f"{v['variant_id']}__{pid}.png"
                proc = subprocess.run(
                    [str(SCALE9), str(native), str(hd)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
                if proc.returncode != 0 or not hd.exists():
                    print("ScaleFX failed:", v["variant_id"], pid, proc.stderr.decode(errors="ignore")[:300], file=sys.stderr)
                    hd_stats["failed"] += 1
                else:
                    hd_stats["generated"] += 1
                hd_stats["rect_occurrence_pairs"] += 1
            if hd_stats["failed"]:
                raise SystemExit("one or more ScaleFX conversions failed")

    # Build output records.
    # variant_id -> hd for each palette it was seen with.
    def hd_rel(v, pid):
        if v["shape"] not in ("rect", "write8"):
            return None
        return f"hd9/{v['variant_id']}__{pid}.png"

    variant_rows = []
    for v in variants.values():
        hd = {}
        for pid in v["palettes"]:
            if v["shape"] in ("rect", "write8"):
                hd.setdefault(v["variant_id"], {})[pid] = hd_rel(v, pid)
        vrow = {
            "variant_id": v["variant_id"],
            "block_hash": v["block_hash"],
            "shape": v["shape"],
            "width": v["width"],
            "height": v["height"],
            "total_pixels": v["total_pixels"],
            "covered_pixels": v["covered_pixels"],
            "fill_ratio": v["fill_ratio"],
            "mask_sha256": v["mask_sha256"],
            "payload_sha256": v["payload_sha256"],
            "occurrence_count": len(v["occurrences"]),
            "state_count": len(v["states"]),
            "first_icount": v["first_icount"],
            "last_icount": v["last_icount"],
            "src_bases": sorted(v["src_bases"]),
            "dest_boxes": [list(x) for x in sorted(v["dest_boxes"])],
            "palette_ids": list(v["palettes"].keys()),
            "hd": hd.get(v["variant_id"], {}) if v["shape"] in ("rect", "write8") else {},
            "hd_note": None if v["shape"] in ("rect", "write8") else "linear spans have no 2-D block crop for ScaleFX",
            "native_index": f"native_index/{v['variant_id']}.bin" if v["shape"] in ("rect", "write8") else None,
        }
        variant_rows.append(vrow)

    # Occurrences get their state index, approximate ms, palette, and HD path.
    state_index = {}
    for i, r in enumerate(rows):
        state_index.setdefault(r["icount"], i)
    occ_rows = []
    for o in occurrences:
        v = variants[o["_variant_key"]]
        if o["kind"] == "rect":
            occ = {
                "variant_id": o["variant_id"],
                "occurrence_index": o["occurrence_index"],
                "icount": o["icount"],
                "time_ms_approx": round(o["icount"] / CYC_PER_MS, 3),
                "state_index": state_index.get(o["icount"]),
                "shape": o["kind"],
                "src_base": o["src_base"],
                "dest_x": o["x0"],
                "dest_y": o["y0"],
                "dest_width": o["W"],
                "dest_height": o["H"],
                "dest_bbox": [o["x0"], o["y0"], o["x0"] + o["W"] - 1, o["y0"] + o["H"] - 1],
                "covered_pixels": v["covered_pixels"],
                "total_pixels": v["total_pixels"],
                "copy_ops": o["ops"],
                "palette_id": o["palette_id"],
                "palette_icount": o["palette_icount"],
                "dac8": o["dac8"],
                "hd": hd_rel(v, o["palette_id"]),
            }
        elif o["kind"] == "linear":
            occ = {
                "variant_id": o["variant_id"],
                "occurrence_index": o["occurrence_index"],
                "icount": o["icount"],
                "time_ms_approx": round(o["icount"] / CYC_PER_MS, 3),
                "state_index": state_index.get(o["icount"]),
                "shape": "linear",
                "src_base": o["src_base"],
                "dest_start": o["dst_start"],
                "length": o["len"],
                "dest_span_linear": [o["dst_start"], o["dst_start"] + o["len"] - 1],
                "copy_ops": o["ops"],
                "palette_id": o["palette_id"],
                "palette_icount": o["palette_icount"],
                "dac8": o["dac8"],
                "hd": None,
            }
        else:  # write8 sparse overlay
            occ = {
                "variant_id": o["variant_id"],
                "occurrence_index": o["occurrence_index"],
                "icount": o["icount"],
                "time_ms_approx": round(o["icount"] / CYC_PER_MS, 3),
                "state_index": state_index.get(o["icount"]),
                "shape": "write8",
                "dest_x": o["x0"],
                "dest_y": o["y0"],
                "dest_width": o["W"],
                "dest_height": o["H"],
                "dest_bbox": [o["x0"], o["y0"], o["x0"] + o["W"] - 1, o["y0"] + o["H"] - 1],
                "covered_pixels": o["covered_pixels"],
                "total_pixels": o["W"] * o["H"],
                "write_ops": o["write_ops"],
                "palette_id": o["palette_id"],
                "palette_icount": o["palette_icount"],
                "dac8": o["dac8"],
                "hd": hd_rel(v, o["palette_id"]),
            }
        occ_rows.append(occ)

    with (ASSETS / "variants.jsonl").open("w", encoding="utf-8") as f:
        for v in variant_rows:
            f.write(json.dumps(v, ensure_ascii=False) + "\n")
    with (ASSETS / "occurrences.jsonl").open("w", encoding="utf-8") as f:
        for o in occ_rows:
            f.write(json.dumps(o, ensure_ascii=False) + "\n")
    with (ASSETS / "asset_table.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "variant_id", "shape", "width", "height", "covered_pixels",
            "occurrence_count", "state_count", "palette_count", "hd_count",
        ])
        for v in variant_rows:
            w.writerow([
                v["variant_id"], v["shape"], v["width"], v["height"],
                v["covered_pixels"], v["occurrence_count"], v["state_count"],
                len(v["palette_ids"]), len(v["hd"]),
            ])

    # Short report, including the independent pixel-change validation figures
    # computed from the caller-supplied validation file if present.
    from collections import Counter

    shape_variants = Counter(v["shape"] for v in variants.values())
    shape_blocks = Counter(v["shape"] for v in variant_rows if v["occurrence_count"] >= 0)
    all_occ = list(occurrences)
    report = {
        "source_run": "sword_v13",
        "window": {
            "icount_min": WINDOW_START,
            "icount_max": WINDOW_END,
            "approx_ms_min": WINDOW_START / CYC_PER_MS,
            "approx_ms_max": WINDOW_END / CYC_PER_MS,
        },
        "json_states_in_window": sum(
            1 for r in rows if WINDOW_START <= r["icount"] <= WINDOW_END
        ),
        "stream_records": len(stream),
        "stream_events": n_events,
        "gameplay_copy_ops": copy_ops,
        "copy_block_occurrences": len(copy_occurrences),
        "write8_overlay_occurrences": len(write8_occurrences),
        "write8_raw_store_ops": sum(o["write_ops"] for o in write8_occurrences),
        "write8_distinct_pixels": sum(o["covered_pixels"] for o in write8_occurrences),
        "blocks": len(occurrences),
        "variants": len(variants),
        "variants_by_shape": dict(shape_variants),
        "blocks_by_shape": dict(Counter(o["kind"] for o in occurrences)),
        "bytes_copied": sum(o["bytes"] for o in occurrences if o["kind"] == "rect")
        + sum(o["len"] for o in occurrences if o["kind"] == "linear"),
        "distinct_palettes_in_gameplay": len({p["id"] for p in palettes if p["icount"] >= WINDOW_START}),
        "distinct_palettes_used_by_blocks": len({o["palette_id"] for o in occurrences}),
        "hd_pair_count": hd_stats["rect_occurrence_pairs"],
        "hd_generated": hd_stats["generated"],
        "hd_failed": hd_stats["failed"],
        "variant_counts_top": [
            (v["variant_id"], v["shape"], v["width"], v["height"], v["occurrence_count"])
            for v in sorted(variant_rows, key=lambda x: -x["occurrence_count"])[:15]
        ],
    }
    val_path = ASSETS / "stream_validation.json"
    if val_path.exists():
        report["validation"] = json.loads(val_path.read_text(encoding="utf-8"))
    else:
        report["validation"] = {"note": "run validate_stream.py"}
    (ASSETS / "summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2)[:5000])


if __name__ == "__main__":
    main()
