"""Separate live-viewer window for HD images written by live_render.py.

This process only watches an HD PNG file/directory.  It does not read raw
emulator files, launch rust-dos, or call the debug HTTP API.

Run:
    python live_view.py --hd-dir runs/live_out
It looks for <dir>/frames/latest.png (or <dir>/latest.png) and displays it.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import tkinter as tk
from PIL import Image, ImageTk


class LiveViewer:
    def __init__(self, root: tk.Tk, hd_dir: Path, fit: bool = True, timeout_ms: int = 0):
        self.root = root
        self.hd_dir = hd_dir
        self.fit = fit
        self.timeout_ms = timeout_ms
        self.started = time.time()
        self.last_sig = None
        self.photo = None
        self.shown = None
        self.frames_shown = 0
        self.last_shown_at = None
        self.fps_window = []
        root.title("HeadlessRetro HD Live")
        root.configure(bg="black")
        self.image_label = tk.Label(root, bg="black", fg="#dddddd", text="waiting for HD frame…", font=("Segoe UI", 18))
        self.image_label.pack(expand=True, fill="both")
        self.status_label = tk.Label(root, bg="black", fg="#bbbbbb", anchor="w", padx=8)
        self.status_label.pack(fill="x")
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(100, self.poll)
        if timeout_ms:
            root.after(timeout_ms, self.close)

    def _latest_path(self):
        for p in (self.hd_dir / "frames" / "latest.png", self.hd_dir / "latest.png"):
            if p.exists():
                return p
        return None

    def _latest_meta(self):
        p = self.hd_dir / "latest.json"
        if p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _fit_size(self, im):
        if not self.fit:
            return im
        sw = max(640, self.root.winfo_screenwidth() - 80)
        sh = max(480, self.root.winfo_screenheight() - 140)
        w, h = im.size
        s = min(sw / w, sh / h, 1.0)
        if s < 0.999:
            return im.resize((max(1, int(w * s)), max(1, int(h * s))), Image.Resampling.LANCZOS)
        return im

    def poll(self):
        p = self._latest_path()
        if p is not None:
            try:
                st = p.stat()
                sig = (st.st_mtime_ns, st.st_size, str(p))
                if sig != self.last_sig:
                    # retry briefly: writer uses atomic rename, but keep this robust
                    try:
                        # Close the file handle immediately: on Windows an
                        # open handle on latest.png makes os.replace() fail
                        # with WinError 5 in the writer's live renderer.
                        with Image.open(p) as src:
                            im = src.convert("RGB")
                    except Exception:
                        im = None
                    if im is not None:
                        show = self._fit_size(im)
                        self.photo = ImageTk.PhotoImage(show)
                        self.image_label.config(image=self.photo, text="")
                        self.shown = im.size
                        self.last_sig = sig
                        self.frames_shown += 1
                        now = time.time()
                        self.fps_window.append(now)
                        self.fps_window = [t for t in self.fps_window if now - t <= 3.0]
                        self.last_shown_at = now
            except OSError:
                pass
        meta = self._latest_meta()
        fps = len(self.fps_window) / 3.0 if self.fps_window else 0.0
        shown = f"{self.shown[0]}x{self.shown[1]}" if self.shown else "—"
        title = (
            f"HeadlessRetro HD Live | source {shown} | icount {meta.get('icount', '?')} "
            f"| {fps:.1f} fps"
        )
        self.root.title(title)
        self.status_label.config(
            text=(
                f"HD source: {shown}   state: {meta.get('icount','?')}   "
                f"palette: {meta.get('palette_id','?')}   "
                f"compose: {meta.get('compose_ms','?')} ms   "
                f"frames displayed: {self.frames_shown}"
            )
        )
        if self.timeout_ms and (time.time() - self.started) * 1000 >= self.timeout_ms:
            self.close()
            return
        self.root.after(80, self.poll)

    def close(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hd-dir", required=True)
    ap.add_argument("--no-fit", action="store_true")
    ap.add_argument("--timeout-ms", type=int, default=0)
    args = ap.parse_args()
    root = tk.Tk()
    LiveViewer(root, Path(args.hd_dir), fit=not args.no_fit, timeout_ms=args.timeout_ms)
    root.mainloop()


if __name__ == "__main__":
    main()
