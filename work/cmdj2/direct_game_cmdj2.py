"""Launch CMDJ2 GAME.EXE directly (skip PLAY.BAT/TITLE) and screenshot the main menu."""
from __future__ import annotations

import os
import subprocess
from drive_cmdj2 import OUT, GAME, EXE, PORT, request, wait_server, resume_to, screenshot, key

def main():
    env = os.environ.copy(); env["SDL_VIDEO_DRIVER"] = "dummy"
    cmd = [str(EXE), "--no-config", "-d", str(GAME),
           "--debug-server", f"127.0.0.1:{PORT}", "--deterministic", "--cycles", "30000",
           "--start-time", "1995-04-11 12:34:56", "--audio-output", "null", "--no-run-lock"]
    stdout = open(OUT / "stdout.txt", "wb"); stderr = open(OUT / "stderr.txt", "wb")
    proc = subprocess.Popen(cmd, cwd=str(OUT), env=env, stdout=stdout, stderr=stderr)
    print("pid", proc.pid, flush=True)
    try:
        wait_server(); request("POST", "/api/control/pause", {})
        for ms in [1000, 2000, 3000, 5000, 8000]:
            resume_to(ms); screenshot(f"direct_{ms}")
            st = request("GET", "/api/status")
            print("program", st.get("program"), "video", st.get("video", {}).get("name"), flush=True)
        # assume menu is at 3-8s; press Enter and see if new game opens
        key("enter")
        for ms in [9000, 10000, 12000, 15000]:
            resume_to(ms); screenshot(f"direct_enter_{ms}")
            st = request("GET", "/api/status")
            print("after enter", ms, st.get("program"), flush=True)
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
