"""Interactive CMDJ2 play session on the headless rust-dos debug server.

The emulator runs with SDL dummy video and HRC_FRAME_BINLOG recording every
changed display frame.  This helper is the "hands": it steps the deterministic
clock to a target emulated-ms, takes a screenshot and queues one key at a time.
The decisions themselves come from looking at the screenshots.

Usage:
    python play_session.py launch [--min-ms 150]
    python play_session.py resume 2000
    python play_session.py shot 002_menu
    python play_session.py key enter
    python play_session.py stop
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = Path(os.environ.get("CMDJ2_CAPTURE_DIR", str(HERE / "gameplay_capture")))
GAME = HERE / "rustdos" / "c"
EXE = Path(r"D:\Lab\_tools\rust-dos-src\target\debug\rust-dos.exe")
PORT = 18192
BASE = f"http://127.0.0.1:{PORT}"
LOG = OUT / "play_log.jsonl"


def request(method: str, path: str, body=None, timeout: float = 180):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            ctype = r.headers.get("Content-Type", "")
            return json.loads(raw) if "json" in ctype else raw
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {path}: HTTP {e.code}: {text}") from e


def log(entry: dict):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def wait_server(timeout: float = 120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            return request("GET", "/api/status", timeout=2)
        except Exception:
            time.sleep(0.5)
    raise RuntimeError("debug server never became ready")


def resume_to(ms: int, timeout: float = 300):
    r = request("POST", "/api/control/resume", {"until_ms": ms})
    op = r.get("op")
    if op is not None:
        w = request("GET", f"/api/control/wait?op={op}&timeout_ms={int(timeout*1000)}", timeout=timeout)
        if isinstance(w, dict) and w.get("error") and "timeout" in str(w.get("error")).lower():
            raise RuntimeError(f"resume timeout: {w}")
    return r


def status_brief(st: dict) -> dict:
    p = {k: st.get(k) for k in ("program", "paused", "emulated_ms", "frames_drawn", "video", "reason")}
    if isinstance(p.get("video"), dict):
        p["video"] = {k: p["video"].get(k) for k in ("width", "height", "name", "mode")}
    return p


def cmd_launch(args):
    OUT.mkdir(parents=True, exist_ok=True)
    for f in ("hrc_frames.bin", "hrc_image_log.jsonl", "hrc_planes.bin", "play_log.jsonl"):
        p = OUT / f
        if p.exists():
            p.unlink()
    env = os.environ.copy()
    env["SDL_VIDEO_DRIVER"] = "dummy"
    env["HRC_IMAGE_LOG"] = str(OUT / "hrc_image_log.jsonl")
    env["HRC_FRAME_BINLOG"] = str(OUT / "hrc_frames.bin")
    env["HRC_PLANE_BINLOG"] = str(OUT / "hrc_planes.bin")
    env["HRC_FRAME_MIN_MS"] = str(args.min_ms)
    cmd = [str(EXE), "--no-config", "-d", str(GAME),
           "--debug-server", f"127.0.0.1:{PORT}", "--deterministic", "--cycles", "30000",
           "--start-time", "1995-04-11 12:34:56", "--audio-output", "null", "--no-run-lock"]
    stdout = open(OUT / "stdout.txt", "wb")
    stderr = open(OUT / "stderr.txt", "wb")
    # detached: the session outlives this helper process
    creation = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    proc = subprocess.Popen(cmd, cwd=str(OUT), env=env, stdout=stdout, stderr=stderr,
                            creationflags=creation)
    (OUT / "pid.txt").write_text(str(proc.pid))
    print("pid", proc.pid, flush=True)
    st = wait_server()
    request("POST", "/api/control/pause", {})
    st = request("GET", "/api/status")
    print(json.dumps(status_brief(st), ensure_ascii=False))
    log({"action": "launch", "pid": proc.pid, "min_ms": args.min_ms})


def cmd_status(args):
    print(json.dumps(status_brief(request("GET", "/api/status")), ensure_ascii=False))


def cmd_resume(args):
    r = resume_to(args.ms)
    st = request("GET", "/api/status")
    log({"action": "resume", "ms": args.ms, "status": status_brief(st)})
    print(json.dumps(status_brief(st), ensure_ascii=False))


def cmd_key(args):
    body = {"key": args.key}
    if args.hold_ms:
        body["hold_ms"] = args.hold_ms
    r = request("POST", "/api/input/key?wait=false", body)
    log({"action": "key", "key": args.key, "hold_ms": args.hold_ms})
    print(json.dumps(r, ensure_ascii=False)[:400])


def cmd_shot(args):
    png = request("GET", "/api/screenshot")
    p = OUT / f"shot_{args.label}.png"
    p.write_bytes(png)
    st = request("GET", "/api/status")
    log({"action": "shot", "label": args.label, "status": status_brief(st)})
    print(p, len(png), json.dumps(status_brief(st), ensure_ascii=False))


def cmd_stop(args):
    try:
        request("POST", "/api/control/pause", {}, timeout=10)
    except Exception:
        pass
    pid = int((OUT / "pid.txt").read_text())
    try:
        request("POST", "/api/control/quit", {}, timeout=5)
    except Exception:
        pass
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=20)
    except Exception:
        pass
    print("stopped", pid)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("launch"); p.add_argument("--min-ms", type=int, default=150); p.set_defaults(fn=cmd_launch)
    p = sub.add_parser("status"); p.set_defaults(fn=cmd_status)
    p = sub.add_parser("resume"); p.add_argument("ms", type=int); p.set_defaults(fn=cmd_resume)
    p = sub.add_parser("key"); p.add_argument("key"); p.add_argument("--hold-ms", type=int, default=0); p.set_defaults(fn=cmd_key)
    p = sub.add_parser("shot"); p.add_argument("label"); p.set_defaults(fn=cmd_shot)
    p = sub.add_parser("stop"); p.set_defaults(fn=cmd_stop)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
