"""Scene-epoch segmentation for the lazy router.

A policy is only meaningful inside one stable screen, so the frame stream is
cut into epochs first.  A new epoch starts when

  * the native resolution changes, or
  * the whole frame changes at once (mean abs difference > scene_thr).

Palette fades inside an epoch are *not* treated as a new epoch; the motion
stage classifies them as a global change instead.
"""
from __future__ import annotations

import numpy as np


def segment(frames, scene_thr: float = 12.0, min_len: int = 2):
    """Return a list of epochs; each epoch is a list of frames."""
    epochs: list[list] = []
    cur: list = []
    prev = None
    for f in frames:
        if prev is not None and prev.rgb.shape == f.rgb.shape:
            d = float(np.abs(f.rgb.astype(np.int16) - prev.rgb.astype(np.int16)).mean())
        else:
            d = float("inf")
        if prev is not None and (d > scene_thr or f.rgb.shape != prev.rgb.shape):
            if cur:
                epochs.append(cur)
            cur = []
        cur.append(f)
        prev = f
    if cur:
        epochs.append(cur)
    return [e for e in epochs if len(e) >= min_len]
