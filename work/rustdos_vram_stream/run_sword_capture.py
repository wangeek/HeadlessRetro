"""Run SWORD GAME.EXE to the remembered gameplay window and capture the VRAM stream.

The emulator's HRC probes are append-only. This script deletes the five logs for
this run first, then starts the deterministic debug server, drives the menu and
the gameplay walk, and stops the process once 13500 ms has been captured.
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(r"D:\Lab\HeadlessRetro")
OUT = ROOT / "work" / "rustdos_vram_stream" / "sword"
EXE = Path(r"D:\Lab\_tools\rust-dos-src\target\debug\rust-dos.exe")
GAME = ROOT / "work" / "sword" / "rustdos" / "c"
PORT = 18091
BASE = f"http://127.0.0.1:{PORT}"

LOG = OUT / "sword_v13.jsonl"
COPIES = OUT / "sword_v13_copies.bin"
STREAM = OUT / "sword_v13_vram.bin"
PALETTE = OUT / "sword_v13_palette.bin"
CONTENT = OUT / "content"


def request(method, path, body=None, timeout=180):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            ctype = r.headers.get("Content-Type", "")
            if "json" in ctype:
                return json.loads(raw)
            return raw
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {path}: HTTP {e.code}: {text}") from e


def wait_server():
    for i in range(240):
        try:
            request("GET", "/api/status", timeout=2)
            print("server ready after", i, "tries", flush=True)
            return
        except Exception:
            time.sleep(1)
    raise RuntimeError("debug server never became ready")


def resume_to(ms):
    r = request("POST", "/api/control/resume", {"until_ms": ms})
    print("resume", ms, "->", r, flush=True)
    op = r.get("op")
    if op is None:
        raise RuntimeError(f"no op in resume reply: {r!r}")
    w = request("GET", f"/api/control/wait?op={op}&timeout_ms=300000", timeout=320)
    print("  stop:", summarize(w), flush=True)
    return w


def summarize(v):
    if not isinstance(v, dict):
        return repr(v)[:300]
    keep = {k: v.get(k) for k in ("paused", "reason", "ms", "time_ms", "until_ms", "op", "state_seq") if k in v}
    return json.dumps(keep, ensure_ascii=False)[:500]


def screenshot(label):
    raw = request("GET", "/api/screenshot")
    p = OUT / f"screen_{label}.png"
    p.write_bytes(raw)
    print("screenshot", p, len(raw), flush=True)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if CONTENT.exists():
        shutil.rmtree(CONTENT)
    CONTENT.mkdir(parents=True)
    for p in (LOG, COPIES, STREAM, PALETTE):
        if p.exists():
            p.unlink()
    env = os.environ.copy()
    env["SDL_VIDEO_DRIVER"] = "dummy"
    env["HRC_IMAGE_LOG"] = str(LOG)
    env["HRC_IMAGE_BINLOG"] = str(COPIES)
    env["HRC_VRAM_STREAM"] = str(STREAM)
    env["HRC_PALETTE_BINLOG"] = str(PALETTE)
    env["HRC_CONTENT_DUMP"] = str(CONTENT)
    cmd = [
        str(EXE), "--no-config", "-d", str(GAME),
        "--debug-server", f"127.0.0.1:{PORT}",
        "--deterministic", "--cycles", "30000",
        "--start-time", "1995-04-11 12:34:56",
        "--audio-output", "null", "--no-run-lock",
    ]
    stdout = open(OUT / "stdout.txt", "wb")
    stderr = open(OUT / "stderr.txt", "wb")
    proc = subprocess.Popen(cmd, cwd=str(OUT), env=env, stdout=stdout, stderr=stderr)
    print("pid", proc.pid, flush=True)
    (OUT / "pid.txt").write_text(str(proc.pid))
    try:
        wait_server()
        resume_to(5000)
        screenshot("5000")
        print("enter:", request("POST", "/api/input/key?wait=false", {"key": "enter"}), flush=True)
        resume_to(6000)
        screenshot("6000")
        print("down:", request("POST", "/api/input/key?wait=false", {"key": "down"}), flush=True)
        resume_to(7000)
        screenshot("7000")
        # Walk for the next six seconds: one direction key every 150 ms.
        events = []
        for i in range(40):
            events.append({"type": "key", "key": "down"})
            events.append({"type": "wait", "ms": 150})
        print("walk batch:", request("POST", "/api/input/batch?wait=false", events), flush=True)
        resume_to(13500)
        screenshot("13500")
        st = request("GET", "/api/status")
        (OUT / "status_13500.json").write_text(json.dumps(st, ensure_ascii=False, indent=2))
        print("status paused:", st.get("paused"), "state_seq:", st.get("state_seq"), flush=True)
    finally:
        try:
            request("POST", "/api/control/pause", {}, timeout=5)
        except Exception:
            pass
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        stdout.close()
        stderr.close()
        print("stopped", proc.returncode, flush=True)
    for p in (LOG, COPIES, STREAM, PALETTE):
        print(p.name, p.stat().st_size if p.exists() else "MISSING", flush=True)


if __name__ == "__main__":
    main()
