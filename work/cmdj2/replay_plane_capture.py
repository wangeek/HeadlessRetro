"""Replay the screenshot-driven CMDJ2 route with planar snapshots enabled.

Run with CMDJ2_CAPTURE_DIR pointing at work/cmdj2/plane_capture.  The action
timeline is the same one recorded during the visual play session: menu Enter,
two Up presses into the palace, ~128 Enter presses through the opening
dialogue, then walking to the guards, the action-menu talk, and down/left to
the city gate and grass.  It produces HRC_FRAME_BINLOG + HRC_PLANE_BINLOG side
by side for the same display frames.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import play_session as ps


def key(k, hold_ms=0):
    body = {"key": k}
    if hold_ms:
        body["hold_ms"] = hold_ms
    ps.request("POST", "/api/input/key?wait=false", body)


def main():
    # current state after launch: menu reached at 2000, Enter -> 3000
    key("up"); ps.resume_to(3400)
    key("up"); ps.resume_to(3800)

    # Opening dialogue: same pacing as the visual session
    key("enter"); ps.resume_to(4200)
    t = 4200
    for cnt in (12, 16, 16, 30):
        for _ in range(cnt):
            key("enter")
            t += 300
            ps.resume_to(t)
    key("escape"); ps.resume_to(26700)
    key("enter"); ps.resume_to(27000)
    t = 27000
    for cnt in (24, 24, 4):
        for _ in range(cnt):
            key("enter")
            t += 300
            ps.resume_to(t)
    # t == 42600: should be the town map again
    png = ps.request("GET", "/api/screenshot")
    (ps.OUT / "shot_010_t42600.png").write_bytes(png)
    print("after dialogue", t, len(png), flush=True)

    # guard plaza
    key("up"); ps.resume_to(43200)
    ps.resume_to(43800)
    (ps.OUT / "shot_011_t43800.png").write_bytes(ps.request("GET", "/api/screenshot"))
    key("up", hold_ms=1000); ps.resume_to(45600)
    (ps.OUT / "shot_012_t45600.png").write_bytes(ps.request("GET", "/api/screenshot"))
    key("enter"); ps.resume_to(46500)
    key("escape"); ps.resume_to(46800)
    key("enter"); ps.resume_to(48000)
    key("enter"); ps.resume_to(48300)
    # guard dialogue (10 Enter presses)
    t = 48300
    for _ in range(10):
        key("enter")
        t += 300
        ps.resume_to(t)
    # walk down and left to grass
    key("down", hold_ms=800); ps.resume_to(52100)
    key("down", hold_ms=1200); ps.resume_to(53500)
    key("down", hold_ms=1200); ps.resume_to(54700)
    key("left", hold_ms=1500); ps.resume_to(56200)
    key("left", hold_ms=1800); ps.resume_to(58000)
    (ps.OUT / "shot_013_t58000.png").write_bytes(ps.request("GET", "/api/screenshot"))
    print("replay done at 58000", flush=True)


if __name__ == "__main__":
    main()
