"""Verify the new mode-independent HRC frame binlog on EGA RICHW (640x350 mode16)."""
from __future__ import annotations

import json
import os
import struct
import subprocess
import time
import urllib.request
from pathlib import Path

ROOT = Path(r"D:\Lab\HeadlessRetro")
OUT = ROOT / "work/richw/rustdos"
CAP = ROOT / "work/richw/ega_capture"
CAP.mkdir(parents=True, exist_ok=True)
GAME = OUT / "c"
EXE = Path(r"D:\Lab\_tools\rust-dos-src\target\debug\rust-dos.exe")
PORT = 18193
BASE = f"http://127.0.0.1:{PORT}"


def req(method, path, body=None, timeout=120):
    data = None if body is None else json.dumps(body).encode()
    r = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None: r.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(r, timeout=timeout) as z:
        b = z.read(); return json.loads(b) if "json" in z.headers.get("Content-Type", "") else b


def main():
    env = os.environ.copy(); env["SDL_VIDEO_DRIVER"] = "dummy"
    env["HRC_IMAGE_LOG"] = str(CAP / "richw_image_log.jsonl")
    env["HRC_FRAME_BINLOG"] = str(CAP / "richw_frames.bin")
    env["HRC_FRAME_MIN_MS"] = "500"
    for p in (CAP / "richw_image_log.jsonl", CAP / "richw_frames.bin"):
        if p.exists(): p.unlink()
    cmd = [str(EXE), "--no-config", "-d", str(GAME), "--debug-server", f"127.0.0.1:{PORT}",
           "--deterministic", "--cycles", "30000", "--start-time", "1995-04-11 12:34:56",
           "--audio-output", "null", "--no-run-lock"]
    so = open(CAP / "stdout.txt", "wb"); se = open(CAP / "stderr.txt", "wb")
    proc = subprocess.Popen(cmd, cwd=str(CAP), env=env, stdout=so, stderr=se)
    print("pid", proc.pid, flush=True)
    try:
        for _ in range(120):
            try: req("GET", "/api/status", timeout=2); break
            except Exception: time.sleep(1)
        else: raise RuntimeError("server not ready")
        req("POST", "/api/control/pause", {})
        for ms in [2000, 5000, 8000]:
            r = req("POST", "/api/control/resume", {"until_ms": ms}); op = r.get("op")
            if op is not None: req("GET", f"/api/control/wait?op={op}&timeout_ms=300000", timeout=320)
            st = req("GET", "/api/status"); print(ms, st.get("program"), st.get("video", {}).get("name"), flush=True)
            (CAP / f"status_{ms}.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
            (CAP / f"screen_{ms}.png").write_bytes(req("GET", "/api/screenshot"))
    finally:
        try: req("POST", "/api/control/pause", {}, timeout=5)
        except Exception: pass
        if proc.poll() is None: proc.terminate(); proc.wait(timeout=10)
        so.close(); se.close(); print("stopped", proc.returncode, flush=True)
    b = (CAP / "richw_frames.bin").read_bytes()
    i = 0; recs = []
    while i + 20 <= len(b):
        ic, w, h, n = struct.unpack_from("<QIII", b, i); i += 20 + n; recs.append((ic, w, h, n))
    print("frames", len(recs), "first", recs[:3], "last", recs[-3:] if recs else None)

if __name__ == "__main__":
    main()
