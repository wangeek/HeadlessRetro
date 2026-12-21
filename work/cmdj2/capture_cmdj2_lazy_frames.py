"""Direct GAME.EXE lazy-frame capture for CMDJ2 + mode-independent HRC frame binlog."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from drive_cmdj2 import OUT, GAME, EXE, PORT, request, wait_server, resume_to, screenshot, key

CAP = OUT.parent / "lazy_capture"
CAP.mkdir(parents=True, exist_ok=True)


def main():
    env = os.environ.copy()
    env["SDL_VIDEO_DRIVER"] = "dummy"
    env["HRC_IMAGE_LOG"] = str(CAP / "hrc_image_log.jsonl")
    env["HRC_FRAME_BINLOG"] = str(CAP / "hrc_frames.bin")
    env["HRC_FRAME_MIN_MS"] = "250"
    for f in ("hrc_image_log.jsonl", "hrc_frames.bin"):
        p = CAP / f
        if p.exists(): p.unlink()
    cmd = [str(EXE), "--no-config", "-d", str(GAME),
           "--debug-server", f"127.0.0.1:{PORT}", "--deterministic", "--cycles", "30000",
           "--start-time", "1995-04-11 12:34:56", "--audio-output", "null", "--no-run-lock"]
    stdout = open(CAP / "stdout.txt", "wb"); stderr = open(CAP / "stderr.txt", "wb")
    proc = subprocess.Popen(cmd, cwd=str(CAP), env=env, stdout=stdout, stderr=stderr)
    (CAP / "pid.txt").write_text(str(proc.pid)); print("pid", proc.pid, flush=True)
    try:
        wait_server(); request("POST", "/api/control/pause", {})
        for ms in [1000, 2000]:
            resume_to(ms); screenshot(f"direct_{ms}")
        # screenshot() writes to OUT; copy references later not needed
        key("enter")
        for ms in [3000, 4000, 5000, 6000, 7000, 8000, 9000, 10000, 11000, 12000, 14000, 16000]:
            resume_to(ms); screenshot(f"direct_enter_{ms}")
            st = request("GET", "/api/status")
            print("at", ms, st.get("program"), flush=True)
    finally:
        try: request("POST", "/api/control/pause", {}, timeout=5)
        except Exception: pass
        if proc.poll() is None:
            proc.terminate()
            try: proc.wait(timeout=10)
            except subprocess.TimeoutExpired: proc.kill()
        stdout.close(); stderr.close(); print("stopped", proc.returncode, flush=True)
    fb = CAP / "hrc_frames.bin"
    print("frame binlog", fb.stat().st_size if fb.exists() else "MISSING", flush=True)


if __name__ == "__main__":
    main()
