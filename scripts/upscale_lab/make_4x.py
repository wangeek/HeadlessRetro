from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
IN = ROOT / "work" / "upscale_lab_inputs"
OUT = ROOT / "work" / "upscale_lab_styles"
for name in ("moss_play", "moss_title", "richw_avatar"):
    raw = Image.open(IN / f"{name}_raw.png").convert("RGBA")
    sf = Image.open(OUT / f"{name}_scalefx9x.png").convert("RGBA")
    target = (raw.width * 4, raw.height * 4)
    sf.resize(target, Image.Resampling.LANCZOS).save(OUT / f"{name}_scalefx4x.png")
    print(name, raw.size, "->", target)
