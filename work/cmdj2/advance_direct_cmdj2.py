"""Direct GAME.EXE, choose New Game, then press Enter to advance intro dialogue."""
from __future__ import annotations

import os
import subprocess
from drive_cmdj2 import OUT, GAME, EXE, PORT, request, wait_server, resume_to, screenshot, key

def main():
    env = os.environ.copy(); env["SDL_VIDEO_DRIVER"] = "dummy"
    cmd = [str(EXE), "--no-config", "-d", str(GAME), "--debug-server", f"127.0.0.1:{PORT}",
           "--deterministic", "--cycles", "30000", "--start-time", "1995-04-11 12:34:56",
           "--audio-output", "null", "--no-run-lock"]
    stdout = open(OUT / "stdout.txt", "wb"); stderr = open(OUT / "stderr.txt", "wb")
    proc = subprocess.Popen(cmd, cwd=str(OUT), env=env, stdout=stdout, stderr=stderr)
    print("pid", proc.pid, flush=True)
    try:
        wait_server(); request("POST", "/api/control/pause", {})
        resume_to(2000); key("enter"); resume_to(3000)
        ms = 3000
        for i in range(30):
            key("enter")
            ms += 800
            resume_to(ms)
            screenshot(f"dlg_{i:02d}_{ms}")
            st = request("GET", "/api/status")
            print("step", i, ms, st.get("program"), flush=True)
        # after dialogue loop also take a longer wait screenshot
        resume_to(ms + 3000); screenshot("dlg_end_plus3")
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
