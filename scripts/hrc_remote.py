#!/usr/bin/env python3
"""Tiny hrc/1 client for driving a container from the shell (debug / manual play).

    python scripts/hrc_remote.py --addr 127.0.0.1:7802 hello
    python scripts/hrc_remote.py --addr 127.0.0.1:7802 step 1200
    python scripts/hrc_remote.py --addr 127.0.0.1:7802 shot frame.png [--present]
    python scripts/hrc_remote.py --addr 127.0.0.1:7802 key enter
    python scripts/hrc_remote.py --addr 127.0.0.1:7802 key space down
"""
from __future__ import annotations

import argparse
import base64
import json
import socket
import sys

from PIL import Image


class Client:
    def __init__(self, addr: str, timeout: float = 900.0):
        host, _, port = addr.rpartition(":")
        self.sock = socket.create_connection((host, int(port)), timeout=timeout)
        self.f = self.sock.makefile("rwb")

    def call(self, request: dict):
        self.f.write((json.dumps(request) + "\n").encode("utf-8"))
        self.f.flush()
        line = self.f.readline()
        if not line:
            raise SystemExit("container closed the connection")
        reply = json.loads(line)
        if "error" in reply:
            raise SystemExit("container error: " + json.dumps(reply["error"], ensure_ascii=False))
        return reply.get("result")


def decode_frame(payload: dict) -> Image.Image:
    raw = base64.b64decode(payload["rgba"])
    w, h = int(payload["width"]), int(payload["height"])
    if len(raw) != w * h * 4:
        raise SystemExit(f"bad frame size {len(raw)} for {w}x{h}")
    return Image.frombytes("RGBA", (w, h), raw)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--addr", default="127.0.0.1:7802")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("hello")
    p_step = sub.add_parser("step")
    p_step.add_argument("n", type=int)
    p_shot = sub.add_parser("shot")
    p_shot.add_argument("file")
    p_shot.add_argument("--present", action="store_true")
    p_key = sub.add_parser("key")
    p_key.add_argument("key")
    p_key.add_argument("action", nargs="?", default="tap", choices=["tap", "down", "up"])
    p_save = sub.add_parser("save")
    p_save.add_argument("id")
    p_load = sub.add_parser("load")
    p_load.add_argument("id")
    a = ap.parse_args()
    c = Client(a.addr)

    if a.cmd == "hello":
        info = c.call({"op": "hello"})
        print(json.dumps({k: info.get(k) for k in ("container", "game_id", "width", "height", "frame_index", "protocol")},
                         ensure_ascii=False))
    elif a.cmd == "step":
        print(json.dumps(c.call({"op": "step_frame", "n": a.n})))
    elif a.cmd == "shot":
        payload = c.call({"op": "read_frame", "view": "present" if a.present else "raw"})
        im = decode_frame(payload)
        im.save(a.file)
        print(f"saved {a.file} {im.size[0]}x{im.size[1]}")
    elif a.cmd == "key":
        event = {"type": "key", "key": a.key, "action": a.action}
        print(json.dumps(c.call({"op": "send_input", "event": event})))
    elif a.cmd == "save":
        print(json.dumps(c.call({"op": "save_state", "id": a.id})))
    elif a.cmd == "load":
        print(json.dumps(c.call({"op": "load_state", "id": a.id})))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
