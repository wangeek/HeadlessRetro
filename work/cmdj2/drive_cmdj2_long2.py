"""Continue waiting past CMDJ2 long intro (90s+) to the menu or START.EXE."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from drive_cmdj2 import OUT, GAME, EXE, PORT, request, wait_server, resume_to, screenshot

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["SDL_VIDEO_DRIVER"] = "dummy"
    env["HRC_VRAM_STREAM"] = str(OUT / "cmdj2_vram.bin")
    env["HRC_IMAGE_LOG"] = str(OUT / "cmdj2_image_log.jsonl")
    env["HRC_IMAGE_BINLOG"] = str(OUT / "cmdj2_copies.bin")
    env["HRC_PALETTE_BINLOG"] = str(OUT / "cmdj2_palette.bin")
    env["HRC_CONTENT_DUMP"] = str(OUT / "content")
    for f in ["cmdj2_vram.bin", "cmdj2_image_log.jsonl", "cmdj2_copies.bin", "cmdj2_palette.bin"]:
        p = OUT / f
        if p.exists(): p.unlink()
    cmd = [str(EXE), "--no-config", "-d", str(GAME),
           "--debug-server", f"127.0.0.1:{PORT}", "--deterministic", "--cycles", "30000",
           "--start-time", "1995-04-11 12:34:56", "--audio-output", "null", "--no-run-lock"]
    stdout = open(OUT / "stdout.txt", "wb"); stderr = open(OUT / "stderr.txt", "wb")
    proc = subprocess.Popen(cmd, cwd=str(OUT), env=env, stdout=stdout, stderr=stderr)
    (OUT / "pid.txt").write_text(str(proc.pid)); print("pid", proc.pid, flush=True)
    try:
        wait_server(); request("POST", "/api/control/pause", {})
        for ms in [120000, 150000, 180000, 210000, 240000, 270000, 300000, 360000, 420000]:
            resume_to(ms); screenshot(f"late_{ms}")
            st = request("GET", "/api/status")
            print("program now", st.get("program"), flush=True)
            if st.get("program") != "TITLE.EXE":
                break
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
