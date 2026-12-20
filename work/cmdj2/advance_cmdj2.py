"""Advance CMDJ2 title intro dialogues with repeated Enter until START.EXE appears."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from drive_cmdj2 import OUT, GAME, EXE, PORT, request, wait_server, resume_to, screenshot, key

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
           "--debug-server", f"127.0.0.1:{PORT}",
           "--deterministic", "--cycles", "30000", "--start-time", "1995-04-11 12:34:56",
           "--audio-output", "null", "--no-run-lock"]
    stdout = open(OUT / "stdout.txt", "wb"); stderr = open(OUT / "stderr.txt", "wb")
    proc = subprocess.Popen(cmd, cwd=str(OUT), env=env, stdout=stdout, stderr=stderr)
    (OUT / "pid.txt").write_text(str(proc.pid)); print("pid", proc.pid, flush=True)
    try:
        wait_server(); request("POST", "/api/control/pause", {})
        resume_to(48000); screenshot("intro_48000")
        for i in range(24):
            key("enter")
            ms = 49500 + i * 1500
            resume_to(ms)
            st = request("GET", "/api/status")
            prog = st.get("program")
            print("STEP", i, ms, "program", prog, flush=True)
            if i % 2 == 0:
                screenshot(f"advance_{i}")
            if prog != "TITLE.EXE":
                print("PROGRAM CHANGED TO", prog, flush=True)
                screenshot(f"changed_{i}")
                resume_to(ms + 3000); screenshot(f"changed_{i}_plus3")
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
