"""Frame sources for the lazy router closed loop.

Three kinds of input, all reduced to a common record:

    Frame(ms, rgb, index=None, native_scale=1, tag="")

  * HRC_FRAME_BINLOG  - display RGBA frames from the instrumented rust-dos
                        (CMDJ2 planar VGA, RICHW EGA).  The display frame may
                        be an exact integer upsample of the game's logical
                        resolution; that is detected and undone.
  * SWORD stream      - native mode-13h frames rebuilt by replaying
                        sword_v13_vram.bin (index buffer + DAC snapshot).
  * plain PNG         - for ad-hoc runs.
"""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

CYCLES_PER_MS = 30000


@dataclass
class Frame:
    ms: int
    rgb: np.ndarray              # (H, W, 3) uint8, native resolution
    index: np.ndarray | None     # (H, W) uint8 palette indices, when available
    native_scale: int            # display pixels per native pixel (1, 2, 4)
    tag: str = ""


def detect_native_scale(rgb: np.ndarray) -> int:
    """Largest k in (4, 2) for which rgb is an exact k x k block replication."""
    for k in (4, 2):
        h, w = rgb.shape[0] // k * k, rgb.shape[1] // k * k
        a = rgb[:h, :w]
        base = a[0::k, 0::k]
        ok = True
        for dy in range(k):
            for dx in range(k):
                if not np.array_equal(a[dy::k, dx::k], base):
                    ok = False
                    break
            if not ok:
                break
        if ok:
            return k
    return 1


def read_binlog(path: Path) -> list[Frame]:
    """Decode HRC_FRAME_BINLOG: icount:u64, width:u32, height:u32, rgba_len:u32, RGBA."""
    b = Path(path).read_bytes()
    i = 0
    out: list[Frame] = []
    while i < len(b):
        ic, w, h, n = struct.unpack_from("<QIII", b, i)
        i += 20
        a = np.frombuffer(b, dtype=np.uint8, count=n, offset=i).reshape(h, w, 4)[..., :3]
        i += n
        k = detect_native_scale(a)
        native = a[0::k, 0::k].copy() if k > 1 else a.copy()
        out.append(Frame(ms=round(ic / CYCLES_PER_MS), rgb=native, index=None,
                         native_scale=k, tag=f"{w}x{h}"))
    return out


def read_png(path: Path) -> Frame:
    a = np.asarray(Image.open(path).convert("RGB"))
    k = detect_native_scale(a)
    return Frame(ms=0, rgb=a[0::k, 0::k].copy(), index=None, native_scale=k, tag=path.name)


class SwordReplay:
    """Rebuild native mode-13h frames by replaying the recorded VRAM stream."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.rows = self._read_rows(self.root / "sword_v13.jsonl")
        self.stream = self._read_stream(self.root / "sword_v13_vram.bin")
        self.palettes = self._read_palettes(self.root / "sword_v13_palette.bin")
        self._content: dict[tuple[int, int], bytes] = {}

    @staticmethod
    def _read_rows(path: Path):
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

    @staticmethod
    def _read_stream(path: Path):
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
                    raise ValueError(f"bad stream tag {tag}")
            recs[ic] = ev
        return recs

    @staticmethod
    def _read_palettes(path: Path):
        pd = path.read_bytes()
        pals = []
        for i in range(0, len(pd), 777):
            (ic,) = struct.unpack_from("<Q", pd, i)
            d8 = pd[i + 8]
            raw = np.frombuffer(pd[i + 9:i + 777], dtype=np.uint8).reshape(256, 3)
            if not d8:
                raw = np.minimum(255, raw.astype(np.int32) << 2).astype(np.uint8)
            pals.append((ic, raw))
        return pals

    def _content_bytes(self, h: int, ln: int) -> bytes:
        key = (h, ln)
        if key not in self._content:
            self._content[key] = (self.root / "content" / f"{h:016x}_{ln}.bin").read_bytes()[:ln]
        return self._content[key]

    def frames(self, icount_lo: int, icount_hi: int, max_frames: int | None = None,
               step: int = 1) -> list[Frame]:
        """Replay the stream and emit one native frame per state row in range."""
        buf = np.zeros(320 * 200, dtype=np.uint8)
        pal = None
        pal_ic = -1
        pal_idx = 0
        out: list[Frame] = []
        seen = 0
        for r in self.rows:
            ic = r["icount"]
            ev = self.stream.get(ic)
            if ev:
                for e in ev:
                    if e[0] == 1:
                        buf[e[1]] = e[2]
                    elif e[0] == 2:
                        _, _src, dst, ln, h = e
                        buf[dst:dst + ln] = np.frombuffer(self._content_bytes(h, ln), dtype=np.uint8)
                    elif e[0] == 3:
                        _, off, ln, unit, val = e
                        pat = np.frombuffer(val.to_bytes(4, "little")[:unit], dtype=np.uint8)
                        buf[off:off + ln] = np.resize(pat, ln)
            while pal_idx < len(self.palettes) and self.palettes[pal_idx][0] <= ic:
                pal_ic, pal = self.palettes[pal_idx]
                pal_idx += 1
            if not (icount_lo <= ic <= icount_hi):
                continue
            if pal is None:
                continue
            if seen % step:
                seen += 1
                continue
            seen += 1
            idx = buf.reshape(200, 320).copy()
            out.append(Frame(ms=round(ic / CYCLES_PER_MS), rgb=pal[idx], index=idx,
                             native_scale=1, tag=f"pal@{pal_ic}"))
            if max_frames and len(out) >= max_frames:
                break
        return out
