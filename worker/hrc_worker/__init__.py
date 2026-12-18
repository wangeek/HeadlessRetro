"""hrc-worker — offline HD asset compiler for HeadlessRetro.

Public entry points:
    python -m hrc_worker serve   -- HTTP service (/health, POST /compile)
    python -m hrc_worker compile -- one-shot CLI compile
    python -m hrc_worker info    -- optional backend availability
"""

__version__ = "0.1.0"
PROTOCOL = 1
