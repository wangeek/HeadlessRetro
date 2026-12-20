"""Simulate a growing emulator-output directory and test live_render --follow."""
from __future__ import annotations

import json
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def parse_state_line(line):
    if line.startswith(b"HRC_IMAGE_OP "):
        line = line[len(b"HRC_IMAGE_OP ") :]
    o = json.loads(line)
    return int(o["icount"])


def encode_record(ic, evs):
    b = bytearray(struct.pack("<QI", ic, len(evs)))
    for e in evs:
        tag = e[0]
        b.append(tag)
        if tag == 1:
            b += struct.pack("<I", e[1]) + bytes([e[2]])
        elif tag == 2:
            b += struct.pack("<QIIQ", e[1], e[2], e[3], e[4])
        elif tag == 3:
            b += struct.pack("<II", e[1], e[2]) + bytes([e[3]]) + struct.pack("<I", e[4])
        else:
            raise ValueError(tag)
    return bytes(b)


def main():
    src = HERE / "sword"
    target = HERE / "live_follow_in"
    out = HERE / "live_follow_out"
    if target.exists():
        shutil.rmtree(target)
    target.mkdir()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir()
    # Reuse already generated HD cache from the earlier full replay smoke test.
    if (HERE / "live_test_out" / "hd_cache").exists():
        shutil.copytree(HERE / "live_test_out" / "hd_cache", out / "hd_cache")

    # all content files are small (a few MB total); copy them once
    shutil.copytree(src / "content", target / "content")

    state_lines = [l for l in (src / "sword_v13.jsonl").read_bytes().splitlines() if l.strip()]
    state_ics = [parse_state_line(l) for l in state_lines]

    # parse records via live_render's parser
    sys.path.insert(0, str(HERE))
    from live_render import TailStream

    ts = TailStream(src / "sword_v13_vram.bin")
    stream_recs = ts.poll()
    pal_bytes = (src / "sword_v13_palette.bin").read_bytes()
    pal_recs = [pal_bytes[i : i + 777] for i in range(0, len(pal_bytes), 777)]
    pal_ics = [struct.unpack_from("<Q", r, 0)[0] for r in pal_recs]

    cuts = [46_500_000, 165_500_000, 405_000_000]
    prev_cut = -1
    p = subprocess.Popen(
        [sys.executable, "-u", str(HERE / "live_render.py"),
         "--input-dir", str(target), "--out-dir", str(out),
         "--seed-root", str(src), "--follow", "--max-seconds", "60"],
        stdout=open(out / "stdout.txt", "wb"), stderr=subprocess.STDOUT,
    )
    try:
        time.sleep(0.5)
        for ci, cut in enumerate(cuts):
            # append only rows/records in (prev_cut, cut], preserving order
            with (target / "states.jsonl").open("ab") as fs, \
                 (target / "vram.bin").open("ab") as fv, \
                 (target / "palette.bin").open("ab") as fp:
                for line, ic in zip(state_lines, state_ics):
                    if prev_cut < ic <= cut:
                        fs.write(line + b"\n")
                for ic, ev in stream_recs:
                    if prev_cut < ic <= cut:
                        fv.write(encode_record(ic, ev))
                for rec, ic in zip(pal_recs, pal_ics):
                    if prev_cut < ic <= cut:
                        fp.write(rec)
                fs.flush(); fv.flush(); fp.flush()
            prev_cut = cut
            target_ic = max(ic for ic in state_ics if ic <= cut)
            # wait until the live index has reached this chunk (or at most 20 s)
            deadline = time.time() + 60
            while time.time() < deadline:
                try:
                    lines = (out / "live_index.jsonl").read_text(encoding="utf-8").splitlines()
                    if lines and json.loads(lines[-1])["icount"] >= target_ic:
                        break
                except Exception:
                    pass
                if p.poll() is not None:
                    break
                time.sleep(0.2)
            print("chunk", ci, "cut", cut, "index lines",
                  len((out / "live_index.jsonl").read_text(encoding="utf-8").splitlines())
                  if (out / "live_index.jsonl").exists() else 0, flush=True)
        # wait for the max-seconds follow limit to end
        p.wait(timeout=75)
    finally:
        if p.poll() is None:
            p.terminate()
    print("exit", p.returncode)
    print((out / "live_summary.json").read_text(encoding="utf-8") if (out / "live_summary.json").exists() else "no summary")


if __name__ == "__main__":
    main()
