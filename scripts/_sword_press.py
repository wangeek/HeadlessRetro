#!/usr/bin/env python3
"""Debug helper: repeatedly tap a key and step the SWORD session; save snapshots.

    python scripts/_sword_press.py --count 80 --step 25 --key Enter --out-prefix work/sword/enterloop
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hrc_remote import Client, decode_frame


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--addr", default="127.0.0.1:7802")
    ap.add_argument("--count", type=int, default=80)
    ap.add_argument("--step", type=int, default=25)
    ap.add_argument("--key", default="Enter")
    ap.add_argument("--out-prefix", default="work/sword/enterloop")
    ap.add_argument("--report", type=int, default=10)
    a = ap.parse_args()
    c = Client(a.addr)
    for i in range(a.count):
        c.call({"op": "send_input", "event": {"type": "key", "key": a.key, "action": "tap"}})
        r = c.call({"op": "step_frame", "n": a.step})
        if i % a.report == 0 or i == a.count - 1:
            payload = c.call({"op": "read_frame", "view": "raw"})
            im = decode_frame(payload)
            fn = f"{a.out_prefix}_{i:03d}.png"
            im.save(fn)
            print(i, r["frame_index"], fn, im.size, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
