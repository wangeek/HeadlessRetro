"""Reach the CMDJ2 menu in small resume steps, save state, then choose New Game."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from drive_cmdj2 import OUT, GAME, EXE, PORT, request, wait_server, resume_to, screenshot, key

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["SDL_VIDEO_DRIVER"] = "dummy"
    # no HRC logs in this navigation run
    cmd = [str(EXE), "--no-config", "-d", str(GAME),
           "--debug-server", f"127.0.0.1:{PORT}", "--deterministic", "--cycles", "30000",
           "--start-time", "1995-04-11 12:34:56", "--audio-output", "null", "--no-run-lock"]
    stdout = open(OUT / "stdout.txt", "wb"); stderr = open(OUT / "stderr.txt", "wb")
    proc = subprocess.Popen(cmd, cwd=str(OUT), env=env, stdout=stdout, stderr=stderr)
    (OUT / "pid.txt").write_text(str(proc.pid)); print("pid", proc.pid, flush=True)
    try:
        wait_server(); request("POST", "/api/control/pause", {})
        for ms in [120000, 150000, 180000, 210000, 240000, 270000]:
            resume_to(ms)
            st = request("GET", "/api/status")
            print("at", ms, "program", st.get("program"), flush=True)
        screenshot("menu_270000")
        try:
            r = request("POST", "/api/state/save", {"path": str(OUT / "cmdj2_menu.state")})
            print("state save", r, flush=True)
        except Exception as e:
            print("state save failed", e, flush=True)
        key("enter")
        for ms in [271000, 272000, 274000, 278000, 282000, 288000, 295000, 305000, 320000]:
            resume_to(ms)
            st = request("GET", "/api/status")
            screenshot(f"newgame_{ms}")
            print("new", ms, st.get("program"), st.get("video", {}).get("name"), flush=True)
    finally:
        try: request("POST", "/api/control/pause", {}, timeout=5)
        except Exception: pass
        if proc.poll() is None:
            proc.terminate()
            try: proc.wait(timeout=10)
            except subprocess.TimeoutExpired: proc.kill()
        stdout.close(); stderr.close(); print("stopped", proc.returncode, flush=True)

if __name__ == "__main__":
    main()
