from pathlib import Path
from PIL import Image
import numpy as np
D = Path(r"D:\Lab\HeadlessRetro\captures\sword_idle")
names = sorted(p.name for p in D.glob("*.png"))
a = np.asarray(Image.open(D/names[0]).convert("RGB"), dtype=np.int16)
cands = []
for i in range(1, len(names), 2):
    b = np.asarray(Image.open(D/names[i]).convert("RGB"), dtype=np.int16)
    d = np.abs(a-b).max(axis=2) > 8
    n = int(d.sum())
    if 30 < n < 20000:
        cands.append((n, i, names[i], int(d.sum(axis=1).nonzero()[0].min()), int(d.sum(axis=1).nonzero()[0].max())))
print("candidates:", len(cands))
for c in cands[:15]: print(c)
print("first 15 diff counts:", [(i, int((np.abs(a-np.asarray(Image.open(D/names[i]).convert("RGB"),dtype=np.int16)).max(axis=2)>8).sum())) for i in range(0,30,2)])
