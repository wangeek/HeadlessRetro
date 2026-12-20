"""Wait through the CMDJ2 intro longer to find the menu/gameplay screen."""
from __future__ import annotations

import os
import subprocess
import time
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
        if p.exists():
            p.unlink()
    cmd = [str(EXE), "--no-config", "-d", str(GAME),
           "--debug-server", f"127.0.0.1:{PORT}",
           "--deterministic", "--cycles", "30000",
           "--start-time", "1995-04-11 12:34:56",
           "--audio-output", "null", "--no-run-lock"]
    stdout = open(OUT / "stdout.txt", "wb"); stderr = open(OUT / "stderr.txt", "wb")
    proc = subprocess.Popen(cmd, cwd=str(OUT), env=env, stdout=stdout, stderr=stderr)
    (OUT / "pid.txt").write_text(str(proc.pid))
    print("pid", proc.pid, flush=True)
    try:
        wait_server(); request("POST", "/api/control/pause", {})
        # let title intro run to see when it ends by itself
        for ms in [12000, 24000, 36000, 48000, 60000, 75000, 90000]:
            resume_to(ms); screenshot(f"long_{ms}")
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
