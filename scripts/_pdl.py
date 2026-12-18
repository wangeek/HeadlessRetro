#!/usr/bin/env python3
"""Parallel HTTP range downloader for slow GitHub-proxied release assets (stdlib only)."""
import sys, os, time, threading, urllib.request, urllib.error

url, out = sys.argv[1], sys.argv[2]
parts = int(sys.argv[3]) if len(sys.argv) > 3 else 8
THREADS = int(sys.argv[4]) if len(sys.argv) > 4 else parts
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) hrc-downloader/1.0", "Accept": "*/*"}

def head():
    req = urllib.request.Request(url, headers=UA, method="HEAD")
    with urllib.request.urlopen(req, timeout=30) as r:
        return int(r.headers.get("Content-Length", "0"))

try:
    length = head()
except Exception as e:
    print("HEAD failed", e, flush=True)
    length = 0
if length <= 0:
    print("no content-length; cannot range-download")
    sys.exit(2)
print("content-length", length, flush=True)
part_size = (length + parts - 1) // parts
ranges = [(i, i * part_size, min(length - 1, (i + 1) * part_size - 1)) for i in range(parts)]
ranges = [r for r in ranges if r[1] <= r[2]]
lock = threading.Lock()
retries = [0] * parts

def fetch(i, start, end):
    fn = f"{out}.part{i}"
    want = end - start + 1
    try:
        if os.path.exists(fn) and os.path.getsize(fn) == want:
            print(f"part {i} cached {want}", flush=True)
            return
    except OSError:
        pass
    for attempt in range(30):
        have = os.path.getsize(fn) if os.path.exists(fn) else 0
        if have == want:
            print(f"part {i} done {want}", flush=True)
            return
        if have > want:
            os.remove(fn); have = 0
        t0 = time.time()
        try:
            req = urllib.request.Request(url, headers=dict(UA, Range=f"bytes={start + have}-{end}"))
            with urllib.request.urlopen(req, timeout=40) as r, open(fn, "ab") as f:
                while True:
                    b = r.read(65536)
                    if not b:
                        break
                    f.write(b)
            got = os.path.getsize(fn)
            with lock:
                print(f"part {i} {got}/{want} attempt {attempt} {time.time()-t0:.0f}s", flush=True)
        except Exception as e:
            with lock:
                print(f"part {i} attempt {attempt} error after {have}/{want}: {type(e).__name__} {e}", flush=True)
            time.sleep(2)
    print(f"part {i} FAILED", flush=True)

for start_i in range(0, len(ranges), THREADS):
    batch = ranges[start_i:start_i + THREADS]
    ts = [threading.Thread(target=fetch, args=r, daemon=True) for r in batch]
    for t in ts: t.start()
    for t in ts: t.join()

ok = all(os.path.exists(f"{out}.part{i}") and os.path.getsize(f"{out}.part{i}") == e - s + 1 for i, s, e in ranges)
if not ok:
    print("INCOMPLETE"); sys.exit(3)
with open(out, "wb") as w:
    for i, s, e in ranges:
        with open(f"{out}.part{i}", "rb") as r:
            w.write(r.read())
print("assembled", out, os.path.getsize(out), flush=True)
