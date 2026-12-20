"""Boot CMDJ2 under rust-dos, capture status/screenshot plus HRC stream logs."""
from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(r"D:\Lab\HeadlessRetro")
OUT = ROOT / "work/cmdj2/rustdos"
GAME = OUT / "c"
EXE = Path(r"D:\Lab\_tools\rust-dos-src\target\debug\rust-dos.exe")
PORT = 18192
BASE = f"http://127.0.0.1:{PORT}"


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
    for i in range(120):
        try:
            return request("GET", "/api/status", timeout=2)
        except Exception:
            time.sleep(1)
    raise RuntimeError("debug server never became ready")


def resume_to(ms):
    r = request("POST", "/api/control/resume", {"until_ms": ms})
    print("resume", ms, "->", r, flush=True)
    op = r.get("op")
    if op is not None:
        w = request("GET", f"/api/control/wait?op={op}&timeout_ms=300000", timeout=320)
        print("  stop:", {k: w.get(k) for k in ("paused", "reason", "ms", "until_ms", "op", "state_seq") if isinstance(w, dict) and k in w}, flush=True)
    return r


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["SDL_VIDEO_DRIVER"] = "dummy"
    env["HRC_IMAGE_LOG"] = str(OUT / "cmdj2_image_log.jsonl")
    env["HRC_IMAGE_BINLOG"] = str(OUT / "cmdj2_copies.bin")
    env["HRC_VRAM_STREAM"] = str(OUT / "cmdj2_vram.bin")
    env["HRC_PALETTE_BINLOG"] = str(OUT / "cmdj2_palette.bin")
    env["HRC_CONTENT_DUMP"] = str(OUT / "content")
    for p in [OUT / "cmdj2_image_log.jsonl", OUT / "cmdj2_copies.bin", OUT / "cmdj2_vram.bin",
              OUT / "cmdj2_palette.bin"]:
        if p.exists():
            p.unlink()
    cmd = [str(EXE), "--no-config", "-d", str(GAME),
           "--debug-server", f"127.0.0.1:{PORT}",
           "--deterministic", "--cycles", "30000",
           "--start-time", "1995-04-11 12:34:56",
           "--audio-output", "null", "--no-run-lock"]
    stdout = open(OUT / "stdout.txt", "wb")
    stderr = open(OUT / "stderr.txt", "wb")
    proc = subprocess.Popen(cmd, cwd=str(OUT), env=env, stdout=stdout, stderr=stderr)
    (OUT / "pid.txt").write_text(str(proc.pid))
    print("pid", proc.pid, flush=True)
    try:
        wait_server()
        request("POST", "/api/control/pause", {})
        for ms in [2000, 4000, 6000, 8000, 12000]:
            resume_to(ms)
            st = request("GET", "/api/status")
            (OUT / f"status_{ms}.json").write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
            png = request("GET", "/api/screenshot")
            (OUT / f"screen_{ms}.png").write_bytes(png)
            print("shot", ms, "size", len(png), "status", {k: st.get(k) for k in ("paused", "program", "video", "emulated_ms", "frames_drawn")}, flush=True)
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
        stdout.close(); stderr.close()
        print("stopped", proc.returncode, flush=True)


if __name__ == "__main__":
    main()
