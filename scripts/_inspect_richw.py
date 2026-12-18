from pathlib import Path
import re

p = Path(r"D:\Lab\HeadlessRetro\assets\RICHW")
for name in ["RICHVGA.EXE", "VGA.DAT", "WORLD.PUT", "WHO.PUT", "RICHVGA.24P", "RICH1.DAT", "KEY.PUT", "BOX.PUT"]:
    b = (p / name).read_bytes()
    print("=" * 20, name, len(b), "head", b[:24])
    ss = [s.decode("latin1").strip() for s in re.findall(rb"[ -~]{6,}", b)]
    # printable natural-language-ish candidates
    cand = [s for s in ss if re.search(r"[A-Za-z]{4}", s) and sum(c.isalpha() or c == " " for c in s) / max(len(s), 1) > 0.8]
    for s in cand[:60]:
        print("  ", repr(s[:120]))
print("rich1.dat", (p / "RICH1.DAT").read_bytes()[:120].hex(" "))
print("rich1.dat ascii", repr((p / "RICH1.DAT").read_bytes()[:120]))
