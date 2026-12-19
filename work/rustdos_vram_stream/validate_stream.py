"""Validate the ordered VRAM stream against the emulator's rendered-frame diff.

For every HRC_IMAGE_LOG row where the renderer reports a non-empty changed range,
we rebuild VRAM from the ordered write stream and reconstruct the native RGB
image using the recorded DAC snapshot. The number of changed native pixels must
equal the JSON `changed_pixels / 4` (the reported frame is 640x400, twice the
native 320x200 in each axis).
"""
from __future__ import annotations

import bisect
import json
import struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "sword"
WINDOW_START = 180_000_000
WINDOW_END = 405_000_000


def read_rows(path):
    rows = []
    for line in path.open(encoding="utf-8", errors="ignore"):
        if line.startswith("HRC_IMAGE_OP "):
            line = line[13:]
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


def read_stream(path):
    d = path.read_bytes()
    pos = 0
    recs = {}
    while pos < len(d):
        ic, n = struct.unpack_from("<QI", d, pos)
        pos += 12
        ev = []
        for _ in range(n):
            tag = d[pos]
            pos += 1
            if tag == 1:
                (off,) = struct.unpack_from("<I", d, pos)
                pos += 4
                ev.append((1, off, d[pos]))
                pos += 1
            elif tag == 2:
                src, dst, ln, h = struct.unpack_from("<QIIQ", d, pos)
                pos += 24
                ev.append((2, src, dst, ln, h))
            elif tag == 3:
                off, ln = struct.unpack_from("<II", d, pos)
                pos += 8
                unit = d[pos]
                pos += 1
                (val,) = struct.unpack_from("<I", d, pos)
                pos += 4
                ev.append((3, off, ln, unit, val))
            else:
                raise ValueError(tag)
        recs[ic] = ev
    return recs


def main():
    rows = read_rows(OUT / "sword_v13.jsonl")
    stream = read_stream(OUT / "sword_v13_vram.bin")
    pd = (OUT / "sword_v13_palette.bin").read_bytes()
    pals = []
    for i in range(0, len(pd), 777):
        (ic,) = struct.unpack_from("<Q", pd, i)
        pals.append((ic, pd[i + 8], pd[i + 9 : i + 777]))
    pal_at = {ic: (d8, p) for ic, d8, p in pals}

    content = {}
    def cb(h, ln):
        key = (h, ln)
        if key not in content:
            content[key] = (OUT / "content" / f"{h:016x}_{ln}.bin").read_bytes()[:ln]
        return content[key]

    buf = bytearray(320 * 200)
    current_pal = None
    prev_rgb = None
    tested = 0
    ok = 0
    mismatches = []
    for idx, r in enumerate(rows):
        ic = r["icount"]
        ev = stream.get(ic)
        if ev:
            for e in ev:
                if e[0] == 1:
                    buf[e[1]] = e[2]
                elif e[0] == 2:
                    _, src, dst, ln, h = e
                    buf[dst : dst + ln] = cb(h, ln)
                elif e[0] == 3:
                    _, off, ln, unit, val = e
                    pat = val.to_bytes(4, "little")[:unit]
                    for k in range(ln):
                        buf[off + k] = pat[k % unit]
        if ic in pal_at:
            current_pal = pal_at[ic]
        if r.get("changed_end", 0) > r.get("changed_start", 0):
            if current_pal is None:
                raise RuntimeError("no palette yet")
            d8, raw = current_pal
            rgb = raw if d8 else bytes(min(255, v << 2) for v in raw)
            px = bytes(
                rgb[b * 3 + j] for b in buf for j in range(3)
            )
            if prev_rgb is not None and WINDOW_START <= ic <= WINDOW_END:
                n = sum(
                    1
                    for k in range(0, len(px), 3)
                    if px[k : k + 3] != prev_rgb[k : k + 3]
                )
                want = r["changed_pixels"] // 4
                tested += 1
                if n == want:
                    ok += 1
                else:
                    mismatches.append(
                        {
                            "row": idx,
                            "icount": ic,
                            "want_native": want,
                            "got_native": n,
                            "changed_pixels_reported": r["changed_pixels"],
                        }
                    )
            prev_rgb = px

    out = {
        "window_icount": [WINDOW_START, WINDOW_END],
        "render_changed_rows_tested": tested,
        "exact_matches": ok,
        "mismatches": len(mismatches),
        "mismatch_samples": mismatches[:20],
        "note": "changed_pixels is for the 640x400 render; divided by 4 for native 320x200",
    }
    (OUT / "memory_assets" / "stream_validation.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
